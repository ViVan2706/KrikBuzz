"use client";

import { Check, Lock, Trophy } from "lucide-react";
import { useState } from "react";

import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { LeaderboardRow, Prediction, PredictionBucket } from "@/lib/types";

interface PredictionsPanelProps {
  matchId: string;
  currentInnings: number;
  nextPredictableOver: number | null;
  matchStatus: string;
  myPredictions: Prediction[];
  leaderboard: LeaderboardRow[];
  onPredicted: (pred: Prediction) => void;
  onRequireAuth: () => void;
}

const BUCKETS: { value: PredictionBucket; label: string; hint: string }[] = [
  { value: "0-5", label: "0–5", hint: "Tight over" },
  { value: "6-10", label: "6–10", hint: "Steady scoring" },
  { value: "11+", label: "11+", hint: "Big over" },
];

export function PredictionsPanel({
  matchId,
  currentInnings,
  nextPredictableOver,
  matchStatus,
  myPredictions,
  leaderboard,
  onPredicted,
  onRequireAuth,
}: PredictionsPanelProps) {
  const { user } = useAuth();
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const existingForNext =
    nextPredictableOver !== null
      ? myPredictions.find(
          (p) =>
            p.innings_number === currentInnings && p.over_number === nextPredictableOver
        )
      : undefined;

  async function submitBucket(bucket: PredictionBucket) {
    if (!user) {
      onRequireAuth();
      return;
    }
    if (nextPredictableOver === null) return;

    setError(null);
    setSubmitting(true);
    try {
      const created = await api.placePrediction(matchId, {
        innings: currentInnings,
        over: nextPredictableOver,
        bucket,
      });
      onPredicted(created);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not submit prediction.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-4">
      {/* Prediction picker */}
      <section className="rounded-xl border border-slate-800/90 bg-[#111622] p-4">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-white">Next Over Prediction</h3>
            <p className="mt-0.5 text-xs text-slate-400">
              +10 pts exact bucket • +3 pts adjacent • locks on first ball
            </p>
          </div>
          {nextPredictableOver !== null && matchStatus === "live" ? (
            <span className="rounded-md bg-emerald-500/15 px-2 py-1 font-mono text-xs font-semibold text-emerald-300">
              Inn {currentInnings} • Over {nextPredictableOver}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-md bg-slate-800 px-2 py-1 text-xs text-slate-400">
              <Lock className="h-3 w-3" />
              Closed
            </span>
          )}
        </div>

        {matchStatus !== "live" || nextPredictableOver === null ? (
          <p className="mt-3 text-xs text-slate-400">
            No upcoming over is open for predictions right now.
          </p>
        ) : existingForNext ? (
          <div className="mt-3 flex items-center justify-between rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2.5 text-xs text-emerald-200">
            <span className="inline-flex items-center gap-1.5 font-medium">
              <Check className="h-3.5 w-3.5" />
              Locked in for Over {existingForNext.over_number}:{" "}
              <strong className="font-mono">{existingForNext.bucket} runs</strong>
            </span>
            <span className="text-[11px] uppercase tracking-wide text-emerald-300/80">
              {existingForNext.status}
            </span>
          </div>
        ) : (
          <div className="mt-3 grid grid-cols-3 gap-2">
            {BUCKETS.map((b) => (
              <button
                key={b.value}
                type="button"
                disabled={submitting}
                onClick={() => void submitBucket(b.value)}
                className="flex flex-col items-center rounded-lg border border-slate-700/80 bg-[#090d16] px-2 py-2.5 text-center transition hover:border-emerald-500/60 hover:bg-slate-900 disabled:opacity-50"
              >
                <span className="font-mono text-sm font-bold text-white">{b.label}</span>
                <span className="mt-0.5 text-[11px] text-slate-400">{b.hint}</span>
              </button>
            ))}
          </div>
        )}

        {!user && matchStatus === "live" && nextPredictableOver !== null && (
          <p className="mt-2.5 text-[11px] text-slate-400">
            <button
              type="button"
              onClick={onRequireAuth}
              className="font-medium text-emerald-400 underline underline-offset-2 hover:text-emerald-300"
            >
              Sign in
            </button>{" "}
            to lock your prediction for Over {nextPredictableOver}.
          </p>
        )}

        {error && (
          <p
            role="alert"
            className="mt-2.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300"
          >
            {error}
          </p>
        )}

        {myPredictions.length > 0 && (
          <div className="mt-4 border-t border-slate-800/80 pt-3">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
              Your entries
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {myPredictions.slice(-6).map((p) => (
                <span
                  key={p.id}
                  className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 font-mono text-[11px] ${
                    p.status === "scored"
                      ? (p.points_awarded ?? 0) > 0
                        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                        : "border-slate-800 bg-slate-900 text-slate-400"
                      : "border-slate-700 bg-[#090d16] text-slate-200"
                  }`}
                >
                  <span>
                    I{p.innings_number}·O{p.over_number}: {p.bucket}
                  </span>
                  {p.status === "scored" && (
                    <span className="font-bold">+{p.points_awarded ?? 0}</span>
                  )}
                </span>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Leaderboard */}
      <section className="rounded-xl border border-slate-800/90 bg-[#111622] p-4">
        <div className="flex items-center gap-2">
          <Trophy className="h-4 w-4 text-amber-400" />
          <h3 className="text-sm font-semibold text-white">Live Leaderboard</h3>
        </div>

        {leaderboard.length === 0 ? (
          <p className="mt-3 text-xs text-slate-400">
            No scored predictions yet. Points appear as soon as an over finishes.
          </p>
        ) : (
          <ol className="mt-3 divide-y divide-slate-800/70">
            {leaderboard.map((row) => (
              <li
                key={row.user_id}
                className="flex items-center justify-between py-2 text-xs"
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <span
                    className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded font-mono text-[11px] font-bold ${
                      row.rank === 1
                        ? "bg-amber-500/20 text-amber-300"
                        : "bg-slate-800 text-slate-400"
                    }`}
                  >
                    {row.rank}
                  </span>
                  <span className="truncate font-medium text-slate-200">{row.name}</span>
                </div>
                <div className="flex items-center gap-3 font-mono tabular-nums">
                  <span className="text-[11px] text-slate-500">
                    {row.exact_hits}E / {row.adjacent_hits}A
                  </span>
                  <span className="font-bold text-emerald-300">{row.total_points} pts</span>
                </div>
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
