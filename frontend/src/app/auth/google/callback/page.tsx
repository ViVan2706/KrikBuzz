"use client";

import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

function GoogleCallbackHandler() {
  const params = useSearchParams();
  const router = useRouter();
  const { applyAuth } = useAuth();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const code = params.get("code");
    const state = params.get("state");
    if (!code || !state) {
      setError("Missing Google authorization code or state.");
      return;
    }

    let cancelled = false;
    api
      .googleCallback({ code, state })
      .then((auth) => {
        if (cancelled) return;
        applyAuth(auth);
        router.replace("/");
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof ApiError ? err.detail : "Google sign-in failed.");
      });

    return () => {
      cancelled = true;
    };
  }, [params, router, applyAuth]);

  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <div className="w-full max-w-sm rounded-xl border border-slate-800 bg-[#111622] p-6 text-center">
        {error ? (
          <>
            <h1 className="text-base font-semibold text-white">Google Sign-In Error</h1>
            <p className="mt-2 text-sm text-rose-300">{error}</p>
            <Link
              href="/"
              className="mt-4 inline-block rounded-lg bg-slate-100 px-4 py-2 text-xs font-semibold text-slate-950"
            >
              Return to Match Lobby
            </Link>
          </>
        ) : (
          <div className="flex flex-col items-center gap-3">
            <Loader2 className="h-6 w-6 animate-spin text-emerald-400" />
            <p className="text-sm text-slate-300">Completing Google sign-in…</p>
          </div>
        )}
      </div>
    </main>
  );
}

export default function GoogleCallbackPage() {
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center text-sm text-slate-400">
          Loading…
        </main>
      }
    >
      <GoogleCallbackHandler />
    </Suspense>
  );
}
