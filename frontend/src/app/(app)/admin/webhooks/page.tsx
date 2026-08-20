"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Globe, Loader2, Plus, Send } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiUrl, extractApiError } from "@/lib/api";
import { useAuth } from "@/lib/useAuth";

interface Webhook {
  id: string;
  url: string;
  events: string[];
  is_active: boolean;
  /** Only returned by the create call — shown once so it can be copied. */
  secret?: string;
}

const EVENTS = ["document.ingested", "document.failed", "chat.completed"] as const;

const webhooksQueryKey = ["webhooks"] as const;

export default function WebhooksPage() {
  const { getAuthHeader } = useAuth();
  const queryClient = useQueryClient();
  const [url, setUrl] = useState("");
  const [event, setEvent] = useState<string>(EVENTS[0]);
  const [newSecret, setNewSecret] = useState<string | null>(null);
  const [testingId, setTestingId] = useState<string | null>(null);

  const listQuery = useQuery<Webhook[]>({
    queryKey: webhooksQueryKey,
    queryFn: async () => {
      const res = await fetch(apiUrl("/webhooks"), {
        headers: { ...getAuthHeader() },
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Failed to load webhooks"));
      }
      return (await res.json()) as Webhook[];
    },
  });

  const createMutation = useMutation({
    mutationFn: async (payload: { url: string; events: string[] }) => {
      const res = await fetch(apiUrl("/webhooks"), {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeader() },
        body: JSON.stringify({ ...payload, is_active: true }),
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Could not register webhook"));
      }
      return (await res.json()) as Webhook;
    },
    onSuccess: (created) => {
      setUrl("");
      setNewSecret(created.secret ?? null);
      toast.success("Webhook registered");
      queryClient.invalidateQueries({ queryKey: webhooksQueryKey });
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const handleAddWebhook = () => {
    if (!url.trim()) {
      toast.error("Enter the endpoint URL first.");
      return;
    }
    createMutation.mutate({ url: url.trim(), events: [event] });
  };

  const handleTest = async (id: string) => {
    setTestingId(id);
    try {
      const res = await fetch(apiUrl(`/webhooks/${id}/test`), {
        method: "POST",
        headers: { ...getAuthHeader() },
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Test delivery failed"));
      }
      const data = (await res.json()) as { status?: string };
      toast.success(data.status ?? "Test event queued");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Test delivery failed");
    } finally {
      setTestingId(null);
    }
  };

  const webhooks = listQuery.data ?? [];

  return (
    <main id="main-content" className="relative min-h-screen px-4 py-6 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-7xl">
        <nav className="mb-6 flex items-center justify-between rounded-2xl bg-white/40 p-4 backdrop-blur dark:bg-white/[0.03]">
          <div className="flex items-center gap-3">
            <Link href="/admin">
              <Button variant="ghost" size="icon" className="rounded-xl" aria-label="Back to admin">
                <ArrowLeft className="size-5" />
              </Button>
            </Link>
            <div>
              <h1 className="text-xl font-semibold">Outbound Webhooks</h1>
              <p className="text-xs text-muted-foreground">Subscribe external services to OpenRAG events</p>
            </div>
          </div>
        </nav>

        <Card className="p-6">
          <h2 className="text-lg font-semibold">Register New Webhook Endpoint</h2>
          <div className="mt-4 flex flex-col gap-4 sm:flex-row">
            <Input
              placeholder="https://your-domain.com/webhooks"
              aria-label="Webhook endpoint URL"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              className="flex-1 rounded-xl"
            />
            <select
              value={event}
              aria-label="Event type"
              onChange={(e) => setEvent(e.target.value)}
              className="rounded-xl border border-input bg-background px-3 py-2 text-sm"
            >
              {EVENTS.map((e) => (
                <option key={e} value={e}>
                  {e}
                </option>
              ))}
            </select>
            <Button
              onClick={handleAddWebhook}
              disabled={createMutation.isPending}
              className="rounded-xl"
            >
              {createMutation.isPending ? (
                <Loader2 className="mr-2 size-4 animate-spin" />
              ) : (
                <Plus className="mr-2 size-4" />
              )}
              Add Webhook
            </Button>
          </div>
          {newSecret && (
            <div className="mt-4 rounded-xl border border-amber-500/30 bg-amber-400/10 p-4 text-sm">
              <p className="font-medium">Signing secret (shown only once)</p>
              <code className="mt-2 block break-all font-mono text-xs">{newSecret}</code>
            </div>
          )}
        </Card>

        <Card className="mt-6 p-6">
          <h2 className="text-lg font-semibold">Active Webhook Subscriptions</h2>

          {listQuery.isLoading && (
            <p className="mt-4 text-sm text-muted-foreground">Loading webhooks...</p>
          )}
          {listQuery.isError && (
            <p role="alert" className="mt-4 text-sm text-red-500">
              {(listQuery.error as Error).message}
            </p>
          )}
          {!listQuery.isLoading && !listQuery.isError && webhooks.length === 0 && (
            <p className="mt-4 text-sm text-muted-foreground">
              No webhooks registered yet.
            </p>
          )}

          <div className="mt-4 space-y-3">
            {webhooks.map((wh) => (
              <div key={wh.id} className="flex items-center justify-between rounded-xl border border-border/40 p-4">
                <div className="flex min-w-0 items-center gap-3">
                  <Globe className="size-5 shrink-0 text-primary" />
                  <div className="min-w-0">
                    <div className="truncate font-medium">{wh.url}</div>
                    <div className="text-xs text-muted-foreground">
                      Events: {wh.events.join(", ")}
                    </div>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <span
                    className={`rounded-full px-2.5 py-1 text-xs font-semibold ${
                      wh.is_active
                        ? "bg-emerald-500/10 text-emerald-600"
                        : "bg-muted text-muted-foreground"
                    }`}
                  >
                    {wh.is_active ? "Active" : "Paused"}
                  </span>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="rounded-lg"
                    onClick={() => handleTest(wh.id)}
                    disabled={testingId === wh.id}
                    aria-label={`Send test event to ${wh.url}`}
                  >
                    {testingId === wh.id ? (
                      <Loader2 className="mr-2 size-4 animate-spin" />
                    ) : (
                      <Send className="mr-2 size-4" />
                    )}
                    Test
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </main>
  );
}
