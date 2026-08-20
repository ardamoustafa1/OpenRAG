import { OpenRAGClient } from './client';
import type {
  ChatStreamEvent,
  Conversation,
  SendMessageOptions,
  Source,
} from './types';

/** The assembled result of consuming a chat stream to completion. */
export interface ChatCompletion {
  /** All `token` frames concatenated in arrival order. */
  content: string;
  /** Fraction of the answer supported by retrieved context, if reported. */
  groundedness?: number;
  /** Citations attached to the `grounding` frame. */
  citations: Array<Record<string, unknown>>;
  /** Corrective-RAG actions the backend took, if any. */
  corrections: string[];
  /** Every raw event, for callers that need the full transcript. */
  events: ChatStreamEvent[];
  /** Set when the backend refused the prompt (PromptGuard, quota, …). */
  error?: string;
  /** Sources surfaced by the pipeline, when the stream carried them. */
  sources?: Source[];
}

/**
 * Conversation-oriented helper around {@link OpenRAGClient}.
 *
 * Streaming lives entirely in `OpenRAGClient.streamMessage`; this class only
 * adds conversation ergonomics on top, so there is exactly one SSE parser in
 * the SDK.
 */
export class ChatClient {
  private readonly client: OpenRAGClient;

  constructor(client: OpenRAGClient) {
    this.client = client;
  }

  /** `POST /conversations` */
  createConversation(title = 'New Conversation'): Promise<Conversation> {
    return this.client.createConversation(title);
  }

  /**
   * Send a message and stream the reply.
   *
   * ```ts
   * for await (const event of chat.sendMessage(convId, 'Hi', { collectionId })) {
   *   if (event.type === 'token') process.stdout.write(event.content as string);
   * }
   * ```
   */
  sendMessage(
    conversationId: string,
    content: string,
    options: SendMessageOptions | string,
  ): AsyncGenerator<ChatStreamEvent, void, unknown> {
    return this.client.streamMessage(
      conversationId,
      content,
      ChatClient.normalizeOptions(options),
    );
  }

  /** Stateless variant — `POST /chat/quick`, nothing is persisted. */
  quickChat(
    content: string,
    options: SendMessageOptions | string,
  ): AsyncGenerator<ChatStreamEvent, void, unknown> {
    return this.client.quickChat(content, ChatClient.normalizeOptions(options));
  }

  /** Consume {@link sendMessage} to completion and return the whole answer. */
  async sendMessageSync(
    conversationId: string,
    content: string,
    options: SendMessageOptions | string,
  ): Promise<ChatCompletion> {
    return ChatClient.collect(this.sendMessage(conversationId, content, options));
  }

  /** Consume {@link quickChat} to completion and return the whole answer. */
  async quickChatSync(
    content: string,
    options: SendMessageOptions | string,
  ): Promise<ChatCompletion> {
    return ChatClient.collect(this.quickChat(content, options));
  }

  /** Drain a chat stream into a single {@link ChatCompletion}. */
  static async collect(
    stream: AsyncGenerator<ChatStreamEvent, void, unknown>,
  ): Promise<ChatCompletion> {
    const result: ChatCompletion = {
      content: '',
      citations: [],
      corrections: [],
      events: [],
    };

    for await (const event of stream) {
      result.events.push(event);
      switch (event.type) {
        case 'token':
          result.content += String((event as { content?: unknown }).content ?? '');
          break;
        case 'grounding':
          result.groundedness = (event as { groundedness?: number }).groundedness;
          result.citations =
            (event as { citations?: Array<Record<string, unknown>> }).citations ?? [];
          break;
        case 'correction':
          result.corrections = (event as { actions?: string[] }).actions ?? [];
          break;
        case 'sources':
          result.sources = (event as { sources?: Source[] }).sources;
          break;
        case 'error':
          result.error = String((event as { content?: unknown }).content ?? '');
          break;
        default:
          break;
      }
    }

    return result;
  }

  /** Accept a bare collection id for ergonomic parity with older callers. */
  private static normalizeOptions(
    options: SendMessageOptions | string,
  ): SendMessageOptions {
    return typeof options === 'string' ? { collectionId: options } : options;
  }
}
