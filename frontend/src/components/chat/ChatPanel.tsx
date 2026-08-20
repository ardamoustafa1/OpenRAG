"use client";

import React, { useEffect, useRef, useState } from "react";
import { fetchEventSource } from "@microsoft/fetch-event-source";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { MarkdownRenderer } from "./MarkdownRenderer";
import { useAuth } from "@/lib/useAuth";
import { apiUrl, extractApiError } from "@/lib/api";
import { toast } from "sonner";
import {
  ArrowUp,
  BookOpenCheck,
  FileText,
  Loader2,
  MessageSquarePlus,
  RefreshCcw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  StopCircle,
} from "lucide-react";

interface Source {
  document_name: string;
  document_id?: string;
  chunk_index?: number;
  score?: number;
}

/** Per-sentence grounding verdict from the backend's citation matcher
 * (app.rag.citation.match_sentences_to_sources). */
interface Citation {
  sentence_index: number;
  sentence: string;
  grounded: boolean;
  overlap: number;
  chunk_id?: string;
  document_name?: string;
}

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: Source[];
  citations?: Citation[];
  groundedness?: number;
  /** Corrective-RAG transparency: which self-correction steps ran (e.g.
   * "query_rewrite_retry", "abstain_low_confidence"). */
  corrections?: string[];
}

function groundednessTone(score: number): { badge: string; label: string } {
  if (score >= 0.8) {
    return {
      badge:
        "bg-emerald-400/12 text-emerald-700 dark:text-emerald-200 border-emerald-500/20",
      label: "Well grounded",
    };
  }
  if (score >= 0.5) {
    return {
      badge:
        "bg-amber-400/12 text-amber-700 dark:text-amber-200 border-amber-500/20",
      label: "Partially grounded",
    };
  }
  return {
    badge: "bg-red-400/12 text-red-700 dark:text-red-200 border-red-500/20",
    label: "Weakly grounded",
  };
}

const CORRECTION_LABELS: Record<string, string> = {
  query_rewrite_retry: "Query refined and re-searched for a better match.",
  abstain_low_confidence:
    "Retrieved context was weak — the answer may be incomplete.",
};

const suggestions = [
  "Compare the latest security policy with the vendor MSA.",
  "Find risks in the board report and cite the source.",
  "Draft a short answer for customer procurement.",
];

export interface ChatPanelProps {
  /**
   * Collections retrieval is scoped to. The backend rejects a message with 400
   * when neither collection_id nor collection_ids is supplied, so an empty list
   * blocks sending on the client too.
   */
  collectionIds?: string[];
}

export function ChatPanel({ collectionIds = [] }: ChatPanelProps = {}) {
  const { getAuthHeader } = useAuth();
  const hasCollection = collectionIds.length > 0;
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || isStreaming) return;
    if (!hasCollection) {
      toast.error("Select at least one knowledge space before asking a question.");
      return;
    }

    const userMessage: Message = {
      id: Date.now().toString(),
      role: "user",
      content: input,
    };
    setMessages((prev) => [...prev, userMessage]);
    setInput("");
    setIsStreaming(true);

    const assistantMsgId = (Date.now() + 1).toString();
    setMessages((prev) => [
      ...prev,
      { id: assistantMsgId, role: "assistant", content: "" },
    ]);

    abortControllerRef.current = new AbortController();

    const authHeaders = getAuthHeader();

    try {
      let currentConvId = conversationId;
      if (!currentConvId) {
        // Create new conversation
        const convRes = await fetch(
          apiUrl(
            "/chat/conversations?title=" +
              encodeURIComponent(userMessage.content.substring(0, 30))
          ),
          {
            method: "POST",
            headers: authHeaders,
          }
        );
        if (!convRes.ok) {
          throw new Error(
            await extractApiError(convRes, "Could not start a conversation")
          );
        }
        const convData = await convRes.json();
        currentConvId = convData.id;
        setConversationId(convData.id);
      }

      // The backend accepts either a single collection_id or a list of
      // collection_ids — send the shape that matches the current selection.
      const scope =
        collectionIds.length === 1
          ? { collection_id: collectionIds[0] }
          : { collection_ids: collectionIds };

      await fetchEventSource(apiUrl(`/chat/conversations/${currentConvId}/messages`), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...authHeaders,
        },
        body: JSON.stringify({
          content: userMessage.content,
          ...scope,
        }),
        signal: abortControllerRef.current.signal,
        onmessage(event) {
          if (event.data === "[DONE]") {
            setIsStreaming(false);
            return;
          }
          const parsed = JSON.parse(event.data);
          if (parsed.type === "token") {
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === assistantMsgId
                  ? { ...msg, content: msg.content + parsed.content }
                  : msg
              )
            );
          } else if (parsed.type === "sources") {
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === assistantMsgId
                  ? { ...msg, sources: parsed.sources }
                  : msg
              )
            );
          } else if (parsed.type === "grounding") {
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === assistantMsgId
                  ? {
                      ...msg,
                      citations: parsed.citations,
                      groundedness: parsed.groundedness,
                    }
                  : msg
              )
            );
          } else if (parsed.type === "correction") {
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === assistantMsgId
                  ? { ...msg, corrections: parsed.actions }
                  : msg
              )
            );
          }
        },
        async onopen(response) {
          if (response.ok) return;
          throw new Error(
            await extractApiError(response, "The assistant could not answer")
          );
        },
        onerror(err) {
          console.error("SSE Error:", err);
          setIsStreaming(false);
          throw err;
        },
      });
    } catch (error) {
      console.error("Chat Error:", error);
      setIsStreaming(false);
      if ((error as Error)?.name !== "AbortError") {
        const message =
          error instanceof Error ? error.message : "Something went wrong";
        toast.error(message);
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMsgId && !msg.content
              ? { ...msg, content: `_${message}_` }
              : msg
          )
        );
      }
    }
  };

  const handleStop = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      setIsStreaming(false);
    }
  };

  return (
    <div className="relative flex h-full flex-col overflow-hidden bg-white/18 dark:bg-transparent">
      <div
        ref={scrollRef}
        className="min-h-0 flex-1 overflow-y-auto scroll-smooth px-4 py-6 sm:px-6"
      >
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-6 pb-32">
          {messages.length === 0 && (
            <div className="motion-rise mx-auto flex min-h-[52vh] w-full max-w-3xl flex-col justify-center">
              <div className="premium-surface rounded-[1.75rem] p-6 sm:p-8">
                <div className="mb-6 flex items-center justify-between">
                  <span className="grid size-12 place-items-center rounded-2xl bg-foreground text-background">
                    <Sparkles className="size-5" />
                  </span>
                  <span className="rounded-full bg-emerald-400/12 px-3 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-200">
                    Citation mode on
                  </span>
                </div>
                <h2 className="text-balance text-3xl font-semibold tracking-tight sm:text-4xl">
                  Ask beautifully. Answer with receipts.
                </h2>
                <p className="mt-3 max-w-2xl leading-7 text-muted-foreground">
                  Search approved documents, summarize policy, draft responses, and keep every answer grounded in your private knowledge base.
                </p>
                <div className="mt-7 grid gap-3">
                  {suggestions.map((suggestion) => (
                    <button
                      key={suggestion}
                      type="button"
                      onClick={() => setInput(suggestion)}
                      className="group flex items-center justify-between rounded-2xl border border-foreground/10 bg-white/46 px-4 py-3 text-left text-sm transition hover:-translate-y-0.5 hover:bg-white/70 hover:shadow-lg dark:bg-white/[0.04] dark:hover:bg-white/[0.08]"
                    >
                      <span>{suggestion}</span>
                      <MessageSquarePlus className="size-4 text-muted-foreground transition group-hover:text-primary" />
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}

          {messages.map((msg, index) => (
            <div
              key={msg.id}
              className={`motion-rise flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
              style={{ animationDelay: `${Math.min(index * 35, 160)}ms` }}
            >
              <div
                className={`max-w-[86%] rounded-[1.35rem] px-5 py-4 shadow-sm sm:max-w-[78%] ${
                  msg.role === "user"
                    ? "bg-foreground text-background"
                    : "premium-surface"
                }`}
              >
                <div className="mb-2 flex items-center gap-2 text-xs font-medium opacity-70">
                  {msg.role === "user" ? (
                    <>
                      <span className="size-2 rounded-full bg-background/70" />
                      You
                    </>
                  ) : (
                    <>
                      <BookOpenCheck className="size-4 text-primary" />
                      Enterprise AI
                    </>
                  )}
                </div>
                {msg.role === "user" ? (
                  <div className="whitespace-pre-wrap leading-7">{msg.content}</div>
                ) : (
                  <MarkdownRenderer content={msg.content || " "} />
                )}

                {msg.role === "assistant" &&
                  msg.corrections &&
                  msg.corrections.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {msg.corrections.map((action) => (
                        <span
                          key={action}
                          className="inline-flex items-center gap-1.5 rounded-full border border-blue-500/20 bg-blue-400/10 px-3 py-1 text-xs font-medium text-blue-700 dark:text-blue-300"
                        >
                          <RefreshCcw className="size-3.5" />
                          {CORRECTION_LABELS[action] ?? action}
                        </span>
                      ))}
                    </div>
                  )}

                {msg.role === "assistant" &&
                  typeof msg.groundedness === "number" &&
                  msg.citations &&
                  msg.citations.length > 0 &&
                  (() => {
                    const tone = groundednessTone(msg.groundedness);
                    const ungrounded = msg.citations.filter((c) => !c.grounded);
                    return (
                      <div className="mt-4 border-t border-foreground/10 pt-4">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${tone.badge}`}
                          >
                            <ShieldCheck className="size-3.5" />
                            {tone.label} · {Math.round(msg.groundedness * 100)}%
                          </span>
                        </div>
                        {ungrounded.length > 0 && (
                          <div className="mt-3 space-y-1.5">
                            <p className="flex items-center gap-1.5 text-xs font-medium text-amber-700 dark:text-amber-300">
                              <ShieldAlert className="size-3.5" />
                              Not clearly supported by the retrieved documents:
                            </p>
                            <ul className="space-y-1 text-xs text-muted-foreground">
                              {ungrounded.map((c) => (
                                <li
                                  key={c.sentence_index}
                                  className="rounded-lg border border-amber-500/15 bg-amber-400/[0.06] px-2.5 py-1.5"
                                >
                                  {c.sentence}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    );
                  })()}

                {msg.role === "assistant" && msg.sources && msg.sources.length > 0 && (
                  <div className="mt-4 border-t border-foreground/10 pt-4">
                    <p className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                      <ShieldCheck className="size-4" />
                      Sources
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {msg.sources.map((src, idx) => (
                        <span
                          key={idx}
                          className="inline-flex items-center gap-1.5 rounded-full border border-foreground/10 bg-white/55 px-3 py-1.5 text-xs font-medium text-foreground backdrop-blur dark:bg-white/[0.05]"
                        >
                          <FileText className="size-3.5 text-primary" />
                          {src.document_name}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          ))}

          {isStreaming && (
            <div className="motion-rise flex justify-start">
              <span className="premium-surface inline-flex items-center gap-2 rounded-full px-4 py-2 text-sm text-muted-foreground">
                <Loader2 className="size-4 animate-spin text-primary" />
                Thinking through approved sources...
              </span>
            </div>
          )}
        </div>
      </div>

      <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-background via-background/92 to-transparent px-4 pb-4 pt-16 sm:px-6 sm:pb-6">
        <div className="pointer-events-auto mx-auto max-w-4xl">
          {!hasCollection && (
            <p
              role="status"
              className="mb-2 rounded-2xl border border-amber-500/30 bg-amber-400/10 px-4 py-2 text-sm text-amber-700 dark:text-amber-200"
            >
              Select at least one knowledge space to start asking questions.
            </p>
          )}
          <form
            onSubmit={handleSubmit}
            className="premium-surface flex items-center gap-2 rounded-[1.35rem] p-2"
          >
            <Input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                hasCollection
                  ? "Message Enterprise AI..."
                  : "Select a knowledge space first..."
              }
              className="h-12 flex-1 border-0 bg-transparent px-4 text-base shadow-none focus-visible:ring-0"
              disabled={isStreaming || !hasCollection}
            />
            {isStreaming ? (
              <Button
                type="button"
                variant="destructive"
                size="icon"
                onClick={handleStop}
                className="rounded-2xl"
                aria-label="Stop response"
              >
                <StopCircle className="size-5" />
              </Button>
            ) : (
              <Button
                type="submit"
                size="icon"
                disabled={!input.trim() || !hasCollection}
                className="rounded-2xl shadow-lg shadow-blue-950/15"
                aria-label="Send message"
              >
                <ArrowUp className="size-5" />
              </Button>
            )}
          </form>
        </div>
      </div>
    </div>
  );
}
