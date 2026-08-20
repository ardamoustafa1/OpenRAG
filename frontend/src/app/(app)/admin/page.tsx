"use client";

import Link from "next/link";
import {
  Activity,
  ArrowUpRight,
  BrainCircuit,
  CheckCircle2,
  FileText,
  KeyRound,
  LockKeyhole,
  Fingerprint,
  MessageSquareText,
  Settings2,
  ShieldCheck,
  Users,
  Zap,
} from "lucide-react";
import { UploadZone } from "@/components/documents/UploadZone";
import { Button } from "@/components/ui/button";

import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/lib/useAuth";
import { apiUrl, extractApiError } from "@/lib/api";

interface DashboardSummary {
  users: number;
  documents: number;
  conversations: number;
  tokens_used_this_month: number;
}

interface QuotaEntry {
  used: number;
  limit: number;
  percentage: number;
}

interface UsageSummary {
  tokens: QuotaEntry;
  documents: QuotaEntry;
  users: QuotaEntry;
}

/**
 * The backend exposes two admin endpoints — /admin/dashboard (counts) and
 * /admin/usage (quota consumption). Fetch both and merge them into one view.
 */
const fetchAdminOverview = async (
  authHeader: Record<string, string>
): Promise<{ dashboard: DashboardSummary; usage: UsageSummary | null }> => {
  const [dashboardRes, usageRes] = await Promise.all([
    fetch(apiUrl("/admin/dashboard"), { headers: { ...authHeader } }),
    fetch(apiUrl("/admin/usage"), { headers: { ...authHeader } }),
  ]);

  if (!dashboardRes.ok) {
    throw new Error(await extractApiError(dashboardRes, "Failed to load dashboard"));
  }

  const dashboard = (await dashboardRes.json()) as DashboardSummary;
  // Quota data is a nice-to-have; a failure there must not blank the dashboard.
  const usage = usageRes.ok ? ((await usageRes.json()) as UsageSummary) : null;

  return { dashboard, usage };
};

const numberFormat = new Intl.NumberFormat("en-US");

const quotaDetail = (entry: QuotaEntry | undefined): string => {
  if (!entry) return "Quota unavailable";
  if (!entry.limit || entry.limit < 0) return "Unlimited";
  return `${Math.round(entry.percentage)}% of ${numberFormat.format(entry.limit)}`;
};

export default function AdminPage() {
  const { getAuthHeader } = useAuth();
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["adminOverview"],
    queryFn: () => fetchAdminOverview(getAuthHeader()),
  });

  const dashboard = data?.dashboard;
  const usage = data?.usage;

  const displayMetrics = [
    {
      label: "Total users",
      value: dashboard ? numberFormat.format(dashboard.users) : "—",
      detail: quotaDetail(usage?.users),
      icon: Users,
      tone: "text-blue-600",
    },
    {
      label: "Documents indexed",
      value: dashboard ? numberFormat.format(dashboard.documents) : "—",
      detail: quotaDetail(usage?.documents),
      icon: FileText,
      tone: "text-emerald-600",
    },
    {
      label: "Tokens this month",
      value: dashboard
        ? numberFormat.format(dashboard.tokens_used_this_month)
        : "—",
      detail: quotaDetail(usage?.tokens),
      icon: Activity,
      tone: "text-amber-600",
    },
    {
      label: "Conversations",
      value: dashboard ? numberFormat.format(dashboard.conversations) : "—",
      detail: "Across all knowledge spaces",
      icon: MessageSquareText,
      tone: "text-fuchsia-600",
    },
  ];

  return (
    <main id="main-content" className="relative min-h-screen overflow-hidden px-4 py-5 sm:px-6 lg:px-8">
      <div className="animated-grid pointer-events-none absolute inset-x-0 top-0 h-[420px]" />

      <div className="relative z-10 mx-auto max-w-7xl">
        <nav className="premium-surface motion-fade mb-6 flex items-center justify-between rounded-2xl px-3 py-3 sm:px-4">
          <Link href="/" className="flex items-center gap-3" aria-label="Return to Home">
            <span className="grid size-10 place-items-center rounded-xl bg-foreground text-background shadow-sm" aria-hidden="true">
              <BrainCircuit className="size-5" />
            </span>
            <span>
              <span className="block text-sm font-semibold leading-none">Enterprise AI</span>
              <span className="mt-1 block text-xs text-muted-foreground">Admin control center</span>
            </span>
          </Link>
          <div className="flex items-center gap-2">
            <Button variant="outline" className="hidden h-10 rounded-xl bg-white/45 backdrop-blur dark:bg-white/5 sm:inline-flex">
              <Settings2 className="mr-2 size-4" />
              Configure
            </Button>
            <Button className="h-10 rounded-xl shadow-lg shadow-blue-950/10">
              Invite users
              <ArrowUpRight className="ml-2 size-4" />
            </Button>
          </div>
        </nav>

        <section className="motion-rise mb-6 grid gap-4 lg:grid-cols-[1.35fr_0.65fr]">
          <div className="premium-surface overflow-hidden rounded-[1.75rem] p-6 sm:p-8">
            <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
              <div>
                <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-foreground/10 bg-white/45 px-3 py-1.5 text-sm text-muted-foreground backdrop-blur dark:bg-white/[0.04]">
                  <LockKeyhole className="size-4 text-primary" />
                  Tenant isolation active
                </div>
                <h1 className="max-w-3xl text-balance text-4xl font-semibold tracking-tight sm:text-5xl">
                  Operate private AI with absolute clarity.
                </h1>
                <p className="mt-4 max-w-2xl text-base leading-7 text-muted-foreground">
                  Monitor usage, ingestion, security posture, and model health from a single command surface.
                </p>
              </div>
              <div className="grid min-w-52 gap-2 rounded-2xl bg-foreground p-4 text-background">
                <div className="flex items-center justify-between text-sm text-background/65">
                  <span>Reliability</span>
                  <CheckCircle2 className="size-4 text-emerald-300" />
                </div>
                <div className="text-3xl font-semibold">99.98%</div>
                <div className="h-2 rounded-full bg-background/15">
                  <div className="h-full w-[92%] rounded-full bg-gradient-to-r from-emerald-300 via-blue-300 to-amber-200" />
                </div>
              </div>
            </div>
          </div>

          <div className="premium-surface rounded-[1.75rem] p-6">
            <div className="flex items-center justify-between">
              <span className="grid size-11 place-items-center rounded-2xl bg-amber-400/15 text-amber-600">
                <Zap className="size-5" />
              </span>
              <span className="rounded-full bg-emerald-400/12 px-3 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-200">
                On budget
              </span>
            </div>
            <h2 className="mt-5 text-xl font-semibold tracking-tight">Model routing</h2>
            <p className="mt-2 text-sm leading-6 text-muted-foreground">
              Sensitive prompts route to the internal endpoint. Low-risk summaries use balanced latency mode.
            </p>
            <div className="mt-5 grid gap-2">
              {["Internal LLM", "Reranker", "Embedding index"].map((item, index) => (
                <div key={item} className="flex items-center justify-between rounded-2xl bg-foreground/[0.04] px-3 py-2 text-sm">
                  <span>{item}</span>
                  <span className="font-medium text-primary">{["Live", "Fast", "Fresh"][index]}</span>
                </div>
              ))}
            </div>
          </div>
        </section>

        {isError && (
          <div
            role="alert"
            className="premium-surface mb-6 rounded-2xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-600 dark:text-red-300"
          >
            {(error as Error)?.message ?? "Failed to load admin metrics."}
          </div>
        )}

        <section className="mb-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4" role="region" aria-label="Key Metrics" aria-live="polite">
          {displayMetrics.map((metric, index) => {
            const Icon = metric.icon;
            return (
              <article
                key={metric.label}
                className="premium-surface motion-rise rounded-3xl p-5 transition duration-300 hover:-translate-y-1 hover:shadow-2xl"
                style={{ animationDelay: `${index * 70}ms` }}
              >
                <div className="flex items-center justify-between">
                  <span className={`grid size-11 place-items-center rounded-2xl bg-foreground/[0.04] ${metric.tone}`} aria-hidden="true">
                    <Icon className="size-5" />
                  </span>
                </div>
                <div className="mt-5 text-sm text-muted-foreground">{metric.label}</div>
                
                {isLoading ? (
                  <div className="mt-1 h-8 w-24 animate-pulse rounded bg-foreground/10" />
                ) : (
                  <div className="mt-1 text-3xl font-semibold tracking-tight">{metric.value}</div>
                )}
                
                <div className="mt-2 text-sm text-muted-foreground">{metric.detail}</div>
              </article>
            );
          })}
        </section>

        <section className="grid gap-4 lg:grid-cols-[1.1fr_0.9fr]">
          <div className="premium-surface rounded-[1.75rem] p-5 sm:p-6">
            <div className="mb-5 flex items-center justify-between gap-4">
              <div>
                <h2 className="text-xl font-semibold tracking-tight">Ingest documents</h2>
                <p className="mt-1 text-sm text-muted-foreground">Upload policy, contracts, reports, and support knowledge.</p>
              </div>
              <span className="hidden rounded-full border border-foreground/10 bg-white/45 px-3 py-1.5 text-sm text-muted-foreground dark:bg-white/[0.04] sm:inline-flex">
                100MB/file
              </span>
            </div>
            <UploadZone />
          </div>

          <div className="grid gap-4">
            <div className="premium-surface rounded-[1.75rem] p-6">
              <div className="mb-5 flex items-center justify-between" aria-hidden="true">
                <div>
                  <h2 className="text-xl font-semibold tracking-tight">Tenant settings</h2>
                  <p className="mt-1 text-sm text-muted-foreground">Identity, prompts, and guardrails.</p>
                </div>
                <KeyRound className="size-5 text-primary" />
              </div>
              <div className="space-y-3">
                {[
                  {
                    href: "/admin/security",
                    title: "Security & guardrails",
                    description: "Prompt injection defense and PII redaction policies.",
                    icon: ShieldCheck,
                  },
                  {
                    href: "/admin/sso",
                    title: "Single sign-on",
                    description: "SAML and OIDC identity provider configuration.",
                    icon: Fingerprint,
                  },
                  {
                    href: "/admin/webhooks",
                    title: "Outbound webhooks",
                    description: "Subscribe external services to platform events.",
                    icon: Zap,
                  },
                  {
                    href: "/admin/billing",
                    title: "Billing & quotas",
                    description: "Plan, subscription status, and Stripe portal.",
                    icon: KeyRound,
                  },
                ].map((link) => {
                  const Icon = link.icon;
                  return (
                    <Link
                      key={link.href}
                      href={link.href}
                      className="flex items-center gap-3 rounded-2xl bg-foreground/[0.04] p-4 transition hover:bg-foreground/[0.08]"
                    >
                      <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-white/55 text-primary dark:bg-white/[0.06]">
                        <Icon className="size-4" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-semibold">{link.title}</span>
                        <span className="mt-1 block text-sm text-muted-foreground">
                          {link.description}
                        </span>
                      </span>
                      <ArrowUpRight className="size-4 text-muted-foreground" />
                    </Link>
                  );
                })}
              </div>
            </div>
          </div>
        </section>
      </div>
    </main>
  );
}
