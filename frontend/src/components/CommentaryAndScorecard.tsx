"use client";

import { Trophy } from "lucide-react";

import type { Ball, InningsScorecard, InningsSummary } from "@/lib/types";
import { badgeStyleForToken, formatBallBadge } from "@/lib/utils";

export function InningsSummaryBanner({ summaries }: { summaries: InningsSummary[] }) {
  if (summaries.length === 0) return null;

  return (
    <div className="space-y-3">
      {summaries.map((summary) => (
        <section
          key={`summary-${summary.innings_number}`}
          aria-label={`Innings ${summary.innings_number} summary`}
          className="rounded-xl border border-emerald-500/25 bg-[#111622] p-4"
        >
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-emerald-400">
            <Trophy className="h-3.5 w-3.5" />
            Innings {summary.innings_number} Summary
          </div>
          <p className="mt-2 text-sm text-slate-200">{summary.summary_text}</p>
          <ul className="mt-2.5 space-y-1 border-t border-slate-800/80 pt-2.5 text-xs text-slate-300">
            {summary.highlights.map((item, idx) => (
              <li key={idx} className="flex items-start gap-2">
                <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

export function CommentaryFeed({ balls }: { balls: Ball[] }) {
  const ordered = [...balls].sort((a, b) => b.seq - a.seq);

  if (ordered.length === 0) {
    return (
      <div className="rounded-xl border border-slate-800 bg-[#111622] p-8 text-center text-sm text-slate-400">
        No deliveries bowled yet. Live commentary will appear here ball by ball.
      </div>
    );
  }

  return (
    <div
      aria-live="polite"
      aria-label="Ball-by-ball commentary"
      className="divide-y divide-slate-800/80 rounded-xl border border-slate-800/90 bg-[#111622]"
    >
      {ordered.map((ball) => {
        const token = formatBallBadge(ball);
        return (
          <article key={`${ball.match_id}-${ball.seq}`} className="flex items-start gap-3 p-3.5">
            <div className="flex w-12 shrink-0 flex-col items-center gap-1 pt-0.5">
              <span className="font-mono text-xs font-medium text-slate-400 tabular-nums">
                {Math.max(0, ball.over_number - 1)}.{ball.ball_in_over}
              </span>
              <span
                className={`inline-flex h-6 min-w-7 items-center justify-center rounded border px-1.5 font-mono text-xs font-bold tabular-nums ${badgeStyleForToken(
                  token
                )}`}
              >
                {token}
              </span>
            </div>

            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                <span className="font-medium text-slate-200">
                  {ball.bowler} to {ball.striker}
                </span>
                <span className="font-mono text-[11px] text-slate-500">
                  Inn {ball.innings_number} • #{ball.seq}
                </span>
              </div>
              <p className="mt-1 text-sm leading-relaxed text-slate-200">
                {ball.commentary ?? (
                  <span className="text-slate-500">Updating ball commentary…</span>
                )}
              </p>
            </div>
          </article>
        );
      })}
    </div>
  );
}

export function ScorecardTables({ innings }: { innings: InningsScorecard[] }) {
  if (innings.length === 0) {
    return (
      <div className="rounded-xl border border-slate-800 bg-[#111622] p-8 text-center text-sm text-slate-400">
        Scorecard will populate once play begins.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {innings.map((inn) => (
        <section
          key={`card-${inn.innings_number}`}
          className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#111622]"
        >
          <div className="flex items-center justify-between border-b border-slate-800 bg-[#141a28] px-4 py-2.5">
            <h3 className="text-sm font-semibold text-white">
              {inn.batting_team} — Innings {inn.innings_number}
            </h3>
            <span className="font-mono text-sm font-bold text-emerald-300 tabular-nums">
              {inn.total_runs}/{inn.wickets} ({inn.overs} ov)
            </span>
          </div>

          {/* Batting table */}
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800/80 text-[11px] uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-2 font-medium">Batter</th>
                  <th className="px-2 py-2 text-right font-medium">R</th>
                  <th className="px-2 py-2 text-right font-medium">B</th>
                  <th className="px-2 py-2 text-right font-medium">4s</th>
                  <th className="px-2 py-2 text-right font-medium">6s</th>
                  <th className="px-4 py-2 text-right font-medium">SR</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {inn.batters.map((bat) => (
                  <tr key={bat.name} className="text-slate-200">
                    <td className="px-4 py-2">
                      <span className="font-medium text-white">{bat.name}</span>
                      <span className="ml-2 text-[11px] text-slate-400">
                        {bat.out ? bat.wicket_kind ?? "out" : "not out"}
                      </span>
                    </td>
                    <td className="px-2 py-2 text-right font-mono font-semibold tabular-nums">
                      {bat.runs}
                    </td>
                    <td className="px-2 py-2 text-right font-mono text-slate-400 tabular-nums">
                      {bat.balls}
                    </td>
                    <td className="px-2 py-2 text-right font-mono text-slate-400 tabular-nums">
                      {bat.fours}
                    </td>
                    <td className="px-2 py-2 text-right font-mono text-slate-400 tabular-nums">
                      {bat.sixes}
                    </td>
                    <td className="px-4 py-2 text-right font-mono text-slate-300 tabular-nums">
                      {bat.strike_rate.toFixed(1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="border-t border-slate-800/80 bg-[#0d121d] px-4 py-2 text-xs text-slate-400">
            Extras: <strong className="text-slate-200">{inn.extras.total}</strong> (wd{" "}
            {inn.extras.wides}, nb {inn.extras.noballs}, b {inn.extras.byes}, lb{" "}
            {inn.extras.legbyes})
          </div>

          {/* Bowling table */}
          <div className="overflow-x-auto border-t border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800/80 text-[11px] uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-2 font-medium">Bowler</th>
                  <th className="px-2 py-2 text-right font-medium">O</th>
                  <th className="px-2 py-2 text-right font-medium">R</th>
                  <th className="px-2 py-2 text-right font-medium">W</th>
                  <th className="px-4 py-2 text-right font-medium">Econ</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {inn.bowlers.map((bw) => (
                  <tr key={bw.name} className="text-slate-200">
                    <td className="px-4 py-2 font-medium text-white">{bw.name}</td>
                    <td className="px-2 py-2 text-right font-mono text-slate-300 tabular-nums">
                      {bw.overs}
                    </td>
                    <td className="px-2 py-2 text-right font-mono text-slate-300 tabular-nums">
                      {bw.runs}
                    </td>
                    <td className="px-2 py-2 text-right font-mono font-semibold text-emerald-300 tabular-nums">
                      {bw.wickets}
                    </td>
                    <td className="px-4 py-2 text-right font-mono text-slate-300 tabular-nums">
                      {bw.economy.toFixed(2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </div>
  );
}
