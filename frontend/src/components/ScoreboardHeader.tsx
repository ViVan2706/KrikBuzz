"use client";

import { ArrowLeft, Bell, BellOff, Radio, WifiOff } from "lucide-react";
import Link from "next/link";

import type { InningsScorecard, MatchListItem } from "@/lib/types";
import { badgeStyleForToken } from "@/lib/utils";

interface ScoreboardHeaderProps {
  match: MatchListItem;
  activeInnings: InningsScorecard | null;
  connectionState: "live" | "reconnecting" | "offline";
  pushEnabled: boolean;
  pushSupported: boolean;
  pushStatusNote: string | null;
  onTogglePush: () => void;
}

export function ScoreboardHeader({
  match,
  activeInnings,
  connectionState,
  pushEnabled,
  pushSupported,
  pushStatusNote,
  onTogglePush,
}: ScoreboardHeaderProps) {
  const score = activeInnings;

  return (
    <section
      aria-label="Live scoreboard"
      className="sticky top-0 z-30 border-b border-slate-800/90 bg-[#0b101b]/95 backdrop-blur-md"
    >
      <div className="mx-auto max-w-6xl px-4 py-3">
        {/* Top row: back link, match label, connection + push button */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <Link
              href="/"
              aria-label="Back to match lobby"
              className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-slate-800 bg-[#111622] text-slate-300 transition hover:border-slate-700 hover:text-white"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
            </Link>
            <h1 className="truncate text-sm font-semibold text-slate-100 sm:text-base">
              {match.title}
            </h1>
          </div>

          <div className="flex items-center gap-2">
            <span
              aria-live="polite"
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                connectionState === "live"
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : connectionState === "reconnecting"
                    ? "border-amber-500/30 bg-amber-500/10 text-amber-300"
                    : "border-slate-700 bg-slate-800 text-slate-300"
              }`}
            >
              {connectionState === "offline" ? (
                <WifiOff className="h-3 w-3" />
              ) : (
                <Radio
                  className={`h-3 w-3 ${connectionState === "live" ? "animate-pulse" : ""}`}
                />
              )}
              {connectionState === "live"
                ? "Live"
                : connectionState === "reconnecting"
                  ? "Reconnecting…"
                  : "Offline Snapshot"}
            </span>

            {pushSupported && (
              <button
                type="button"
                onClick={onTogglePush}
                aria-pressed={pushEnabled}
                title={pushStatusNote ?? "Toggle wicket push alerts"}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition ${
                  pushEnabled
                    ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                    : "border-slate-700 bg-[#111622] text-slate-300 hover:border-slate-600 hover:text-white"
                }`}
              >
                {pushEnabled ? <Bell className="h-3 w-3" /> : <BellOff className="h-3 w-3" />}
                <span>{pushEnabled ? "Wicket alerts on" : "Wicket alerts"}</span>
              </button>
            )}
          </div>
        </div>

        {/* Main score row */}
        {score ? (
          <div className="mt-2.5 flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <div className="flex flex-wrap items-baseline gap-2.5">
                <span className="text-xs font-semibold uppercase tracking-wider text-emerald-400">
                  {score.batting_team}
                </span>
                <span className="font-mono text-2xl font-bold tracking-tight text-white tabular-nums sm:text-3xl">
                  {score.total_runs}/{score.wickets}
                </span>
                <span className="font-mono text-sm text-slate-300 tabular-nums">
                  ({score.overs} / {match.overs_limit} ov)
                </span>
                <span className="rounded bg-slate-800/90 px-2 py-0.5 font-mono text-xs text-slate-300 tabular-nums">
                  CRR {score.run_rate.toFixed(2)}
                </span>
                {score.target_runs !== null && (
                  <span className="rounded bg-amber-500/15 px-2 py-0.5 font-mono text-xs text-amber-300 tabular-nums">
                    Target {score.target_runs}
                    {score.required_run_rate !== null
                      ? ` • RRR ${score.required_run_rate.toFixed(2)}`
                      : ""}
                  </span>
                )}
              </div>

              {(score.striker || score.bowler) && (
                <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400">
                  {score.striker && (
                    <span>
                      Bat:{" "}
                      <strong className="font-medium text-slate-200">{score.striker}*</strong>
                      {score.non_striker ? `, ${score.non_striker}` : ""}
                    </span>
                  )}
                  {score.bowler && (
                    <span>
                      Bowl: <strong className="font-medium text-slate-200">{score.bowler}</strong>
                    </span>
                  )}
                </div>
              )}
            </div>

            {/* Recent over strip */}
            {score.recent_strip.length > 0 && (
              <div className="flex items-center gap-1.5" aria-label="Current over balls">
                <span className="mr-1 text-[11px] font-medium uppercase tracking-wider text-slate-500">
                  Over
                </span>
                {score.recent_strip.map((token, idx) => (
                  <span
                    key={`hdr-ball-${idx}`}
                    className={`inline-flex h-6 min-w-6 items-center justify-center rounded border px-1.5 font-mono text-xs font-semibold tabular-nums ${badgeStyleForToken(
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
          <p className="mt-2 text-xs text-slate-400">Waiting for first delivery…</p>
        )}

        {pushStatusNote && (
          <p className="mt-1.5 text-[11px] text-slate-400" role="status">
            {pushStatusNote}
          </p>
        )}
      </div>
    </section>
  );
}
