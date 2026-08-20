"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Fingerprint, FileJson, Info, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { API_BASE, apiUrl, extractApiError } from "@/lib/api";
import { useAuth } from "@/lib/useAuth";

/** One OIDC provider entry as stored under `tenant.settings.oidc_config[slug]`. */
interface OidcProviderConfig {
  client_id?: string;
  client_secret?: string;
  server_metadata_url?: string;
  redirect_uri?: string;
  auto_provision?: boolean;
  default_role?: string;
  [key: string]: unknown;
}

interface TenantSettings {
  oidc_config?: Record<string, OidcProviderConfig>;
  saml_config?: Record<string, unknown>;
  [key: string]: unknown;
}

/** Editable form state for a single provider (secret handled separately). */
interface ProviderFormState {
  clientId: string;
  clientSecret: string;
  serverMetadataUrl: string;
  redirectUri: string;
  autoProvision: boolean;
  defaultRole: string;
  /** True when the server already holds a secret we must not clobber. */
  hasStoredSecret: boolean;
}

const PROVIDERS = [
  {
    slug: "azure",
    label: "Azure AD / Entra ID",
    hint: "https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration",
  },
  {
    slug: "google",
    label: "Google Workspace",
    hint: "https://accounts.google.com/.well-known/openid-configuration",
  },
] as const;

type ProviderSlug = (typeof PROVIDERS)[number]["slug"];

const ROLE_OPTIONS = ["viewer", "user", "tenant_admin"];

const settingsQueryKey = ["adminSettings"] as const;

const emptyProvider = (): ProviderFormState => ({
  clientId: "",
  clientSecret: "",
  serverMetadataUrl: "",
  redirectUri: "",
  autoProvision: true,
  defaultRole: "viewer",
  hasStoredSecret: false,
});

/** Maps a stored provider config onto blank form state. */
function toFormState(config: OidcProviderConfig | undefined): ProviderFormState {
  if (!config) return emptyProvider();
  return {
    clientId: typeof config.client_id === "string" ? config.client_id : "",
    clientSecret: "",
    serverMetadataUrl:
      typeof config.server_metadata_url === "string" ? config.server_metadata_url : "",
    redirectUri: typeof config.redirect_uri === "string" ? config.redirect_uri : "",
    autoProvision: config.auto_provision !== false,
    defaultRole: typeof config.default_role === "string" ? config.default_role : "viewer",
    hasStoredSecret: Boolean(config.client_secret),
  };
}

export default function SsoAdminPage() {
  const { getAuthHeader } = useAuth();
  const queryClient = useQueryClient();

  const [forms, setForms] = useState<Record<ProviderSlug, ProviderFormState>>({
    azure: emptyProvider(),
    google: emptyProvider(),
  });
  const [samlJson, setSamlJson] = useState("");
  const [samlError, setSamlError] = useState<string | null>(null);

  const settingsQuery = useQuery<TenantSettings>({
    queryKey: settingsQueryKey,
    queryFn: async () => {
      const res = await fetch(apiUrl("/admin/settings"), {
        headers: { ...getAuthHeader() },
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Failed to load tenant settings"));
      }
      const body = (await res.json()) as { settings?: TenantSettings };
      return body.settings ?? {};
    },
  });

  // Seed both forms from the server state — but only the *first* time it
  // arrives. Re-running this on every background refetch (react-query does
  // this on window focus, remount, etc.) would silently wipe out whatever
  // the admin is mid-typing. Our own save already updates the query cache
  // via onSuccess below, so a second hydration pass is never needed.
  const hydratedRef = useRef(false);
  useEffect(() => {
    const s = settingsQuery.data;
    if (!s || hydratedRef.current) return;
    hydratedRef.current = true;
    const oidc = (s.oidc_config ?? {}) as Record<string, OidcProviderConfig>;
    setForms({
      azure: toFormState(oidc.azure),
      google: toFormState(oidc.google),
    });
    setSamlJson(s.saml_config ? JSON.stringify(s.saml_config, null, 2) : "");
  }, [settingsQuery.data]);

  const updateForm = (slug: ProviderSlug, patch: Partial<ProviderFormState>) => {
    setForms((prev) => ({ ...prev, [slug]: { ...prev[slug], ...patch } }));
  };

  const saveMutation = useMutation({
    mutationFn: async (payload: TenantSettings) => {
      const res = await fetch(apiUrl("/admin/settings"), {
        method: "PATCH",
        headers: { "Content-Type": "application/json", ...getAuthHeader() },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Could not save SSO settings"));
      }
      return (await res.json()) as { settings: TenantSettings };
    },
    onSuccess: (data) => {
      queryClient.setQueryData(settingsQueryKey, data.settings ?? {});
      toast.success("SSO configuration updated");
    },
    onError: (e: Error) => toast.error(e.message),
  });

  /**
   * Rebuilds the whole `oidc_config` object. The backend merges only top-level
   * settings keys, so the full provider map has to be sent every time; we start
   * from what the server returned so unknown providers survive the round trip.
   */
  const handleSaveOidc = () => {
    const existing = (settingsQuery.data?.oidc_config ?? {}) as Record<
      string,
      OidcProviderConfig
    >;
    const next: Record<string, OidcProviderConfig> = { ...existing };

    for (const { slug } of PROVIDERS) {
      const form = forms[slug];
      const isBlank =
        !form.clientId.trim() &&
        !form.serverMetadataUrl.trim() &&
        !form.clientSecret.trim() &&
        !form.hasStoredSecret;
      if (isBlank) {
        delete next[slug];
        continue;
      }

      const entry: OidcProviderConfig = { ...(existing[slug] ?? {}) };
      entry.client_id = form.clientId.trim();
      entry.server_metadata_url = form.serverMetadataUrl.trim();
      entry.auto_provision = form.autoProvision;
      entry.default_role = form.defaultRole;

      if (form.redirectUri.trim()) {
        entry.redirect_uri = form.redirectUri.trim();
      } else {
        delete entry.redirect_uri;
      }

      // Only overwrite the secret when the admin actually typed a new one,
      // otherwise the stored value is preserved.
      if (form.clientSecret.trim()) {
        entry.client_secret = form.clientSecret.trim();
      }

      next[slug] = entry;
    }

    saveMutation.mutate({ oidc_config: next });
  };

  const samlParsed = useMemo(() => {
    if (!samlJson.trim()) return { ok: true as const, value: null };
    try {
      const parsed = JSON.parse(samlJson) as unknown;
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        return { ok: false as const, message: "SAML config must be a JSON object." };
      }
      return { ok: true as const, value: parsed as Record<string, unknown> };
    } catch (e) {
      return { ok: false as const, message: `Invalid JSON: ${(e as Error).message}` };
    }
  }, [samlJson]);

  const handleSaveSaml = () => {
    if (!samlParsed.ok) {
      setSamlError(samlParsed.message);
      toast.error(samlParsed.message);
      return;
    }
    setSamlError(null);
    saveMutation.mutate({ saml_config: samlParsed.value ?? {} });
  };

  const isLoading = settingsQuery.isLoading;
  const isSaving = saveMutation.isPending;

  return (
    <div className="mx-auto max-w-4xl space-y-8 p-6 pb-16">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Single Sign-On</h1>
        <p className="mt-2 text-muted-foreground">
          Configure OIDC and SAML identity providers for your tenant. Credentials are stored
          on the tenant record and used by the sign-in page.
        </p>
      </div>

      {settingsQuery.isError && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-600 dark:text-red-300"
        >
          {(settingsQuery.error as Error).message}
        </div>
      )}

      <div className="flex gap-3 rounded-xl border border-blue-500/30 bg-blue-500/10 p-4 text-sm text-blue-700 dark:text-blue-300">
        <Info className="mt-0.5 size-4 shrink-0" />
        <div className="space-y-1">
          <p className="font-medium">Sign-in entry points</p>
          <p>
            The buttons on the login page navigate to these URLs. Register the matching
            callback in your IdP, and set <code className="font-mono">redirect_uri</code>{" "}
            below only if you need to override the auto-generated one.
          </p>
          <ul className="mt-1 space-y-0.5 font-mono text-xs">
            <li>{`${API_BASE}/auth/oidc/azure/login`}</li>
            <li>{`${API_BASE}/auth/oidc/google/login`}</li>
            <li>{`${API_BASE}/auth/oidc/{provider}/callback`} (default redirect URI)</li>
          </ul>
        </div>
      </div>

      <div className="grid gap-6">
        {PROVIDERS.map(({ slug, label, hint }) => {
          const form = forms[slug];
          return (
            <section
              key={slug}
              className="flex flex-col gap-4 rounded-xl border bg-card p-6 shadow-sm"
            >
              <div className="flex items-center gap-3">
                <div className="flex size-10 items-center justify-center rounded-lg bg-blue-500/10 text-blue-600 dark:text-blue-400">
                  <KeyRound className="size-5" />
                </div>
                <div>
                  <h3 className="mb-1.5 font-medium leading-none">{label}</h3>
                  <p className="text-sm text-muted-foreground">
                    OIDC provider slug <code className="font-mono">{slug}</code>.
                  </p>
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor={`${slug}-client-id`}>Client ID</Label>
                  <Input
                    id={`${slug}-client-id`}
                    disabled={isLoading}
                    value={form.clientId}
                    onChange={(e) => updateForm(slug, { clientId: e.target.value })}
                    placeholder="00000000-0000-0000-0000-000000000000"
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor={`${slug}-client-secret`}>Client secret</Label>
                  <Input
                    id={`${slug}-client-secret`}
                    type="password"
                    disabled={isLoading}
                    value={form.clientSecret}
                    onChange={(e) => updateForm(slug, { clientSecret: e.target.value })}
                    placeholder={form.hasStoredSecret ? "••••••••" : "Enter client secret"}
                  />
                  {form.hasStoredSecret && (
                    <p className="text-xs text-muted-foreground">
                      A secret is already stored. Leave blank to keep it.
                    </p>
                  )}
                </div>

                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor={`${slug}-metadata-url`}>Discovery URL</Label>
                  <Input
                    id={`${slug}-metadata-url`}
                    disabled={isLoading}
                    value={form.serverMetadataUrl}
                    onChange={(e) => updateForm(slug, { serverMetadataUrl: e.target.value })}
                    placeholder={hint}
                  />
                </div>

                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor={`${slug}-redirect-uri`}>Redirect URI (optional)</Label>
                  <Input
                    id={`${slug}-redirect-uri`}
                    disabled={isLoading}
                    value={form.redirectUri}
                    onChange={(e) => updateForm(slug, { redirectUri: e.target.value })}
                    placeholder={`${API_BASE}/auth/oidc/${slug}/callback`}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor={`${slug}-default-role`}>Default role</Label>
                  <select
                    id={`${slug}-default-role`}
                    disabled={isLoading}
                    value={form.defaultRole}
                    onChange={(e) => updateForm(slug, { defaultRole: e.target.value })}
                    className="h-8 w-full rounded-lg border border-input bg-transparent px-2.5 py-1 text-sm outline-none focus-visible:border-ring disabled:opacity-50"
                  >
                    {ROLE_OPTIONS.map((role) => (
                      <option key={role} value={role}>
                        {role}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="flex items-center justify-between gap-3 sm:pt-6">
                  <div>
                    <p className="text-sm font-medium">Auto-provision users</p>
                    <p className="text-xs text-muted-foreground">
                      Create an account on first successful sign-in.
                    </p>
                  </div>
                  <label className="relative inline-flex cursor-pointer items-center">
                    <span className="sr-only">Auto-provision {label}</span>
                    <input
                      type="checkbox"
                      aria-label={`Auto-provision ${label}`}
                      className="peer sr-only"
                      disabled={isLoading}
                      checked={form.autoProvision}
                      onChange={() => updateForm(slug, { autoProvision: !form.autoProvision })}
                    />
                    <div className="peer h-6 w-11 rounded-full bg-muted after:absolute after:left-[2px] after:top-[2px] after:h-5 after:w-5 after:rounded-full after:border after:border-gray-300 after:bg-white after:transition-all after:content-[''] peer-checked:bg-primary peer-checked:after:translate-x-full peer-checked:after:border-white peer-focus:outline-none peer-focus:ring-4 peer-focus:ring-primary/20 rtl:peer-checked:after:-translate-x-full dark:border-gray-600 dark:bg-gray-700 dark:peer-focus:ring-primary/30"></div>
                  </label>
                </div>
              </div>
            </section>
          );
        })}

        <div className="flex items-center justify-end gap-4 border-t pt-4">
          <Button
            onClick={handleSaveOidc}
            disabled={isSaving || isLoading}
            className="min-w-[160px]"
          >
            {isSaving && <Loader2 className="mr-2 size-4 animate-spin" />}
            {isSaving ? "Saving..." : "Save OIDC providers"}
          </Button>
        </div>

        <section className="flex flex-col gap-4 rounded-xl border bg-card p-6 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="flex size-10 items-center justify-center rounded-lg bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
              <Fingerprint className="size-5" />
            </div>
            <div>
              <h3 className="mb-1.5 font-medium leading-none">SAML 2.0</h3>
              <p className="text-sm text-muted-foreground">
                Raw python3-saml settings with <code className="font-mono">sp</code> and{" "}
                <code className="font-mono">idp</code> sections. Leave empty to disable SAML.
              </p>
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="saml-config" className="gap-1.5">
              <FileJson className="size-3.5" />
              SAML configuration (JSON)
            </Label>
            <Textarea
              id="saml-config"
              aria-label="SAML configuration JSON"
              rows={14}
              spellCheck={false}
              disabled={isLoading}
              value={samlJson}
              onChange={(e) => {
                setSamlJson(e.target.value);
                setSamlError(null);
              }}
              className="font-mono text-xs"
              placeholder={`{\n  "sp": {\n    "entityId": "https://app.example.com/metadata",\n    "assertionConsumerService": {\n      "url": "https://api.example.com/api/v1/auth/saml/acs",\n      "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"\n    }\n  },\n  "idp": {\n    "entityId": "https://idp.example.com/metadata",\n    "singleSignOnService": {\n      "url": "https://idp.example.com/sso",\n      "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"\n    },\n    "x509cert": "MIIC..."\n  }\n}`}
            />
            {(samlError || (!samlParsed.ok && samlJson.trim())) && (
              <p role="alert" className="text-sm text-red-600 dark:text-red-400">
                {samlError ?? (samlParsed.ok ? "" : samlParsed.message)}
              </p>
            )}
          </div>

          <div className="flex justify-end">
            <Button
              onClick={handleSaveSaml}
              disabled={isSaving || isLoading || !samlParsed.ok}
              variant="outline"
              className="min-w-[160px]"
            >
              {isSaving && <Loader2 className="mr-2 size-4 animate-spin" />}
              {isSaving ? "Saving..." : "Save SAML config"}
            </Button>
          </div>
        </section>
      </div>
    </div>
  );
}
