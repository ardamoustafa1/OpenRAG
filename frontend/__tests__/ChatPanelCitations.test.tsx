import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import '@testing-library/jest-dom';
import { ChatPanel } from '../src/components/chat/ChatPanel';

jest.mock('@/lib/useAuth', () => ({
  useAuth: () => ({
    token: 'test-token',
    isAuthenticated: true,
    clearToken: jest.fn(),
    getAuthHeader: () => ({ Authorization: 'Bearer test-token' }),
    fetchWithAuth: jest.fn(),
  }),
}));

jest.mock('sonner', () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

// react-markdown ships ESM-only and isn't part of what this test exercises —
// stub it out with a plain text render rather than teaching Jest to
// transform its whole dependency chain.
jest.mock('../src/components/chat/MarkdownRenderer', () => ({
  MarkdownRenderer: ({ content }: { content: string }) => <div>{content}</div>,
}));

// Capture the options object fetchEventSource is called with so the test can
// drive its onmessage callback directly, simulating the backend SSE stream
// without a real network connection.
let capturedOptions: any = null;
jest.mock('@microsoft/fetch-event-source', () => ({
  fetchEventSource: jest.fn((_url: string, options: any) => {
    capturedOptions = options;
    return Promise.resolve();
  }),
}));

describe('ChatPanel — citation grounding', () => {
  beforeEach(() => {
    capturedOptions = null;
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ id: 'conv-1' }),
    }) as jest.Mock;
  });

  afterEach(() => {
    jest.clearAllMocks();
  });

  it('renders a groundedness badge and lists unsupported sentences from a "grounding" event', async () => {
    render(<ChatPanel collectionIds={['c1']} />);

    fireEvent.change(screen.getByPlaceholderText(/Message Enterprise AI/i), {
      target: { value: 'What is our refund policy?' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Send message/i }));

    await waitFor(() => expect(capturedOptions).not.toBeNull());

    // Stream the answer, then the grounding verdict, then finish.
    act(() => {
      capturedOptions.onmessage({
        data: JSON.stringify({ type: 'token', content: 'Refunds are processed within 30 days. Also, we invented a fact.' }),
      });
    });
    act(() => {
      capturedOptions.onmessage({
        data: JSON.stringify({
          type: 'grounding',
          groundedness: 0.5,
          citations: [
            {
              sentence_index: 0,
              sentence: 'Refunds are processed within 30 days.',
              grounded: true,
              overlap: 0.9,
              document_name: 'refund-policy.pdf',
            },
            {
              sentence_index: 1,
              sentence: 'Also, we invented a fact.',
              grounded: false,
              overlap: 0.0,
            },
          ],
        }),
      });
    });
    act(() => {
      capturedOptions.onmessage({ data: '[DONE]' });
    });

    expect(await screen.findByText(/Partially grounded/i)).toBeInTheDocument();
    expect(screen.getByText(/50%/)).toBeInTheDocument();
    expect(screen.getByText('Also, we invented a fact.')).toBeInTheDocument();
    // The grounded sentence is not flagged in the "unsupported" list.
    expect(screen.queryByText('Refunds are processed within 30 days.')).not.toBeInTheDocument();
  });

  it('shows a correction badge when the backend reports a CRAG action', async () => {
    render(<ChatPanel collectionIds={['c1']} />);

    fireEvent.change(screen.getByPlaceholderText(/Message Enterprise AI/i), {
      target: { value: 'Vague question' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Send message/i }));

    await waitFor(() => expect(capturedOptions).not.toBeNull());

    act(() => {
      capturedOptions.onmessage({
        data: JSON.stringify({
          type: 'correction',
          actions: ['query_rewrite_retry'],
          confidence: 0.2,
        }),
      });
    });
    act(() => {
      capturedOptions.onmessage({
        data: JSON.stringify({ type: 'token', content: 'Here is the answer.' }),
      });
    });
    act(() => {
      capturedOptions.onmessage({ data: '[DONE]' });
    });

    expect(
      await screen.findByText(/Query refined and re-searched/i)
    ).toBeInTheDocument();
  });

  it('does not render a groundedness badge when no grounding event arrives', async () => {
    render(<ChatPanel collectionIds={['c1']} />);

    fireEvent.change(screen.getByPlaceholderText(/Message Enterprise AI/i), {
      target: { value: 'Simple question' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Send message/i }));

    await waitFor(() => expect(capturedOptions).not.toBeNull());

    act(() => {
      capturedOptions.onmessage({
        data: JSON.stringify({ type: 'token', content: 'A plain answer.' }),
      });
    });
    act(() => {
      capturedOptions.onmessage({ data: '[DONE]' });
    });

    await screen.findByText('A plain answer.');
    expect(screen.queryByText(/grounded/i)).not.toBeInTheDocument();
  });
});
