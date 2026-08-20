import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import '@testing-library/jest-dom';
import SecurityAdminPage from '../src/app/(app)/admin/security/page';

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

const existingSettings = {
  prompt_guard_enabled: true,
  pii_redaction_enabled: true,
  system_prompt: '',
  prompt_guard_rules: [{ pattern: 'existing-rule', reason: 'Existing reason' }],
};

function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <SecurityAdminPage />
    </QueryClientProvider>
  );
}

describe('SecurityAdminPage — custom prompt guard rules', () => {
  beforeEach(() => {
    global.fetch = jest.fn((_url: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'PATCH') {
        return Promise.resolve({
          ok: true,
          json: async () => ({ message: 'ok', settings: existingSettings }),
        } as Response);
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ settings: existingSettings }),
      } as Response);
    }) as jest.Mock;
  });

  afterEach(() => jest.clearAllMocks());

  it('hydrates existing tenant rules from the server', async () => {
    renderPage();
    expect(await screen.findByDisplayValue('existing-rule')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Existing reason')).toBeInTheDocument();
  });

  it('adding a rule and saving PATCHes prompt_guard_rules', async () => {
    renderPage();
    await screen.findByDisplayValue('existing-rule');

    fireEvent.click(screen.getByRole('button', { name: /Add rule/i }));

    const patternInputs = screen.getAllByLabelText(/pattern/i);
    fireEvent.change(patternInputs[patternInputs.length - 1], {
      target: { value: 'new-forbidden-term' },
    });

    fireEvent.click(screen.getByRole('button', { name: /Save Policies/i }));

    await waitFor(() => {
      const patchCall = (global.fetch as jest.Mock).mock.calls.find(
        (call) => call[1]?.method === 'PATCH'
      );
      expect(patchCall).toBeDefined();
      const body = JSON.parse(patchCall![1].body as string);
      expect(body.prompt_guard_rules).toEqual([
        { pattern: 'existing-rule', reason: 'Existing reason' },
        { pattern: 'new-forbidden-term', reason: '' },
      ]);
    });
  });

  it('removing a rule drops it from the saved payload', async () => {
    renderPage();
    await screen.findByDisplayValue('existing-rule');

    fireEvent.click(screen.getByRole('button', { name: /Remove rule 1/i }));
    fireEvent.click(screen.getByRole('button', { name: /Save Policies/i }));

    await waitFor(() => {
      const patchCall = (global.fetch as jest.Mock).mock.calls.find(
        (call) => call[1]?.method === 'PATCH'
      );
      const body = JSON.parse(patchCall![1].body as string);
      expect(body.prompt_guard_rules).toEqual([]);
    });
  });
});
