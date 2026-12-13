"use client";

import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { exchangeAuthCode } from "@/lib/api";

function getErrorMessage(error: string | null): string | null {
  if (!error) return null;
  switch (error) {
    case "email_conflict":
    case "already_linked":
      return null;
    case "auth_failed":
      return "Sign-in session expired or was cancelled. Please try signing in again.";
    case "provider_error":
    case "gateway_timeout":
    case "bad_gateway":
    case "internal_error":
      return "The sign-in provider did not respond in time. Please try again.";
    case "invalid_token":
      return "Sign-in token could not be verified. Please try signing in again.";
    case "merge_reauth_required":
      return "Please re-authenticate with your existing provider to finish linking accounts.";
    case "pending_link_invalid":
      return "That account link request has expired or was already used.";
    case "provider_not_configured":
      return "This sign-in provider is not configured on this server yet. Please choose another provider.";
    default:
      return "Sign-in failed. Please try signing in again.";
  }
}

function CallbackHandler() {
  const searchParams = useSearchParams();
  const [exchangeError, setExchangeError] = useState<string | null>(null);

  const code = searchParams.get("code");
  const error = searchParams.get("error");
  const staticError = code
    ? null
    : error
      ? getErrorMessage(error)
      : "Invalid login callback. Please try signing in again.";
  const displayError = exchangeError ?? staticError;

  useEffect(() => {
    if (code) {
      let cancelled = false;
      (async () => {
        try {
          await exchangeAuthCode(code);
          if (!cancelled) {
            // Full nav via replace so Safari does not keep the one-time code URL in history
            window.location.replace("/");
          }
        } catch {
          if (!cancelled) {
            setExchangeError("Login exchange failed. Please try signing in again.");
          }
        }
      })();
      return () => {
        cancelled = true;
      };
    }

    // D-04/D-05 + G-07-4: full-nav to /settings on email_conflict so state is fresh
    if (error === "email_conflict") {
      const pendingLinkId = searchParams.get("pending_link_id") ?? "";
      window.location.replace(
        `/settings?error=email_conflict&pending_link_id=${encodeURIComponent(pendingLinkId)}`,
      );
    }
    if (error === "already_linked") {
      window.location.replace("/settings?error=already_linked");
    }
  }, [code, error, searchParams]);

  if (displayError) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center px-4">
        <div className="flex flex-col items-center gap-4 text-center">
          <p className="text-sm text-red-600 dark:text-red-400">{displayError}</p>
          <Link
            href="/"
            className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
          >
            Return home
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-[50vh] items-center justify-center">
      <div className="flex flex-col items-center gap-3">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-blue-600 border-t-transparent" />
        <p className="text-sm text-neutral-500">Completing login…</p>
      </div>
    </div>
  );
}

export default function AuthCallbackPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-[50vh] items-center justify-center">
          <div className="h-8 w-8 animate-spin rounded-full border-2 border-blue-600 border-t-transparent" />
        </div>
      }
    >
      <CallbackHandler />
    </Suspense>
  );
}
