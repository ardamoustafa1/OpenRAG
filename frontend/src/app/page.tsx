"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import {
  ArrowRight,
  BrainCircuit,
  CheckCircle2,
  DatabaseZap,
  FileSearch,
  LockKeyhole,
  MessageSquareText,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const signals = [
  { label: "Latency", value: "214ms", tone: "bg-emerald-500" },
  { label: "Grounded answers", value: "98.7%", tone: "bg-blue-500" },
  { label: "Indexed docs", value: "1.2M", tone: "bg-amber-500" },
];

const capabilities = [
  {
    icon: ShieldCheck,
    title: "Private by design",
    body: "Tenant isolation, SSO, audit trails, and guarded prompts are built into the daily workflow.",
  },
  {
    icon: FileSearch,
    title: "Answers with evidence",
    body: "Every response can point back to the documents, owners, and policies it used.",
  },
  {
    icon: DatabaseZap,
    title: "Operations ready",
    body: "Quota visibility, ingestion state, model usage, and reliability signals stay in one polished cockpit.",
  },
];

export default function Home() {
  return (
    <main className="relative min-h-screen overflow-hidden px-4 py-5 text-foreground sm:px-6 lg:px-8">
      <div className="animated-grid pointer-events-none absolute inset-x-0 top-0 h-[520px]" />

      <motion.nav 
        initial={{ opacity: 0, y: -20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
        className="premium-surface relative z-10 mx-auto flex max-w-7xl items-center justify-between rounded-2xl px-3 py-3 sm:px-4">
        <Link href="/" className="flex items-center gap-3">
          <span className="grid size-10 place-items-center rounded-xl bg-foreground text-background shadow-sm">
            <BrainCircuit className="size-5" />
          </span>
          <span>
            <span className="block text-sm font-semibold leading-none">Enterprise AI</span>
            <span className="mt-1 block text-xs text-muted-foreground">Secure intelligence layer</span>
          </span>
        </Link>
        <div className="flex flex-wrap items-center gap-1 text-sm text-muted-foreground md:gap-3">
          <Link className="rounded-lg px-2 py-2 transition-all duration-300 hover:bg-foreground/5 hover:text-foreground active:scale-95 sm:px-3" href="/chat">
            Chat
          </Link>
          <Link className="rounded-lg px-2 py-2 transition-all duration-300 hover:bg-foreground/5 hover:text-foreground active:scale-95 sm:px-3" href="/admin">
            Admin
          </Link>
          <Link className="rounded-lg px-2 py-2 transition-all duration-300 hover:bg-foreground/5 hover:text-foreground active:scale-95 sm:px-3" href="/login">
            Login
          </Link>
        </div>
        <Link
          href="/chat"
          className={cn(buttonVariants(), "h-10 rounded-xl px-4 shadow-lg shadow-blue-950/10 transition-all duration-300 hover:scale-[1.02] hover:shadow-blue-950/20 active:scale-95")}
        >
          Open workspace
          <ArrowRight className="ml-1 size-4 transition-transform group-hover:translate-x-1" />
        </Link>
      </motion.nav>

      <section className="relative z-10 mx-auto grid max-w-7xl gap-10 pb-16 pt-14 lg:grid-cols-[0.92fr_1.08fr] lg:items-center lg:pb-20 lg:pt-20">
        <motion.div 
          initial={{ opacity: 0, y: 30 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.8, delay: 0.1, ease: [0.16, 1, 0.3, 1] }}
          className="max-w-2xl">
          <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-foreground/10 bg-white/55 px-3 py-1.5 text-sm text-muted-foreground shadow-sm backdrop-blur dark:bg-white/5">
            <Sparkles className="size-4 text-primary" />
            Air-gapped AI, dressed like a flagship product.
          </div>
          <h1 className="text-balance text-5xl font-semibold tracking-tight sm:text-6xl lg:text-7xl">
            <span className="bg-gradient-to-br from-foreground to-foreground/60 bg-clip-text text-transparent">Enterprise AI that feels</span><br/>
            <span className="bg-gradient-to-br from-foreground/80 to-foreground/40 bg-clip-text text-transparent">impossibly refined.</span>
          </h1>
          <p className="mt-6 max-w-xl text-lg leading-8 text-muted-foreground">
            A secure assistant, knowledge engine, and admin command center with the clarity of native software and the depth operators need.
          </p>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <Link
              href="/chat"
              className={cn(
                buttonVariants({ size: "lg" }),
                "group h-12 rounded-xl px-5 text-base shadow-xl shadow-blue-950/15 transition-all duration-300 hover:scale-[1.02] hover:shadow-2xl hover:shadow-blue-950/25 active:scale-95"
              )}
            >
              Try the assistant
              <MessageSquareText className="ml-2 size-5 transition-transform group-hover:scale-110" />
            </Link>
            <Link
              href="/admin"
              className={cn(
                buttonVariants({ variant: "outline", size: "lg" }),
                "h-12 rounded-xl border-foreground/10 bg-white/50 px-5 text-base backdrop-blur transition-all duration-300 hover:bg-white/70 hover:shadow-lg dark:bg-white/5 dark:hover:bg-white/10 active:scale-95"
              )}
            >
              View control center
            </Link>
          </div>
          <div className="mt-9 grid gap-3 sm:grid-cols-3">
            {signals.map((signal) => (
              <div key={signal.label} className="premium-surface rounded-2xl p-4">
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <span className={`size-2 rounded-full ${signal.tone}`} />
                  {signal.label}
                </div>
                <div className="mt-2 text-2xl font-semibold tracking-tight">{signal.value}</div>
              </div>
            ))}
          </div>
        </motion.div>

        <motion.div 
          initial={{ opacity: 0, scale: 0.95, filter: "blur(10px)" }}
          animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
          transition={{ duration: 1, delay: 0.2, ease: [0.16, 1, 0.3, 1] }}
          className="motion-float relative min-h-[560px] lg:min-h-[650px]">
          <div className="premium-surface shine absolute inset-x-0 top-2 rounded-[2rem] p-3 shadow-2xl">
            <div className="rounded-[1.45rem] border border-white/50 bg-slate-950 p-3 text-white shadow-inner dark:border-white/10">
              <div className="mb-3 flex items-center justify-between px-2 pt-1">
                <div className="flex gap-1.5">
                  <span className="size-3 rounded-full bg-red-400" />
                  <span className="size-3 rounded-full bg-amber-300" />
                  <span className="size-3 rounded-full bg-emerald-400" />
                </div>
                <span className="text-xs text-white/45">secure-workspace.local</span>
              </div>
              <div className="grid gap-3 lg:grid-cols-[0.7fr_1.3fr]">
                <aside className="rounded-2xl bg-white/[0.06] p-4">
                  <div className="mb-5 flex items-center gap-3">
                    <span className="grid size-10 place-items-center rounded-xl bg-white text-slate-950">
                      <LockKeyhole className="size-5" />
                    </span>
                    <div>
                      <p className="text-sm font-medium">Acme Private Cloud</p>
                      <p className="text-xs text-white/45">Tenant healthy</p>
                    </div>
                  </div>
                  {["Legal knowledge", "Support answers", "Security policy", "Revenue ops"].map((item, index) => (
                    <div
                      key={item}
                      className="mb-2 flex items-center justify-between rounded-xl bg-white/[0.04] px-3 py-2 text-sm text-white/75"
                    >
                      {item}
                      <span className="text-xs text-emerald-300">{index === 0 ? "Live" : "Ready"}</span>
                    </div>
                  ))}
                </aside>
                <div className="space-y-3">
                  <div className="rounded-2xl bg-white/[0.08] p-4">
                    <div className="flex items-center justify-between">
                      <div>
                        <p className="text-xs uppercase tracking-[0.22em] text-white/40">Assistant</p>
                        <h2 className="mt-1 text-xl font-semibold">Policy review in progress</h2>
                      </div>
                      <span className="rounded-full bg-emerald-400/15 px-3 py-1 text-xs text-emerald-200">
                        Grounded
                      </span>
                    </div>
                    <div className="mt-5 space-y-3">
                      <div className="ml-auto max-w-[80%] rounded-2xl bg-blue-400 px-4 py-3 text-sm text-blue-950">
                        Summarize termination risk for the new vendor clause.
                      </div>
                      <div className="max-w-[86%] rounded-2xl bg-white px-4 py-3 text-sm leading-6 text-slate-900">
                        The clause is acceptable with two changes. I found matching precedent in Vendor MSA 2025 and Procurement Policy 4.2.
                      </div>
                    </div>
                  </div>
                  <div className="grid grid-cols-3 gap-3">
                    {["Audit", "Quota", "Models"].map((item, index) => (
                      <div key={item} className="rounded-2xl bg-white/[0.07] p-4">
                        <p className="text-xs text-white/45">{item}</p>
                        <p className="mt-2 text-lg font-semibold">{["100%", "28%", "4"][index]}</p>
                      </div>
                    ))}
                  </div>
                  <div className="rounded-2xl bg-white/[0.07] p-4">
                    <div className="mb-3 flex items-center justify-between text-sm">
                      <span className="text-white/65">Document ingestion</span>
                      <span className="text-emerald-200">1,204 indexed</span>
                    </div>
                    <div className="h-2 rounded-full bg-white/10">
                      <div className="h-full w-[72%] rounded-full bg-gradient-to-r from-blue-300 via-emerald-300 to-amber-200" />
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
          </motion.div>
      </section>

      <section className="relative z-10 mx-auto grid max-w-7xl gap-4 pb-14 md:grid-cols-3">
        {capabilities.map((item, index) => {
          const Icon = item.icon;
          return (
            <motion.article
              key={item.title}
              initial={{ opacity: 0, y: 30 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true, margin: "-50px" }}
              transition={{ duration: 0.6, delay: index * 0.1, ease: [0.16, 1, 0.3, 1] }}
              className="premium-surface group rounded-3xl p-6 transition-all duration-500 ease-out hover:-translate-y-2 hover:shadow-[0_20px_40px_-15px_rgba(0,0,0,0.1)] dark:hover:shadow-[0_20px_40px_-15px_rgba(255,255,255,0.05)]"
            >
              <span className="mb-5 grid size-12 place-items-center rounded-2xl bg-foreground text-background transition-transform duration-500 group-hover:scale-110 group-hover:rotate-3">
                <Icon className="size-5" />
              </span>
              <h3 className="text-xl font-semibold tracking-tight">{item.title}</h3>
              <p className="mt-3 leading-7 text-muted-foreground">{item.body}</p>
              <div className="mt-5 flex items-center gap-2 text-sm font-medium text-primary opacity-80 transition-opacity duration-300 group-hover:opacity-100">
                <CheckCircle2 className="size-4" />
                Production-grade
              </div>
            </motion.article>
          );
        })}
      </section>
    </main>
  );
}
