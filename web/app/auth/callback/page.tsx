"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { exchangeAuthCode } from "@/lib/api";

function CallbackHandler() {
  const searchParams = useSearchParams();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const code = searchParams.get("code");
    if (code) {
      let cancelled = false;
      (async () => {
        try {
          await exchangeAuthCode(code);
          if (!cancelled) {
            // Full nav so useAuth remounts with the new HttpOnly session cookie
            window.location.assign("/");
          }
        } catch {
          if (!cancelled) {
            setErrorMsg("Login exchange failed. Please try signing in again.");
          }
        }
      })();
      return () => {
        cancelled = true;
      };
    }

    // D-04/D-05 + G-07-4: full-nav to /settings on email_conflict so state is fresh
    const error = searchParams.get("error");
    if (error === "email_conflict") {
      const pendingLinkId = searchParams.get("pending_link_id") ?? "";
      window.location.assign(
        `/settings?error=email_conflict&pending_link_id=${encodeURIComponent(pendingLinkId)}`,
      );
    }
    if (error === "already_linked") {
      window.location.assign("/settings?error=already_linked");
    }
  }, [searchParams]);

  if (errorMsg) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center">
        <p className="text-sm text-red-600 dark:text-red-400">{errorMsg}</p>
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
