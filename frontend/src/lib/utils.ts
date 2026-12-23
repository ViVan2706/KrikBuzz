import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

import type { Ball } from "./types";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatBallBadge(ball: Pick<Ball, "is_wicket" | "extras_type" | "extras_runs" | "runs_batter">): string {
  if (ball.is_wicket) return "W";
  if (ball.extras_type === "wide") return ball.extras_runs > 1 ? `${ball.extras_runs}wd` : "wd";
  if (ball.extras_type === "noball") return `${ball.runs_batter + ball.extras_runs}nb`;
  if (ball.extras_type === "bye") return `${ball.extras_runs}b`;
  if (ball.extras_type === "legbye") return `${ball.extras_runs}lb`;
  return String(ball.runs_batter);
}

export function badgeStyleForToken(token: string): string {
  if (token === "W") {
    return "bg-rose-500/20 text-rose-300 border-rose-500/40";
  }
  if (token === "6") {
    return "bg-emerald-500/20 text-emerald-300 border-emerald-500/40";
  }
  if (token === "4") {
    return "bg-sky-500/20 text-sky-300 border-sky-500/40";
  }
  if (token.includes("wd") || token.includes("nb") || token.includes("b")) {
    return "bg-amber-500/15 text-amber-300 border-amber-500/35";
  }
  if (token === "0") {
    return "bg-slate-800/80 text-slate-400 border-slate-700/70";
  }
  return "bg-slate-800 text-slate-100 border-slate-700";
}
