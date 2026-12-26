"use client";

import { ChevronRight, Radio, RefreshCw, WifiOff } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { TopBar } from "@/components/TopBar";
import { api } from "@/lib/api";
import { loadMatchesSnapshot, saveMatchesSnapshot } from "@/lib/offline-store";
import type { MatchListItem } from "@/lib/types";
import { useNetworkOnline } from "@/lib/use-network-online";
import { badgeStyleForToken } from "@/lib/utils";

export default function MatchLobbyPage() {
  const networkOnline = useNetworkOnline();
  const [matches, setMatches] = useState<MatchListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [fetchOffline, setFetchOffline] = useState(false);
  const [cachedAt, setCachedAt] = useState<number | null>(null);
  const isOffline = !networkOnline || fetchOffline;

  const loadMatches = useCallback(async () => {
    setError(null);
    if (!networkOnline) {
      setFetchOffline(true);
      const cached = loadMatchesSnapshot();
      if (cached && cached.matches.length > 0) {
        setMatches(cached.matches);
        setCachedAt(cached.savedAt);
      }
      setLoading(false);
      return;
    }

    try {
      const data = await api.listMatches();
      setMatches(data);
      const anyFeedDown = data.some((m) => m.is_demo && m.feed_online === false);
      setFetchOffline(anyFeedDown);
      setCachedAt(null);
      saveMatchesSnapshot(data);
    } catch {
      const cached = loadMatchesSnapshot();
      if (cached && cached.matches.length > 0) {
        setMatches(cached.matches);
        setCachedAt(cached.savedAt);
        setFetchOffline(true);
      } else {
        setError("Could not load matches. Check your backend connection and retry.");
      }
    } finally {
      setLoading(false);
    }
  }, [networkOnline]);

  useEffect(() => {
    void loadMatches();
    const timer = window.setInterval(() => {
      if (networkOnline) {
        void loadMatches();
      }
    }, 5000);
    return () => {
      window.clearInterval(timer);
    };
  }, [loadMatches, networkOnline]);

  return (
    <div className="min-h-screen bg-[#090d16]">
      <TopBar connectionState={isOffline ? "offline" : "live"} />

      <main id="main-content" className="mx-auto max-w-4xl px-4 py-6 sm:py-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-white sm:text-2xl">
              Match Centre
            </h1>
            <p className="mt-1 text-sm text-slate-400">
              Live scores, ball-by-ball commentary, over predictions, and fan chat.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setLoading(true);
              void loadMatches();
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-[#111622] px-3 py-1.5 text-xs font-medium text-slate-300 transition hover:border-slate-700 hover:text-white"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>

        {isOffline && (
          <div
            role="status"
            className="mt-4 flex items-center gap-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200"
          >
            <WifiOff className="h-4 w-4 shrink-0" />
            <span>
              You are viewing a cached offline snapshot
              {cachedAt ? ` from ${new Date(cachedAt).toLocaleTimeString()}` : ""}. Scores will
              sync automatically once reconnected.
            </span>
          </div>
        )}

        <section aria-label="Available matches" className="mt-6 space-y-3">
          {loading && matches.length === 0 ? (
            <div className="space-y-3" aria-busy="true" aria-label="Loading matches">
              {[1, 2].map((item) => (
                <div
                  key={item}
                  className="h-36 animate-pulse rounded-xl border border-slate-800/80 bg-[#111622]"
                />
              ))}
            </div>
          ) : error && matches.length === 0 ? (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-6 text-center">
              <p className="text-sm text-rose-200">{error}</p>
              <button
                type="button"
                onClick={() => {
                  setLoading(true);
                  void loadMatches();
                }}
                className="mt-4 rounded-lg bg-slate-100 px-4 py-2 text-xs font-semibold text-slate-950"
              >
                Try again
              </button>
            </div>
          ) : matches.length === 0 ? (
            <div className="rounded-xl border border-slate-800 bg-[#111622] p-8 text-center">
              <p className="text-sm font-medium text-slate-200">No matches available right now.</p>
              <p className="mt-1 text-xs text-slate-400">
                Start the backend seed script or check back shortly.
              </p>
            </div>
          ) : (
            matches.map((match) => {
              const score = match.score;
              return (
                <Link
                  key={match.id}
                  href={`/matches/${match.id}`}
                  className="group block rounded-xl border border-slate-800/90 bg-[#111622] p-4 transition hover:border-slate-700 hover:bg-[#141b29] focus-visible:outline-2 focus-visible:outline-emerald-400 sm:p-5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${
                          match.status === "live"
                            ? "bg-rose-500/15 text-rose-300"
                            : match.status === "completed"
                              ? "bg-slate-800 text-slate-300"
                              : "bg-sky-500/15 text-sky-300"
                        }`}
                      >
                        {match.status === "live" && (
                          <Radio className="h-3 w-3 animate-pulse text-rose-400" />
                        )}
                        {match.status}
                      </span>
                      <span className="rounded bg-slate-800/90 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                        {match.format}
                      </span>
                      {match.is_demo && (
                        <span className="rounded border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                          {match.slug === "cwc-2023-final" ? "2023 Final Feed" : "Live Feed"}
                        </span>
                      )}
                    </div>

                    <span className="inline-flex items-center gap-1 text-xs font-medium text-slate-400 transition group-hover:text-emerald-300">
                      Open
                      <ChevronRight className="h-4 w-4" />
                    </span>
                  </div>

                  <h2 className="mt-3 text-base font-semibold text-white sm:text-lg">
                    {match.title}
                  </h2>

                  {score ? (
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-4 border-t border-slate-800/80 pt-3">
                      <div className="flex items-baseline gap-3">
                        <span className="text-sm font-medium text-slate-300">
                          {score.batting_team}
                        </span>
                        <span className="font-mono text-2xl font-bold tracking-tight text-white tabular-nums">
                          {score.runs}/{score.wickets}
                        </span>
                        <span className="font-mono text-xs text-slate-400 tabular-nums">
                          ({score.overs} ov)
                        </span>
                        <span className="rounded bg-slate-800/80 px-2 py-0.5 font-mono text-xs text-slate-300 tabular-nums">
                          CRR {score.run_rate.toFixed(2)}
                        </span>
                      </div>

                      {score.recent_strip.length > 0 && (
                        <div className="flex items-center gap-1.5" aria-label="Recent deliveries">
                          {score.recent_strip.slice(-6).map((token, idx) => (
                            <span
                              key={`${match.id}-strip-${idx}`}
                              className={`inline-flex h-6 min-w-6 items-center justify-center rounded border px-1.5 font-mono text-[11px] font-semibold tabular-nums ${badgeStyleForToken(
                                token
                              )}`}
                            >
                              {token}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ) : (
                    <p className="mt-3 text-xs text-slate-400">
                      {match.team_a} vs {match.team_b} • Match not started yet
                    </p>
                  )}
                </Link>
              );
            })
          )}
        </section>
      </main>
    </div>
  );
}
