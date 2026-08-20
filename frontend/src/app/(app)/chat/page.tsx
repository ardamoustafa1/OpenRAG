"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import {
  Activity,
  BrainCircuit,
  ChevronRight,
  Database,
  FileText,
  LockKeyhole,
  MessageSquareText,
  ShieldCheck,
  Sparkles,
  Menu,
} from "lucide-react";
import { ChatPanel } from "@/components/chat/ChatPanel";
import { Sheet, SheetContent, SheetTrigger } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { useCollections } from "@/lib/useCollections";
import type { Collection } from "@/lib/api";

/** Sentinel for "search every collection the tenant owns". */
const ALL = "__all__";

interface SpaceListProps {
  collections: Collection[];
  isLoading: boolean;
  isError: boolean;
  selected: string | null;
  onSelect: (id: string) => void;
  navLabel: string;
}

function SpaceList({
  collections,
  isLoading,
  isError,
  selected,
  onSelect,
  navLabel,
}: SpaceListProps) {
  if (isLoading) {
    return (
      <div className="space-y-2" aria-busy="true">
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-14 animate-pulse rounded-2xl bg-foreground/10" />
        ))}
      </div>
    );
  }

  if (isError) {
    return (
      <p className="px-2 text-sm text-red-500">
        Could not load knowledge spaces. Check your connection and reload.
      </p>
    );
  }

  if (collections.length === 0) {
    return (
      <p className="px-2 text-sm text-muted-foreground">
        No knowledge spaces yet. Create a collection and upload documents from the
        admin console.
      </p>
    );
  }

  const options: { id: string; name: string; count: string }[] = [
    {
      id: ALL,
      name: "All knowledge spaces",
      count: `${collections.length} collections`,
    },
    ...collections.map((c) => ({
      id: c.id,
      name: c.name,
      count:
        typeof c.document_count === "number" ? `${c.document_count} docs` : "—",
    })),
  ];

  return (
    <div className="space-y-2" role="navigation" aria-label={navLabel}>
      {options.map((space) => {
        const active = selected === space.id;
        return (
          <button
            key={space.id}
            type="button"
            onClick={() => onSelect(space.id)}
            aria-pressed={active}
            aria-current={active ? "page" : undefined}
            className={`group flex w-full items-center justify-between rounded-2xl px-3 py-3 text-left transition-all duration-300 ${
              active
                ? "bg-foreground text-background shadow-lg shadow-slate-950/10 scale-[1.02]"
                : "hover:bg-foreground/10 hover:scale-[1.01]"
            }`}
          >
            <span>
              <span className="block text-sm font-medium">{space.name}</span>
              <span
                className={`mt-1 block text-xs transition-colors duration-300 ${
                  active
                    ? "text-background/70"
                    : "text-muted-foreground group-hover:text-foreground/70"
                }`}
              >
                {space.count}
              </span>
            </span>
            <ChevronRight
              className="size-4 opacity-45 transition-all duration-300 group-hover:translate-x-1 group-hover:opacity-100"
              aria-hidden="true"
            />
          </button>
        );
      })}
    </div>
  );
}

export default function ChatPage() {
  const { data, isLoading, isError } = useCollections();
  const collections = useMemo(() => data ?? [], [data]);
  const [selected, setSelected] = useState<string | null>(null);

  // Collections the chat request will be scoped to.
  const selectedCollectionIds = useMemo(() => {
    if (!selected) return [];
    if (selected === ALL) return collections.map((c) => c.id);
    return collections.some((c) => c.id === selected) ? [selected] : [];
  }, [selected, collections]);

  const selectionLabel =
    selected === ALL
      ? "All knowledge spaces selected"
      : selectedCollectionIds.length === 1
        ? `${collections.find((c) => c.id === selected)?.name} selected`
        : "No knowledge space selected";

  const listProps = {
    collections,
    isLoading,
    isError,
    selected,
    onSelect: setSelected,
  };

  return (
    <main className="relative min-h-screen overflow-hidden p-3 sm:p-4">
      <div className="animated-grid pointer-events-none absolute inset-x-0 top-0 h-80" />
      <div className="relative z-10 grid min-h-[calc(100vh-1.5rem)] overflow-hidden rounded-[1.65rem] border border-white/60 bg-white/45 shadow-[0_8px_40px_-12px_rgba(0,0,0,0.1)] backdrop-blur-3xl dark:border-white/10 dark:bg-white/[0.04] sm:min-h-[calc(100vh-2rem)] lg:grid-cols-[300px_1fr]">
        <aside className="hidden border-r border-foreground/10 bg-white/30 p-4 backdrop-blur-md dark:bg-white/[0.02] lg:flex lg:flex-col">
          <Link href="/" className="mb-7 flex items-center gap-3 rounded-2xl px-2 py-1.5">
            <span className="grid size-11 place-items-center rounded-2xl bg-foreground text-background shadow-sm">
              <BrainCircuit className="size-5" />
            </span>
            <span>
              <span className="block text-sm font-semibold leading-none">Enterprise AI</span>
              <span className="mt-1 block text-xs text-muted-foreground">Private workspace</span>
            </span>
          </Link>

          <div className="premium-surface mb-4 rounded-3xl p-4">
            <div className="flex items-center justify-between">
              <span className="grid size-10 place-items-center rounded-2xl bg-emerald-400/15 text-emerald-600 dark:text-emerald-300">
                <ShieldCheck className="size-5" />
              </span>
              <span className="rounded-full bg-emerald-400/12 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-200">
                Verified
              </span>
            </div>
            <h2 className="mt-4 text-lg font-semibold tracking-tight">Grounded assistant</h2>
            <p className="mt-2 text-sm leading-6 text-muted-foreground">
              Retrieval is pinned to approved knowledge spaces with tenant-level isolation.
            </p>
          </div>

          <div className="mb-3 px-2 text-xs font-medium uppercase tracking-[0.18em] text-muted-foreground">
            Knowledge spaces
          </div>
          <SpaceList {...listProps} navLabel="Knowledge Spaces" />

          <div className="mt-auto grid gap-3">
            {[
              { icon: LockKeyhole, label: "Tenant boundary", value: "Strict" },
              { icon: Activity, label: "Collections", value: `${collections.length}` },
              { icon: Database, label: "Scope", value: `${selectedCollectionIds.length}` },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <div key={item.label} className="flex items-center gap-3 rounded-2xl bg-foreground/[0.04] p-3">
                  <Icon className="size-4 text-primary" />
                  <span className="min-w-0 flex-1 text-sm text-muted-foreground">{item.label}</span>
                  <span className="text-sm font-medium">{item.value}</span>
                </div>
              );
            })}
          </div>
        </aside>

        <section className="flex min-w-0 flex-col">
          <header className="flex min-h-20 items-center justify-between border-b border-foreground/10 bg-white/42 px-4 backdrop-blur-xl dark:bg-white/[0.03] sm:px-6">
            <div className="flex items-center gap-3">
              <Sheet>
                <SheetTrigger
                  render={
                    <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open mobile menu" />
                  }
                >
                  <Menu className="size-5" />
                </SheetTrigger>
                <SheetContent side="left" className="w-[300px] border-r-0 bg-white/95 p-6 backdrop-blur-2xl dark:bg-slate-950/95 sm:w-[350px]">
                  <Link href="/" className="mb-7 flex items-center gap-3 rounded-2xl px-2 py-1.5">
                    <span className="grid size-11 place-items-center rounded-2xl bg-foreground text-background shadow-sm">
                      <BrainCircuit className="size-5" />
                    </span>
                    <span>
                      <span className="block text-sm font-semibold leading-none">Enterprise AI</span>
                      <span className="mt-1 block text-xs text-muted-foreground">Private workspace</span>
                    </span>
                  </Link>
                  <div className="mb-3 px-2 text-xs font-medium uppercase tracking-[0.18em] text-muted-foreground">
                    Knowledge spaces
                  </div>
                  <SpaceList {...listProps} navLabel="Mobile Knowledge Spaces" />
                </SheetContent>
              </Sheet>

              <span className="grid size-11 place-items-center rounded-2xl bg-blue-500/12 text-primary">
                <MessageSquareText className="size-5" aria-hidden="true" />
              </span>
              <div>
                <div className="flex items-center gap-2">
                  <h1 className="text-lg font-semibold tracking-tight sm:text-xl">AI Assistant</h1>
                  <Sparkles className="size-4 text-amber-500" aria-hidden="true" />
                </div>
                <p className="text-sm text-muted-foreground">Ask with citations across approved documents.</p>
              </div>
            </div>
            <div className="hidden items-center gap-2 rounded-full border border-foreground/10 bg-white/55 px-3 py-2 text-sm text-muted-foreground backdrop-blur dark:bg-white/5 sm:flex" aria-live="polite">
              <FileText className="size-4 text-primary" aria-hidden="true" />
              {selectionLabel}
            </div>
          </header>
          <div className="min-h-0 flex-1">
            <ChatPanel collectionIds={selectedCollectionIds} />
          </div>
        </section>
      </div>
    </main>
  );
}
