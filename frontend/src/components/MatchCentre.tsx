"use client";

import * as Tabs from "@radix-ui/react-tabs";
import { RefreshCw, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import {
  loadBallsSnapshot,
  loadMatchSnapshot,
  saveBallsSnapshot,
  saveMatchSnapshot,
} from "@/lib/offline-store";
import {
  disableWicketPush,
  enableWicketPush,
  getExistingPushSubscription,
  isPushSupported,
} from "@/lib/push";
import type {
  Ball,
  ChatMessage,
  InningsSummary,
  LeaderboardRow,
  MatchDetailResponse,
  Prediction,
} from "@/lib/types";
import { buildMatchWsUrl } from "@/lib/ws";
import { AdminControlsBar } from "./AdminControlsBar";
import { AskMatchPanel } from "./AskMatchPanel";
import { AuthDialog } from "./AuthDialog";
import {
  CommentaryFeed,
  InningsSummaryBanner,
  ScorecardTables,
} from "./CommentaryAndScorecard";
import { FanChatPanel } from "./FanChatPanel";
import { PredictionsPanel } from "./PredictionsAndLeaderboard";
import { ScoreboardHeader } from "./ScoreboardHeader";
import { TopBar } from "./TopBar";

export function MatchCentre({ matchId }: { matchId: string }) {
  const { user } = useAuth();
  const [detail, setDetail] = useState<MatchDetailResponse | null>(null);
  const [balls, setBalls] = useState<Ball[]>([]);
  const [chat, setChat] = useState<ChatMessage[]>([]);
  const [leaderboard, setLeaderboard] = useState<LeaderboardRow[]>([]);
  const [myPredictions, setMyPredictions] = useState<Prediction[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [connectionState, setConnectionState] = useState<"live" | "reconnecting" | "offline">(
    "reconnecting"
  );
  const [wicketBanner, setWicketBanner] = useState<{ title: string; body: string } | null>(
    null
  );
  const [authOpen, setAuthOpen] = useState(false);

  const [pushSupported, setPushSupported] = useState(false);
  const [pushEnabled, setPushEnabled] = useState(false);
  const [pushStatusNote, setPushStatusNote] = useState<string | null>(null);

  const lastSeqRef = useRef<number>(0);

  const hydrateAll = useCallback(async () => {
    setError(null);
    try {
      const [detailData, ballsData, lbData, chatData] = await Promise.all([
        api.getMatchDetail(matchId),
        api.getBallsSince(matchId, 0),
        api.getLeaderboard(matchId),
        api.getChat(matchId),
      ]);
      setDetail(detailData);
      setBalls(ballsData.balls);
      setLeaderboard(lbData.entries);
      setChat(chatData);
      lastSeqRef.current =
        ballsData.balls.length > 0 ? ballsData.balls[ballsData.balls.length - 1].seq : 0;

      saveMatchSnapshot(matchId, detailData);
      saveBallsSnapshot(matchId, ballsData.balls);
    } catch {
      const cachedDetail = loadMatchSnapshot(matchId);
      const cachedBalls = loadBallsSnapshot(matchId);
      if (cachedDetail) {
        setDetail(cachedDetail.detail);
        const restoredBalls = cachedBalls?.balls ?? [];
        setBalls(restoredBalls);
        lastSeqRef.current =
          restoredBalls.length > 0 ? restoredBalls[restoredBalls.length - 1].seq : 0;
        setConnectionState("offline");
      } else {
        setError("Failed to load match data. Please retry.");
      }
    } finally {
      setLoading(false);
    }
  }, [matchId]);

  useEffect(() => {
    void hydrateAll();
  }, [hydrateAll]);

  useEffect(() => {
    if (!user) {
      setMyPredictions([]);
      return;
    }
    api
      .getMyPredictions(matchId)
      .then(setMyPredictions)
      .catch(() => undefined);
  }, [matchId, user]);

  useEffect(() => {
    const supported = isPushSupported();
    setPushSupported(supported);
    if (!supported) return;
    getExistingPushSubscription()
      .then((sub) => setPushEnabled(Boolean(sub)))
      .catch(() => undefined);
  }, []);

  // Reconnecting WebSocket with ?since=<lastSeq> replay
  useEffect(() => {
    let closed = false;
    let socket: WebSocket | null = null;
    let retryTimer: number | null = null;
    let attempt = 0;

    function connect() {
      if (closed) return;
      if (typeof navigator !== "undefined" && !navigator.onLine) {
        setConnectionState("offline");
        return;
      }

      setConnectionState("reconnecting");
      const url = buildMatchWsUrl(matchId, lastSeqRef.current);
      socket = new WebSocket(url);

      socket.onopen = () => {
        attempt = 0;
        setConnectionState("live");
      };

      socket.onmessage = (event) => {
        try {
          const frame = JSON.parse(event.data);
          if (frame.type === "snapshot" && frame.detail) {
            setDetail(frame.detail);
            saveMatchSnapshot(matchId, frame.detail);
            return;
          }

          if (frame.type === "ball" && frame.ball) {
            const incoming = frame.ball as Ball;
            setBalls((prev) => {
              if (prev.some((b) => b.seq === incoming.seq)) return prev;
              const next = [...prev, incoming].sort((a, b) => a.seq - b.seq);
              saveBallsSnapshot(matchId, next);
              return next;
            });
            if (incoming.seq > lastSeqRef.current) {
              lastSeqRef.current = incoming.seq;
            }
            // Refresh computed detail snapshot quietly on live ball
            if (!frame.replayed) {
              api
                .getMatchDetail(matchId)
                .then((fresh) => {
                  setDetail(fresh);
                  saveMatchSnapshot(matchId, fresh);
                })
                .catch(() => undefined);
            }
            return;
          }

          if (frame.type === "commentary" && frame.ball_id) {
            setBalls((prev) => {
              const next = prev.map((b) =>
                b.id === frame.ball_id || b.seq === frame.seq
                  ? { ...b, commentary: frame.commentary }
                  : b
              );
              saveBallsSnapshot(matchId, next);
              return next;
            });
            return;
          }

          if (frame.type === "chat" && frame.message) {
            const msg = frame.message as ChatMessage;
            setChat((prev) => (prev.some((m) => m.id === msg.id) ? prev : [...prev, msg]));
            return;
          }

          if (frame.type === "leaderboard" && Array.isArray(frame.entries)) {
            setLeaderboard(frame.entries as LeaderboardRow[]);
            if (user) {
              api
                .getMyPredictions(matchId)
                .then(setMyPredictions)
                .catch(() => undefined);
            }
            return;
          }

          if (frame.type === "wicket_alert") {
            setWicketBanner({
              title: frame.title ?? "WICKET!",
              body: frame.body ?? "",
            });
            return;
          }

          if (frame.type === "innings_summary") {
            const sum: InningsSummary = {
              innings_number: frame.innings_number,
              summary_text: frame.summary_text,
              highlights: frame.highlights ?? [],
              model_name: frame.model_name ?? null,
              created_at: new Date().toISOString(),
            };
            setDetail((prev) => {
              if (!prev) return prev;
              const exists = prev.summaries.some(
                (s) => s.innings_number === sum.innings_number
              );
              if (exists) return prev;
              return { ...prev, summaries: [...prev.summaries, sum] };
            });
            return;
          }

          if (frame.type === "match_reset") {
            lastSeqRef.current = 0;
            setBalls([]);
            setLeaderboard([]);
            setMyPredictions([]);
            void hydrateAll();
          }
        } catch {
          // Ignore malformed WS frame
        }
      };

      socket.onclose = () => {
        if (closed) return;
        setConnectionState(navigator.onLine ? "reconnecting" : "offline");
        const delayMs = Math.min(10000, 1000 * 2 ** Math.min(attempt, 3));
        attempt += 1;
        retryTimer = window.setTimeout(connect, delayMs);
      };

      socket.onerror = () => {
        socket?.close();
      };
    }

    connect();

    const onOnline = () => {
      if (retryTimer) window.clearTimeout(retryTimer);
      connect();
    };
    const onOffline = () => setConnectionState("offline");

    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);

    return () => {
      closed = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      socket?.close();
    };
  }, [matchId, hydrateAll, user]);

  async function handleTogglePush() {
    setPushStatusNote(null);
    if (pushEnabled) {
      await disableWicketPush();
      setPushEnabled(false);
      setPushStatusNote("Wicket push notifications disabled.");
      return;
    }

    const res = await enableWicketPush(matchId);
    setPushEnabled(res.enabled);
    setPushStatusNote(
      res.enabled
        ? "Subscribed! You will receive wicket alerts even in background tabs."
        : res.reason ?? "Could not enable wicket notifications."
    );
  }

  if (loading && !detail) {
    return (
      <div className="min-h-screen bg-[#090d16]">
        <TopBar connectionState={connectionState} />
        <main id="main-content" className="mx-auto max-w-6xl space-y-4 p-4">
          <div className="h-28 animate-pulse rounded-xl border border-slate-800 bg-[#111622]" />
          <div className="h-72 animate-pulse rounded-xl border border-slate-800 bg-[#111622]" />
        </main>
      </div>
    );
  }

  if (error && !detail) {
    return (
      <div className="min-h-screen bg-[#090d16]">
        <TopBar connectionState="offline" />
        <main id="main-content" className="mx-auto max-w-md p-6">
          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-6 text-center">
            <p className="text-sm text-rose-200">{error}</p>
            <button
              type="button"
              onClick={() => {
                setLoading(true);
                void hydrateAll();
              }}
              className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-4 py-2 text-xs font-semibold text-slate-950"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Retry
            </button>
          </div>
        </main>
      </div>
    );
  }

  if (!detail) return null;

  const activeInnings =
    detail.innings.find((i) => i.innings_number === detail.match.current_innings) ??
    detail.innings[detail.innings.length - 1] ??
    null;

  return (
    <div className="min-h-screen bg-[#090d16]">
      <TopBar connectionState={connectionState} />
      <ScoreboardHeader
        match={detail.match}
        activeInnings={activeInnings}
        connectionState={connectionState}
        pushEnabled={pushEnabled}
        pushSupported={pushSupported}
        pushStatusNote={pushStatusNote}
        onTogglePush={() => void handleTogglePush()}
      />

      <main id="main-content" className="mx-auto max-w-6xl space-y-4 px-4 py-5">
        {wicketBanner && (
          <div
            role="alert"
            aria-live="assertive"
            className="flex items-start justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-500/15 px-4 py-3"
          >
            <div>
              <p className="text-xs font-bold uppercase tracking-wider text-rose-300">
                {wicketBanner.title}
              </p>
              <p className="mt-0.5 text-xs text-rose-100">{wicketBanner.body}</p>
            </div>
            <button
              type="button"
              onClick={() => setWicketBanner(null)}
              aria-label="Dismiss wicket alert"
              className="rounded p-1 text-rose-300 hover:bg-rose-500/20"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {user?.role === "admin" && (
          <AdminControlsBar
            matchId={detail.match.id}
            isDemo={detail.match.is_demo}
            paused={detail.simulator_paused}
            onSimulated={() => void hydrateAll()}
          />
        )}

        <InningsSummaryBanner summaries={detail.summaries} />

        {/* Mobile tabbed layout (< lg) */}
        <div className="lg:hidden">
          <Tabs.Root defaultValue="commentary" className="space-y-4">
            <Tabs.List
              aria-label="Match sections"
              className="grid grid-cols-5 gap-1 rounded-xl border border-slate-800 bg-[#111622] p-1"
            >
              {[
                { id: "commentary", label: "Feed" },
                { id: "scorecard", label: "Score" },
                { id: "predict", label: "Predict" },
                { id: "chat", label: "Chat" },
                { id: "ask", label: "Q&A" },
              ].map((t) => (
                <Tabs.Trigger
                  key={t.id}
                  value={t.id}
                  className="rounded-lg py-2 text-xs font-medium text-slate-400 transition data-[state=active]:bg-slate-800 data-[state=active]:text-white focus-visible:outline-2 focus-visible:outline-emerald-400"
                >
                  {t.label}
                </Tabs.Trigger>
              ))}
            </Tabs.List>

            <Tabs.Content value="commentary" className="focus:outline-none">
              <CommentaryFeed balls={balls} />
            </Tabs.Content>
            <Tabs.Content value="scorecard" className="focus:outline-none">
              <ScorecardTables innings={detail.innings} />
            </Tabs.Content>
            <Tabs.Content value="predict" className="focus:outline-none">
              <PredictionsPanel
                matchId={detail.match.id}
                currentInnings={detail.match.current_innings}
                nextPredictableOver={detail.next_predictable_over}
                matchStatus={detail.match.status}
                myPredictions={myPredictions}
                leaderboard={leaderboard}
                onPredicted={(pred) => setMyPredictions((prev) => [...prev, pred])}
                onRequireAuth={() => setAuthOpen(true)}
              />
            </Tabs.Content>
            <Tabs.Content value="chat" className="focus:outline-none">
              <FanChatPanel
                matchId={detail.match.id}
                messages={chat}
                onSent={(msg) =>
                  setChat((prev) => (prev.some((m) => m.id === msg.id) ? prev : [...prev, msg]))
                }
                onRequireAuth={() => setAuthOpen(true)}
              />
            </Tabs.Content>
            <Tabs.Content value="ask" className="focus:outline-none">
              <AskMatchPanel matchId={detail.match.id} />
            </Tabs.Content>
          </Tabs.Root>
        </div>

        {/* Desktop 2-column layout (>= lg) */}
        <div className="hidden gap-5 lg:grid lg:grid-cols-12">
          <div className="space-y-4 lg:col-span-7">
            <Tabs.Root defaultValue="commentary" className="space-y-3">
              <Tabs.List
                aria-label="Match feed and scorecard"
                className="inline-flex gap-1 rounded-lg border border-slate-800 bg-[#111622] p-1"
              >
                <Tabs.Trigger
                  value="commentary"
                  className="rounded-md px-3.5 py-1.5 text-xs font-medium text-slate-400 transition data-[state=active]:bg-slate-800 data-[state=active]:text-white"
                >
                  Ball-by-Ball
                </Tabs.Trigger>
                <Tabs.Trigger
                  value="scorecard"
                  className="rounded-md px-3.5 py-1.5 text-xs font-medium text-slate-400 transition data-[state=active]:bg-slate-800 data-[state=active]:text-white"
                >
                  Scorecard
                </Tabs.Trigger>
              </Tabs.List>

              <Tabs.Content value="commentary" className="focus:outline-none">
                <CommentaryFeed balls={balls} />
              </Tabs.Content>
              <Tabs.Content value="scorecard" className="focus:outline-none">
                <ScorecardTables innings={detail.innings} />
              </Tabs.Content>
            </Tabs.Root>
          </div>

          <div className="space-y-4 lg:col-span-5">
            <Tabs.Root defaultValue="predict" className="space-y-3">
              <Tabs.List
                aria-label="Predictions, chat, and Q&A"
                className="grid grid-cols-3 gap-1 rounded-lg border border-slate-800 bg-[#111622] p-1"
              >
                <Tabs.Trigger
                  value="predict"
                  className="rounded-md py-1.5 text-xs font-medium text-slate-400 transition data-[state=active]:bg-slate-800 data-[state=active]:text-white"
                >
                  Predictions
                </Tabs.Trigger>
                <Tabs.Trigger
                  value="chat"
                  className="rounded-md py-1.5 text-xs font-medium text-slate-400 transition data-[state=active]:bg-slate-800 data-[state=active]:text-white"
                >
                  Fan Chat
                </Tabs.Trigger>
                <Tabs.Trigger
                  value="ask"
                  className="rounded-md py-1.5 text-xs font-medium text-slate-400 transition data-[state=active]:bg-slate-800 data-[state=active]:text-white"
                >
                  Ask Match
                </Tabs.Trigger>
              </Tabs.List>

              <Tabs.Content value="predict" className="focus:outline-none">
                <PredictionsPanel
                  matchId={detail.match.id}
                  currentInnings={detail.match.current_innings}
                  nextPredictableOver={detail.next_predictable_over}
                  matchStatus={detail.match.status}
                  myPredictions={myPredictions}
                  leaderboard={leaderboard}
                  onPredicted={(pred) => setMyPredictions((prev) => [...prev, pred])}
                  onRequireAuth={() => setAuthOpen(true)}
                />
              </Tabs.Content>
              <Tabs.Content value="chat" className="focus:outline-none">
                <FanChatPanel
                  matchId={detail.match.id}
                  messages={chat}
                  onSent={(msg) =>
                    setChat((prev) => (prev.some((m) => m.id === msg.id) ? prev : [...prev, msg]))
                  }
                  onRequireAuth={() => setAuthOpen(true)}
                />
              </Tabs.Content>
              <Tabs.Content value="ask" className="focus:outline-none">
                <AskMatchPanel matchId={detail.match.id} />
              </Tabs.Content>
            </Tabs.Root>
          </div>
        </div>
      </main>

      <AuthDialog open={authOpen} onOpenChange={setAuthOpen} />
    </div>
  );
}
