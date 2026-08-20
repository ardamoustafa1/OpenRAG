"use client";

import { useQuery } from "@tanstack/react-query";
import { apiUrl, extractApiError, type Collection } from "@/lib/api";
import { useAuth } from "@/lib/useAuth";

export const collectionsQueryKey = ["collections"] as const;

/**
 * Fetches the tenant's document collections from GET /api/v1/collections.
 */
export function useCollections() {
  const { getAuthHeader } = useAuth();

  return useQuery<Collection[]>({
    queryKey: collectionsQueryKey,
    queryFn: async () => {
      const res = await fetch(apiUrl("/collections"), {
        headers: { ...getAuthHeader() },
      });
      if (!res.ok) {
        throw new Error(await extractApiError(res, "Failed to load collections"));
      }
      const data = await res.json();
      return Array.isArray(data) ? (data as Collection[]) : [];
    },
  });
}
