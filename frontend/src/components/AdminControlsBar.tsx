"use client";

import { FastForward, Flag, Pause, Play, RotateCcw, Shield } from "lucide-react";
import { useState } from "react";

import { ApiError, api } from "@/lib/api";

interface AdminControlsBarProps {
  matchId: string;
  isDemo: boolean;
  paused: boolean;
  onSimulated: () => void;
}

export function AdminControlsBar({
  matchId,
  isDemo,
  paused,
  onSimulated,
}: AdminControlsBarProps) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  async function runAction(
    payload: Parameters<typeof api.simulate>[1]
  ) {
    setBusy(true);
    setNote(null);
    try {
      const res = await api.simulate(matchId, payload);
      setNote(res.message);
      onSimulated();
    } catch (err) {
      setNote(err instanceof ApiError ? err.detail : "Simulation request failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-label="Admin simulation controls"
      className="rounded-xl border border-amber-500/30 bg-[#121621] p-3.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs font-semibold text-amber-300">
          <Shield className="h-3.5 w-3.5" />
          Admin Match Controls
        </div>
        {note && <span className="text-[11px] text-slate-400">{note}</span>}
      </div>

      <div className="mt-2.5 flex flex-wrap gap-1.5">
        <button
          type="button"
          disabled={busy}
          onClick={() => void runAction({ action: "ball" })}
          className="rounded-md bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-white transition hover:bg-slate-700 disabled:opacity-50"
        >
          Step +1 Ball
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void runAction({ action: "next_over" })}
          className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
        >
          <FastForward className="h-3 w-3" />
          Step +6 Balls
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void runAction({ action: "ball", runs_batter: 4 })}
          className="rounded-md border border-sky-500/30 bg-sky-500/10 px-2.5 py-1.5 font-mono text-xs font-semibold text-sky-300 hover:bg-sky-500/20 disabled:opacity-50"
        >
          4
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void runAction({ action: "ball", runs_batter: 6 })}
          className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 font-mono text-xs font-semibold text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-50"
        >
          6
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void runAction({ action: "ball", runs_batter: 0, is_wicket: true, wicket_kind: "bowled" })
          }
          className="rounded-md border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 font-mono text-xs font-semibold text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
        >
          Wicket
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void runAction({ action: "ball", extras_type: "wide", extras_runs: 1 })}
          className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
        >
          Wide
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void runAction({ action: "end_innings" })}
          className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
        >
          <Flag className="h-3 w-3" />
          AUS Chase (#307)
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void runAction({ action: paused ? "resume" : "pause" })}
          className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
        >
          {paused ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
          {paused ? "Resume" : "Pause"}
        </button>
        {isDemo && (
          <button
            type="button"
            disabled={busy}
            onClick={() => void runAction({ action: "reset_demo", seq: 0 })}
            className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            <RotateCcw className="h-3 w-3" />
            Reset (#0)
          </button>
        )}
      </div>
    </section>
  );
}
