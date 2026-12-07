"use client";

import { useState, useEffect, useCallback } from "react";
import { getMe, logoutSession, type UserResponse, ApiError } from "@/lib/api";

// A transient /me failure (network blip, 5xx) must not wipe a valid session —
// wait a beat and retry once before giving up (UAT gap G-07-4).
const TRANSIENT_RETRY_DELAY_MS = 600;

export interface AuthState {
  user: UserResponse | null;
  token: string | null;
  loading: boolean;
  logout: () => void;
}

export function useAuth(): AuthState {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;

    (async () => {
      try {
        const u = await getMe();
        if (!cancelled) setUser(u);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          if (!cancelled) setUser(null);
        } else {
          await new Promise((resolve) => setTimeout(resolve, TRANSIENT_RETRY_DELAY_MS));
          if (cancelled) return;
          try {
            const u = await getMe();
            if (!cancelled) setUser(u);
          } catch {
            if (!cancelled) setUser(null);
          }
        }
      }
    })().finally(() => {
      if (!cancelled) setLoading(false);
    });

    return () => {
      cancelled = true;
    };
  }, []);

  const logout = useCallback(() => {
    void logoutSession().catch(() => undefined);
    setUser(null);
  }, []);

  return { user, token: null, loading, logout };
}
