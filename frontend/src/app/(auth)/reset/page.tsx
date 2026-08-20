"use client";

import { useState } from "react";
import Link from "next/link";
import { toast } from "sonner";
import { ArrowLeft, BrainCircuit, Mail } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export default function ResetPage() {
  const [email, setEmail] = useState("");
  const [isLoading, setIsLoading] = useState(false);

  const handleReset = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);

    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/api/v1/auth/password-reset`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      });

      if (response.ok) {
        toast.success("If that email exists, a reset link has been sent.");
      } else {
        toast.error("Failed to request password reset.");
      }
    } catch {
      toast.error("Network error. Please try again later.");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 p-4">
      <div className="w-full max-w-md premium-surface rounded-[1.75rem] p-6 sm:p-8">
        <div className="mb-7 text-center">
          <span className="mx-auto mb-5 grid size-12 place-items-center rounded-2xl bg-foreground text-background">
            <BrainCircuit className="size-5" />
          </span>
          <h2 className="text-3xl font-semibold tracking-tight">Reset password</h2>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">
            Enter your email to receive a reset link.
          </p>
        </div>

        <form className="space-y-4" onSubmit={handleReset}>
          <div className="space-y-2">
            <Label htmlFor="email">Email</Label>
            <div className="relative">
              <Mail className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                id="email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.com"
                required
                className="h-12 rounded-xl bg-white/45 pl-10 dark:bg-white/[0.04]"
              />
            </div>
          </div>
          
          <Button
            type="submit"
            disabled={isLoading}
            className="h-12 w-full rounded-xl text-base shadow-xl"
          >
            {isLoading ? "Sending..." : "Send reset link"}
          </Button>
        </form>

        <div className="mt-6 text-center">
          <Link href="/login" className="inline-flex items-center text-sm font-medium text-primary hover:underline">
            <ArrowLeft className="mr-2 size-4" />
            Back to sign in
          </Link>
        </div>
      </div>
    </main>
  );
}
