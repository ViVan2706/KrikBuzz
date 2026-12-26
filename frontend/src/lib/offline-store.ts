import type { Ball, MatchDetailResponse, MatchListItem } from "./types";

const MATCHES_KEY = "kb:matches:v1";
const detailKey = (id: string) => `kb:match:${id}:detail:v1`;
const ballsKey = (id: string) => `kb:match:${id}:balls:v1`;

function safeGet<T>(key: string): T | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function safeSet(key: string, value: unknown): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota errors cleanly
  }
}

export function saveMatchesSnapshot(matches: MatchListItem[]): void {
  safeSet(MATCHES_KEY, { savedAt: Date.now(), matches });
}

export function loadMatchesSnapshot(): { savedAt: number; matches: MatchListItem[] } | null {
  return safeGet(MATCHES_KEY);
}

export function saveMatchSnapshot(matchId: string, detail: MatchDetailResponse): void {
  safeSet(detailKey(matchId), { savedAt: Date.now(), detail });
}

export function loadMatchSnapshot(
  matchId: string
): { savedAt: number; detail: MatchDetailResponse } | null {
  return safeGet(detailKey(matchId));
}

export function saveBallsSnapshot(matchId: string, balls: Ball[]): void {
  // Keep up to 650 balls offline (covers a full 50-over ODI match cleanly)
  const trimmed = balls.slice(-650);
  safeSet(ballsKey(matchId), { savedAt: Date.now(), balls: trimmed });
}

export function loadBallsSnapshot(matchId: string): { savedAt: number; balls: Ball[] } | null {
  return safeGet(ballsKey(matchId));
}
