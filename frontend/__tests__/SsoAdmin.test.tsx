import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import '@testing-library/jest-dom';
import SsoAdminPage from '../src/app/(app)/admin/sso/page';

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
  oidc_config: {
    azure: {
      client_id: 'azure-client',
      client_secret: 'stored-secret',
      server_metadata_url:
        'https://login.microsoftonline.com/t/v2.0/.well-known/openid-configuration',
    },
  },
};

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <SsoAdminPage />
    </QueryClientProvider>
  );
}

/** Waits until the GET response has been applied to the form. */
async function waitForHydration() {
  await screen.findByDisplayValue('azure-client');
}

function field(id: string): HTMLInputElement {
  const el = document.getElementById(id);
  if (!el) throw new Error(`missing field #${id}`);
  return el as HTMLInputElement;
}

describe('SsoAdminPage', () => {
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

  afterEach(() => {
    jest.clearAllMocks();
  });

  it('renders the SSO sections and hydrates from the tenant settings', async () => {
    renderPage();

    expect(screen.getByRole('heading', { name: /Single Sign-On/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Azure AD \/ Entra ID/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Google Workspace/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/SAML configuration JSON/i)).toBeInTheDocument();

    await waitForHydration();

    expect(field('azure-client-id').value).toBe('azure-client');
    // The stored secret is never echoed back into the password field.
    expect(field('azure-client-secret').value).toBe('');
    expect(field('azure-client-secret').type).toBe('password');
  });

  it('PATCHes /admin/settings when the OIDC save button is clicked', async () => {
    renderPage();
    await waitForHydration();

    fireEvent.change(field('google-client-id'), {
      target: { value: 'google-client' },
    });

    fireEvent.click(screen.getByRole('button', { name: /Save OIDC providers/i }));

    await waitFor(() => {
      const patchCall = (global.fetch as jest.Mock).mock.calls.find(
        (call) => call[1]?.method === 'PATCH'
      );
      expect(patchCall).toBeDefined();
      expect(String(patchCall![0])).toContain('/admin/settings');

      const body = JSON.parse(patchCall![1].body as string);
      expect(body.oidc_config.google.client_id).toBe('google-client');
      // An untouched secret is preserved rather than overwritten with a blank.
      expect(body.oidc_config.azure.client_secret).toBe('stored-secret');
    });
  });

  it('blocks saving an invalid SAML JSON document', async () => {
    renderPage();
    await waitForHydration();

    fireEvent.change(screen.getByLabelText(/SAML configuration JSON/i), {
      target: { value: '{ not json' },
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Save SAML config/i })).toBeDisabled();
    });
    expect(screen.getByRole('alert')).toHaveTextContent(/Invalid JSON/i);
  });
});
