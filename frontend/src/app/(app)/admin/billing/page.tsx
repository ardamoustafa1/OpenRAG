"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, CreditCard, ExternalLink, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiUrl, extractApiError } from "@/lib/api";
import { useAuth } from "@/lib/useAuth";

interface CurrentPlan {
  id: string;
  tenant_id: string;
  plan_id: string;
  status: string;
  stripe_subscription_id: string | null;
  stripe_customer_id: string | null;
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

const numberFormat = new Intl.NumberFormat("en-US");

function QuotaBar({ label, entry }: { label: string; entry: QuotaEntry | undefined }) {
  if (!entry) {
    return (
      <div className="rounded-xl border border-border/40 p-4">
        <div className="text-sm font-medium">{label}</div>
        <div className="mt-1 text-sm text-muted-foreground">Usage unavailable</div>
      </div>
    );
  }
  const unlimited = !entry.limit || entry.limit < 0;
  const pct = unlimited ? 0 : Math.min(100, Math.round(entry.percentage));
  return (
    <div className="rounded-xl border border-border/40 p-4">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium">{label}</span>
        <span className="text-sm text-muted-foreground">
          {numberFormat.format(entry.used)}
          {unlimited ? " / unlimited" : ` / ${numberFormat.format(entry.limit)}`}
        </span>
      </div>
      <div className="mt-3 h-2 overflow-hidden rounded-full bg-foreground/10">
        <div
          className="h-full rounded-full bg-primary transition-all"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

export default function BillingPage() {
  const { getAuthHeader } = useAuth();
  const [openingPortal, setOpeningPortal] = useState(false);

  const planQuery = useQuery<CurrentPlan | null>({
    queryKey: ["billingCurrentPlan"],
    queryFn: async () => {
      const res = await fetch(apiUrl("/billing/current-plan"), {
        headers: { ...getAuthHeader() },
      });
      // 404 means "no active subscription" — a valid state, not an error.
      if (res.status === 404) return null;
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Failed to load subscription"));
      }
      return (await res.json()) as CurrentPlan;
    },
  });

  const usageQuery = useQuery<UsageSummary>({
    queryKey: ["adminUsage"],
    queryFn: async () => {
      const res = await fetch(apiUrl("/admin/usage"), {
        headers: { ...getAuthHeader() },
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Failed to load usage"));
      }
      return (await res.json()) as UsageSummary;
    },
  });

  const openPortal = async () => {
    setOpeningPortal(true);
    try {
      const res = await fetch(apiUrl("/billing/portal"), {
        method: "POST",
        headers: { ...getAuthHeader() },
      });
      if (!res.ok) {
        throw new Error(
          await extractApiError(res, "Could not open the billing portal")
        );
      }
      const { url } = (await res.json()) as { url: string };
      window.location.href = url;
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not open billing portal");
      setOpeningPortal(false);
    }
  };

  const plan = planQuery.data;

  return (
    <main id="main-content" className="relative min-h-screen px-4 py-6 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-4xl">
        <nav className="mb-6 flex items-center justify-between rounded-2xl bg-white/40 p-4 backdrop-blur dark:bg-white/[0.03]">
          <div className="flex items-center gap-3">
            <Link href="/admin">
              <Button variant="ghost" size="icon" className="rounded-xl" aria-label="Back to admin">
                <ArrowLeft className="size-5" />
              </Button>
            </Link>
            <div>
              <h1 className="text-xl font-semibold">Billing &amp; Tenant Quotas</h1>
              <p className="text-xs text-muted-foreground">
                Subscription status and live quota consumption
              </p>
            </div>
          </div>
        </nav>

        <Card className="p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <h2 className="text-lg font-semibold">Current subscription</h2>
              {planQuery.isLoading && (
                <p className="mt-2 text-sm text-muted-foreground">Loading subscription...</p>
              )}
              {planQuery.isError && (
                <p role="alert" className="mt-2 text-sm text-red-500">
                  {(planQuery.error as Error).message}
                </p>
              )}
              {!planQuery.isLoading && !planQuery.isError && !plan && (
                <p className="mt-2 text-sm text-muted-foreground">
                  No active subscription is linked to this tenant. Contact your account
                  manager to activate a plan.
                </p>
              )}
              {plan && (
                <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
                  <div>
                    <dt className="text-muted-foreground">Status</dt>
                    <dd className="font-medium capitalize">{plan.status}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Plan ID</dt>
                    <dd className="font-mono text-xs">{plan.plan_id}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Stripe subscription</dt>
                    <dd className="font-mono text-xs">
                      {plan.stripe_subscription_id ?? "Not linked"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Stripe customer</dt>
                    <dd className="font-mono text-xs">
                      {plan.stripe_customer_id ?? "Not linked"}
                    </dd>
                  </div>
                </dl>
              )}
            </div>
            <Button
              onClick={openPortal}
              disabled={openingPortal}
              className="rounded-xl"
            >
              {openingPortal ? (
                <Loader2 className="mr-2 size-4 animate-spin" />
              ) : (
                <CreditCard className="mr-2 size-4" />
              )}
              Manage subscription
              <ExternalLink className="ml-2 size-4" />
            </Button>
          </div>
        </Card>

        <Card className="mt-6 p-6">
          <h2 className="text-lg font-semibold">Quota usage</h2>
          {usageQuery.isLoading && (
            <p className="mt-2 text-sm text-muted-foreground">Loading usage...</p>
          )}
          {usageQuery.isError && (
            <p role="alert" className="mt-2 text-sm text-red-500">
              {(usageQuery.error as Error).message}
            </p>
          )}
          {usageQuery.data && (
            <div className="mt-4 grid gap-3">
              <QuotaBar label="Users" entry={usageQuery.data.users} />
              <QuotaBar label="Documents" entry={usageQuery.data.documents} />
              <QuotaBar label="Tokens this month" entry={usageQuery.data.tokens} />
            </div>
          )}
        </Card>
      </div>
    </main>
  );
}
