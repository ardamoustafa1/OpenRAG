"use client";

import React, { useState } from "react";
import {
  ArrowRight,
  Box,
  CheckCircle2,
  Database,
  Loader2,
  Server,
  Terminal,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiUrl, extractApiError } from "@/lib/api";
import { useAuth } from "@/lib/useAuth";

interface ProvisionedTenant {
  id: string;
  name: string;
  slug: string;
  plan: string;
}

const PLANS = ["starter", "pro", "enterprise"] as const;

/**
 * Post-deployment onboarding.
 *
 * Infrastructure (PostgreSQL, Qdrant, MinIO, Redis, the LLM backend) is
 * configured out-of-band via `.env` + `install.sh` — a browser page cannot and
 * should not provision it. What this screen genuinely does is provision a
 * tenant and its admin account through POST /api/v1/tenants, which requires an
 * authenticated super admin (created by `scripts/seed.py` during install).
 */
export default function SetupWizardPage() {
  const router = useRouter();
  const { getAuthHeader, isAuthenticated } = useAuth();

  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [plan, setPlan] = useState<string>(PLANS[0]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [created, setCreated] = useState<ProvisionedTenant | null>(null);

  const handleProvision = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !slug.trim() || !adminEmail.trim()) {
      toast.error("Name, slug, and admin email are required.");
      return;
    }

    setIsSubmitting(true);
    try {
      const res = await fetch(apiUrl("/tenants"), {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeader() },
        body: JSON.stringify({
          name: name.trim(),
          slug: slug.trim(),
          admin_email: adminEmail.trim(),
          plan,
        }),
      });

      if (res.status === 401 || res.status === 403) {
        throw new Error(
          "Provisioning a tenant requires a signed-in super admin account."
        );
      }
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Could not provision tenant"));
      }

      const tenant = (await res.json()) as ProvisionedTenant;
      setCreated(tenant);
      toast.success(`Tenant "${tenant.name}" provisioned`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Provisioning failed");
    } finally {
      setIsSubmitting(false);
    }
  };

  if (created) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-background p-6">
        <div className="motion-rise flex max-w-md flex-col items-center text-center">
          <div className="mb-6 flex size-20 items-center justify-center rounded-full bg-emerald-500/20 text-emerald-500">
            <CheckCircle2 className="size-10" />
          </div>
          <h1 className="mb-2 text-3xl font-bold tracking-tight">Tenant provisioned</h1>
          <p className="mb-2 text-muted-foreground">
            <span className="font-medium text-foreground">{created.name}</span> (
            <code className="font-mono text-sm">{created.slug}</code>) is ready on the{" "}
            {created.plan} plan.
          </p>
          <p className="mb-8 text-sm text-muted-foreground">
            An invitation was sent to the admin address. Create a collection and
            upload documents to start using retrieval.
          </p>
          <Button size="lg" className="w-full" onClick={() => router.push("/admin")}>
            Go to Admin Dashboard
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="mt-2"
            onClick={() => setCreated(null)}
          >
            Provision another tenant
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-muted/30">
      <div className="mx-auto mb-12 mt-12 w-full max-w-3xl px-4">
        <div className="mb-8 flex flex-col items-center text-center">
          <div className="mb-4 flex size-14 items-center justify-center rounded-2xl bg-primary text-primary-foreground shadow-lg">
            <Box className="size-7" />
          </div>
          <h1 className="text-3xl font-bold tracking-tight">OpenRAG Onboarding</h1>
          <p className="mt-2 text-muted-foreground">
            Provision your first tenant after deployment.
          </p>
        </div>

        <section className="mb-6 rounded-2xl border bg-card p-6 shadow-sm">
          <h2 className="flex items-center gap-2 text-lg font-semibold">
            <Terminal className="size-5 text-primary" />
            Infrastructure is configured outside this screen
          </h2>
          <p className="mt-2 text-sm text-muted-foreground">
            PostgreSQL, Qdrant, object storage, and the model backend are set through{" "}
            <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">.env</code>{" "}
            and{" "}
            <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
              install.sh
            </code>
            , then applied by{" "}
            <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
              docker compose
            </code>{" "}
            and the Alembic migrations. The browser cannot reach those services
            directly, so nothing here changes them.
          </p>
          <ul className="mt-4 space-y-2 text-sm text-muted-foreground">
            <li className="flex items-start gap-2">
              <Database className="mt-0.5 size-4 shrink-0 text-primary" />
              <span>
                Database and vector store connection strings live in{" "}
                <code className="font-mono text-xs">.env</code> (
                <code className="font-mono text-xs">DATABASE_URL</code>,{" "}
                <code className="font-mono text-xs">QDRANT_URL</code>).
              </span>
            </li>
            <li className="flex items-start gap-2">
              <Server className="mt-0.5 size-4 shrink-0 text-primary" />
              <span>
                The generation and embedding providers are selected via the LLM
                settings in the same file.
              </span>
            </li>
            <li className="flex items-start gap-2">
              <Terminal className="mt-0.5 size-4 shrink-0 text-primary" />
              <span>
                The first super-admin account is created by{" "}
                <code className="font-mono text-xs">scripts/seed.py</code> during
                install. Sign in with it before provisioning tenants below.
              </span>
            </li>
          </ul>
        </section>

        <form
          onSubmit={handleProvision}
          className="rounded-2xl border bg-card p-6 shadow-sm sm:p-10"
        >
          <h2 className="text-xl font-semibold">Provision a tenant</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Creates the tenant, its default collection, quotas, and the admin user
            invitation. Requires super-admin privileges.
          </p>

          {!isAuthenticated && (
            <p
              role="status"
              className="mt-4 rounded-xl border border-amber-500/30 bg-amber-400/10 px-4 py-3 text-sm text-amber-700 dark:text-amber-200"
            >
              You are not signed in.{" "}
              <Link href="/login" className="font-medium underline">
                Sign in as a super admin
              </Link>{" "}
              to provision a tenant.
            </p>
          )}

          <div className="mt-6 space-y-4">
            <div className="grid gap-2">
              <Label htmlFor="tenant-name">Organization name</Label>
              <Input
                id="tenant-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Acme Corp"
                required
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="tenant-slug">Slug</Label>
              <Input
                id="tenant-slug"
                value={slug}
                onChange={(e) =>
                  setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "-"))
                }
                placeholder="acme-corp"
                required
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="admin-email">Tenant admin email</Label>
              <Input
                id="admin-email"
                type="email"
                value={adminEmail}
                onChange={(e) => setAdminEmail(e.target.value)}
                placeholder="admin@acme.com"
                required
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="tenant-plan">Plan</Label>
              <select
                id="tenant-plan"
                value={plan}
                onChange={(e) => setPlan(e.target.value)}
                className="h-10 rounded-md border border-input bg-background px-3 text-sm"
              >
                {PLANS.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="mt-8 flex items-center justify-end border-t pt-6">
            <Button type="submit" disabled={isSubmitting} className="min-w-[160px]">
              {isSubmitting && <Loader2 className="mr-2 size-4 animate-spin" />}
              {isSubmitting ? "Provisioning..." : "Provision tenant"}
              {!isSubmitting && <ArrowRight className="ml-2 size-4" />}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
