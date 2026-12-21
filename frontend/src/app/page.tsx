"use client";

import { useEffect, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export default function HomePage() {
  const [health, setHealth] = useState<"checking" | "ok" | "offline">("checking");

  useEffect(() => {
    let active = true;
    fetch(`${API_BASE}/api/health`)
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error("unhealthy"))))
      .then((data) => {
        if (active) setHealth(data?.status === "ok" ? "ok" : "offline");
      })
      .catch(() => {
        if (active) setHealth("offline");
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-between p-5">
      <header className="flex items-center justify-between border-b border-slate-800 pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-emerald-400">Krikbuzz Live</h1>
          <p className="text-xs text-slate-400">Real-Time AI Cricket Match Centre</p>
        </div>
        <span
          className={`rounded-full px-3 py-1 text-xs font-medium ${
            health === "ok"
              ? "bg-emerald-500/15 text-emerald-300"
              : health === "checking"
                ? "bg-amber-500/15 text-amber-300"
                : "bg-rose-500/15 text-rose-300"
          }`}
        >
          API: {health}
        </span>
      </header>

      <section className="my-8 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-base font-semibold text-white">Foundation Ready</h2>
        <p className="mt-2 text-sm text-slate-300">
          Infrastructure, PostgreSQL schema, seed data, dual authentication, RBAC, and Redis rate
          limiting are initialized. Live match engine, WebSockets, and interactive UI come next.
        </p>
      </section>

      <footer className="text-center text-xs text-slate-500">
        Krikbuzz Live • Mobile-First PWA Scaffold
      </footer>
    </main>
  );
}
