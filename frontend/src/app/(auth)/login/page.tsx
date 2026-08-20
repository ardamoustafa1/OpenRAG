"use client";

import { useState } from "react";
import Link from "next/link";
import { signIn } from "next-auth/react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  ArrowRight,
  BrainCircuit,
  Building2,
  CheckCircle2,
  Fingerprint,
  KeyRound,
  LockKeyhole,
  Mail,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import { API_BASE } from "@/lib/api";

// Metadata cannot be exported from a Client Component directly. 
// Typically you'd put metadata in a layout or separate server component,
// but for this task we'll skip exporting metadata from this file to avoid errors.


const assurances = [
  "SAML 2.0 and OIDC ready",
  "Tenant-level encryption boundary",
  "Full audit trail for regulated teams",
];

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [isLoading, setIsLoading] = useState(false);

  /**
   * Hands the browser to the backend's OIDC entry point. The backend performs
   * the provider redirect and the callback, so this must be a full-page
   * navigation rather than a fetch.
   */
  const handleSso = (provider: "azure" | "google") => {
    window.location.href = `${API_BASE}/auth/oidc/${provider}/login`;
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);

    const result = await signIn("credentials", {
      email,
      password,
      redirect: false,
    });

    if (result?.error) {
      toast.error("Invalid credentials. Please try again.");
      setIsLoading(false);
    } else {
      toast.success("Successfully logged in!");
      router.push("/chat");
    }
  };

  return (
    <main id="main-content" className="relative grid min-h-screen overflow-hidden px-4 py-5 sm:px-6 lg:grid-cols-[1.08fr_0.92fr] lg:px-8">
      <div className="animated-grid pointer-events-none absolute inset-x-0 top-0 h-[520px]" />

      <section className="relative z-10 flex min-h-[42vh] flex-col justify-between rounded-[1.75rem] border border-white/55 bg-slate-950 p-6 text-white shadow-2xl shadow-slate-950/20 dark:border-white/10 lg:min-h-[calc(100vh-2.5rem)] lg:p-8">
        <div className="flex items-center justify-between">
          <Link href="/" className="flex items-center gap-3" aria-label="Return to Home">
            <span className="grid size-11 place-items-center rounded-2xl bg-white text-slate-950" aria-hidden="true">
              <BrainCircuit className="size-5" />
            </span>
            <span>
              <span className="block text-sm font-semibold leading-none">Enterprise AI</span>
              <span className="mt-1 block text-xs text-white/45">Private intelligence</span>
            </span>
          </Link>
          <span className="hidden items-center gap-2 rounded-full bg-white/10 px-3 py-1.5 text-sm text-white/70 sm:inline-flex">
            <ShieldCheck className="size-4 text-emerald-300" />
            SOC-ready
          </span>
        </div>

        <div className="motion-rise max-w-2xl py-12 lg:py-0">
          <div className="mb-5 inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1.5 text-sm text-white/70">
            <Sparkles className="size-4 text-amber-200" />
            Secure workspace access
          </div>
          <h1 className="text-balance text-4xl font-semibold tracking-tight sm:text-6xl">
            Sign in to the AI layer your data can trust.
          </h1>
          <p className="mt-5 max-w-xl text-lg leading-8 text-white/62">
            Review documents, ask cited questions, and manage private model workflows inside an isolated tenant boundary.
          </p>
          <div className="mt-8 grid gap-3 sm:grid-cols-3">
            {[
              { label: "Uptime", value: "99.98%" },
              { label: "Audit events", value: "24K" },
              { label: "Indexed docs", value: "1.2M" },
            ].map((item) => (
              <div key={item.label} className="rounded-2xl bg-white/[0.07] p-4">
                <p className="text-xs text-white/45">{item.label}</p>
                <p className="mt-2 text-2xl font-semibold">{item.value}</p>
              </div>
            ))}
          </div>
        </div>

        <div className="grid gap-3">
          {assurances.map((item) => (
            <div key={item} className="flex items-center gap-3 rounded-2xl bg-white/[0.06] px-4 py-3 text-sm text-white/72">
              <CheckCircle2 className="size-4 text-emerald-300" />
              {item}
            </div>
          ))}
        </div>
      </section>

      <section className="relative z-10 flex items-center justify-center py-8 lg:py-0">
        <div className="motion-rise w-full max-w-md">
          <div className="premium-surface rounded-[1.75rem] p-6 sm:p-8">
            <div className="mb-7">
              <span className="mb-5 grid size-12 place-items-center rounded-2xl bg-foreground text-background">
                <Fingerprint className="size-5" />
              </span>
              <h2 className="text-3xl font-semibold tracking-tight">Welcome back</h2>
              <p className="mt-2 text-sm leading-6 text-muted-foreground">
                Continue with SSO or use workspace credentials.
              </p>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => handleSso("azure")}
                className="h-12 rounded-xl border-foreground/10 bg-white/45 dark:bg-white/[0.04]"
              >
                <Building2 className="mr-2 size-4" />
                Azure AD
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => handleSso("google")}
                className="h-12 rounded-xl border-foreground/10 bg-white/45 dark:bg-white/[0.04]"
              >
                <KeyRound className="mr-2 size-4" />
                Google
              </Button>
            </div>

            <div className="my-6 flex items-center gap-3">
              <span className="h-px flex-1 bg-foreground/10" />
              <span className="text-xs font-medium uppercase tracking-[0.18em] text-muted-foreground">or</span>
              <span className="h-px flex-1 bg-foreground/10" />
            </div>

            <form className="space-y-4" onSubmit={handleLogin}>
              <div className="space-y-2">
                <Label htmlFor="email">Email</Label>
                <div className="relative">
                  <Mail className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    id="email"
                    type="email"
                    name="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="name@company.com"
                    required
                    className="h-12 rounded-xl bg-white/45 pl-10 dark:bg-white/[0.04]"
                  />
                </div>
              </div>
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label htmlFor="password">Password</Label>
                  <Link href="/reset" className="text-sm font-medium text-primary">
                    Reset
                  </Link>
                </div>
                <div className="relative">
                  <LockKeyhole className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    id="password"
                    type="password"
                    name="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                    className="h-12 rounded-xl bg-white/45 pl-10 dark:bg-white/[0.04]"
                  />
                </div>
              </div>
              <Button
                type="submit"
                disabled={isLoading}
                aria-disabled={isLoading}
                aria-label="Sign in to your account"
                className={cn(
                  "h-12 w-full rounded-xl text-base shadow-xl shadow-blue-950/15"
                )}
              >
                {isLoading ? "Signing in..." : "Sign in"}
                {!isLoading && <ArrowRight className="ml-2 size-5" />}
              </Button>
            </form>

            <p className="mt-6 text-center text-sm text-muted-foreground">
              Protected by tenant policy and audit logging.
            </p>
          </div>
        </div>
      </section>
    </main>
  );
}
