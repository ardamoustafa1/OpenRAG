"use client";

import React, { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, ShieldAlert, Key, FileText, CheckCircle2, Loader2, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { apiUrl, extractApiError } from "@/lib/api";
import { useAuth } from "@/lib/useAuth";

/** A tenant-specific block rule, matched in addition to the built-in
 * heuristics — see backend/app/security/prompt_guard.py's `_tenant_patterns`. */
interface PromptGuardRule {
  pattern: string;
  reason: string;
}

interface TenantSettings {
  prompt_guard_enabled?: boolean;
  pii_redaction_enabled?: boolean;
  system_prompt?: string;
  prompt_guard_rules?: PromptGuardRule[];
  [key: string]: unknown;
}

const settingsQueryKey = ["adminSettings"] as const;

export default function SecurityAdminPage() {
  const { getAuthHeader } = useAuth();
  const queryClient = useQueryClient();

  const [promptGuardEnabled, setPromptGuardEnabled] = useState(true);
  const [piiRedactionEnabled, setPiiRedactionEnabled] = useState(true);
  const [systemPrompt, setSystemPrompt] = useState("");
  const [rules, setRules] = useState<PromptGuardRule[]>([]);
  const [saveSuccess, setSaveSuccess] = useState(false);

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

  // Seed the form from the server state once it arrives.
  useEffect(() => {
    const s = settingsQuery.data;
    if (!s) return;
    setPromptGuardEnabled(s.prompt_guard_enabled !== false);
    setPiiRedactionEnabled(s.pii_redaction_enabled !== false);
    setSystemPrompt(typeof s.system_prompt === "string" ? s.system_prompt : "");
    setRules(Array.isArray(s.prompt_guard_rules) ? s.prompt_guard_rules : []);
  }, [settingsQuery.data]);

  const saveMutation = useMutation({
    mutationFn: async (payload: TenantSettings) => {
      const res = await fetch(apiUrl("/admin/settings"), {
        method: "PATCH",
        headers: { "Content-Type": "application/json", ...getAuthHeader() },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Could not save settings"));
      }
      return (await res.json()) as { settings: TenantSettings };
    },
    onSuccess: (data) => {
      queryClient.setQueryData(settingsQueryKey, data.settings ?? {});
      setSaveSuccess(true);
      toast.success("Security settings updated");
      setTimeout(() => setSaveSuccess(false), 3000);
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const handleSave = () => {
    saveMutation.mutate({
      prompt_guard_enabled: promptGuardEnabled,
      pii_redaction_enabled: piiRedactionEnabled,
      system_prompt: systemPrompt,
      prompt_guard_rules: rules.filter((r) => r.pattern.trim()),
    });
  };

  const updateRule = (index: number, patch: Partial<PromptGuardRule>) => {
    setRules((prev) => prev.map((r, i) => (i === index ? { ...r, ...patch } : r)));
  };

  const removeRule = (index: number) => {
    setRules((prev) => prev.filter((_, i) => i !== index));
  };

  const addRule = () => {
    setRules((prev) => [...prev, { pattern: "", reason: "" }]);
  };

  const isLoading = settingsQuery.isLoading;

  return (
    <div className="mx-auto max-w-4xl space-y-8 p-6 pb-16">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Security &amp; Guardrails</h1>
        <p className="mt-2 text-muted-foreground">
          Configure real-time defenses against prompt injection, jailbreaks, and PII leakage.
        </p>
      </div>

      {settingsQuery.isError && (
        <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-600 dark:text-red-300">
          {(settingsQuery.error as Error).message}
        </div>
      )}

      <div className="grid gap-6">
        <div className="flex flex-col gap-4 rounded-xl border bg-card p-6 shadow-sm transition-all">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="flex size-10 items-center justify-center rounded-lg bg-red-500/10 text-red-600 dark:text-red-400">
                <ShieldAlert className="size-5" />
              </div>
              <div>
                <h3 className="font-medium leading-none mb-1.5">Prompt Guard (Injection Defense)</h3>
                <p className="text-sm text-muted-foreground">
                  Synchronous security shield blocking Prompt Injection, Jailbreaks, and malicious inputs.
                </p>
              </div>
            </div>
            <label className="relative inline-flex cursor-pointer items-center">
              <span className="sr-only">Prompt Guard</span>
              <input
                type="checkbox"
                aria-label="Prompt Guard"
                className="peer sr-only"
                disabled={isLoading}
                checked={promptGuardEnabled}
                onChange={() => setPromptGuardEnabled(!promptGuardEnabled)}
              />
              <div className="peer h-6 w-11 rounded-full bg-muted after:absolute after:left-[2px] after:top-[2px] after:h-5 after:w-5 after:rounded-full after:border after:border-gray-300 after:bg-white after:transition-all after:content-[''] peer-checked:bg-primary peer-checked:after:translate-x-full peer-checked:after:border-white peer-focus:outline-none peer-focus:ring-4 peer-focus:ring-primary/20 rtl:peer-checked:after:-translate-x-full dark:border-gray-600 dark:bg-gray-700 dark:peer-focus:ring-primary/30"></div>
            </label>
          </div>
        </div>

        <div className="flex flex-col gap-4 rounded-xl border bg-card p-6 shadow-sm transition-all">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="flex size-10 items-center justify-center rounded-lg bg-blue-500/10 text-blue-600 dark:text-blue-400">
                <Key className="size-5" />
              </div>
              <div>
                <h3 className="font-medium leading-none mb-1.5">PII &amp; Secret Redaction</h3>
                <p className="text-sm text-muted-foreground">
                  Cleans final LLM output to prevent leakage of internal system metadata and PII.
                </p>
              </div>
            </div>
            <label className="relative inline-flex cursor-pointer items-center">
              <span className="sr-only">PII Redaction</span>
              <input
                type="checkbox"
                aria-label="PII Redaction"
                className="peer sr-only"
                disabled={isLoading}
                checked={piiRedactionEnabled}
                onChange={() => setPiiRedactionEnabled(!piiRedactionEnabled)}
              />
              <div className="peer h-6 w-11 rounded-full bg-muted after:absolute after:left-[2px] after:top-[2px] after:h-5 after:w-5 after:rounded-full after:border after:border-gray-300 after:bg-white after:transition-all after:content-[''] peer-checked:bg-primary peer-checked:after:translate-x-full peer-checked:after:border-white peer-focus:outline-none peer-focus:ring-4 peer-focus:ring-primary/20 rtl:peer-checked:after:-translate-x-full dark:border-gray-600 dark:bg-gray-700 dark:peer-focus:ring-primary/30"></div>
            </label>
          </div>
        </div>

        <div className="flex flex-col gap-3 rounded-xl border bg-card p-6 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="flex size-10 items-center justify-center rounded-lg bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
              <ShieldCheck className="size-5" />
            </div>
            <div>
              <h3 className="font-medium leading-none mb-1.5">Tenant system prompt</h3>
              <p className="text-sm text-muted-foreground">
                Prepended to every generation for this tenant. Leave empty to use the platform default.
              </p>
            </div>
          </div>
          <Textarea
            aria-label="Tenant system prompt"
            rows={4}
            disabled={isLoading}
            value={systemPrompt}
            onChange={(e) => setSystemPrompt(e.target.value)}
            placeholder="You are a helpful Enterprise AI assistant. Cite approved sources and refuse ungrounded claims."
          />
        </div>

        <div className="flex flex-col gap-4 rounded-xl border bg-card p-6 shadow-sm transition-all">
          <div className="flex items-center gap-3">
            <div className="flex size-10 items-center justify-center rounded-lg bg-red-500/10 text-red-600 dark:text-red-400">
              <ShieldAlert className="size-5" />
            </div>
            <div>
              <h3 className="font-medium leading-none mb-1.5">Custom block rules</h3>
              <p className="text-sm text-muted-foreground">
                Additional patterns checked on every message, on top of the built-in injection/jailbreak heuristics. A match blocks the message before any retrieval or generation cost is spent.
              </p>
            </div>
          </div>

          <div className="space-y-3">
            {rules.map((rule, index) => (
              <div key={index} className="flex flex-col gap-2 rounded-lg border bg-muted/30 p-3 sm:flex-row sm:items-start">
                <Input
                  aria-label={`Rule ${index + 1} pattern`}
                  placeholder="Regex pattern, e.g. \\bcompetitor pricing\\b"
                  value={rule.pattern}
                  disabled={isLoading}
                  onChange={(e) => updateRule(index, { pattern: e.target.value })}
                  className="font-mono text-xs sm:flex-1"
                />
                <Input
                  aria-label={`Rule ${index + 1} reason`}
                  placeholder="Reason shown to the user (optional)"
                  value={rule.reason}
                  disabled={isLoading}
                  onChange={(e) => updateRule(index, { reason: e.target.value })}
                  className="text-xs sm:flex-1"
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Remove rule ${index + 1}`}
                  disabled={isLoading}
                  onClick={() => removeRule(index)}
                  className="shrink-0 text-muted-foreground hover:text-red-600"
                >
                  <Trash2 className="size-4" />
                </Button>
              </div>
            ))}
            {rules.length === 0 && (
              <p className="text-sm text-muted-foreground">No custom rules yet.</p>
            )}
          </div>

          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={isLoading}
            onClick={addRule}
            className="w-fit"
          >
            <Plus className="mr-1.5 size-4" />
            Add rule
          </Button>
        </div>

        <div className="flex flex-col gap-4 rounded-xl border bg-card p-6 shadow-sm transition-all">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="flex size-10 items-center justify-center rounded-lg bg-amber-500/10 text-amber-600 dark:text-amber-400">
                <FileText className="size-5" />
              </div>
              <div>
                <h3 className="font-medium leading-none mb-1.5 flex items-center gap-2">
                  Automated Data Purge
                  <span className="rounded-full bg-muted px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide">Global Policy</span>
                </h3>
                <p className="text-sm text-muted-foreground">
                  Runs daily: purges chat messages past the retention window (default 2 years, configurable via tenant.settings.data_retention.message_retention_days) and audit logs older than 5 years.
                </p>
              </div>
            </div>
            <ShieldCheck className="size-5 text-emerald-600 dark:text-emerald-400" />
          </div>
        </div>
      </div>

      <div className="flex items-center justify-end gap-4 pt-4 border-t">
        {saveSuccess && (
          <span className="flex items-center gap-1.5 text-sm font-medium text-emerald-600 dark:text-emerald-400 animate-in fade-in slide-in-from-right-4">
            <CheckCircle2 className="size-4" />
            Security settings updated
          </span>
        )}
        <Button
          onClick={handleSave}
          disabled={saveMutation.isPending || isLoading}
          className="min-w-[120px]"
        >
          {saveMutation.isPending && <Loader2 className="mr-2 size-4 animate-spin" />}
          {saveMutation.isPending ? "Saving..." : "Save Policies"}
        </Button>
      </div>
    </div>
  );
}
