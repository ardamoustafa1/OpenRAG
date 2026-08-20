/**
 * useAuth — Minimal auth hook for reading the JWT token from localStorage.
 *
 * In a production app, consider:
 * - httpOnly cookies (server-side, more secure)
 * - NextAuth.js for full auth session management
 * - Zustand/Jotai store for client-side state
 *
 * This hook provides a simple client-side token retrieval mechanism.
 */

"use client";

import { useSession, signOut } from "next-auth/react";
import { useCallback } from "react";

export interface AuthState {
  token: string | null;
  isAuthenticated: boolean;
  clearToken: () => void;
  getAuthHeader: () => Record<string, string>;
  fetchWithAuth: (url: string, options?: RequestInit) => Promise<Response>;
}

export function useAuth(): AuthState {
  const { data: session, status, update } = useSession();
  
  const sess = session as { accessToken?: string; refreshToken?: string } | null;
  const token = sess?.accessToken || null;
  const refreshToken = sess?.refreshToken || null;
  const isAuthenticated = status === "authenticated";

  const clearToken = useCallback(() => {
    signOut({ callbackUrl: "/login" });
  }, []);

  const getAuthHeader = useCallback((): Record<string, string> => {
    if (token) {
      return { Authorization: `Bearer ${token}` };
    }
    return {};
  }, [token]);

  const attemptRefresh = useCallback(async () => {
    if (!refreshToken) return null;
    
    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/api/v1/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      
      if (response.ok) {
        const data = await response.json();
        // Update next-auth session with new tokens
        await update({
          accessToken: data.access_token,
          refreshToken: data.refresh_token,
        });
        return data.access_token;
      }
    } catch (e) {
      console.error("Failed to refresh token", e);
    }
    
    // If refresh fails, log out
    clearToken();
    return null;
  }, [refreshToken, update, clearToken]);

  const fetchWithAuth = useCallback(async (url: string, options: RequestInit = {}): Promise<Response> => {
    const currentToken = token;
    
    const makeRequest = (t: string | null) => {
      const headers = new Headers(options.headers || {});
      if (t) headers.set("Authorization", `Bearer ${t}`);
      // Assuming multi-tenant X-Tenant-ID is handled similarly or globally injected
      return fetch(url, { ...options, headers });
    };

    let response = await makeRequest(currentToken);

    // If unauthorized, attempt a refresh
    if (response.status === 401 && refreshToken) {
      const newToken = await attemptRefresh();
      if (newToken) {
        // Retry with new token
        response = await makeRequest(newToken);
      }
    }

    return response;
  }, [token, refreshToken, attemptRefresh]);

  return {
    token,
    isAuthenticated,
    clearToken,
    getAuthHeader,
    fetchWithAuth,
  };
}
