"use client";

import * as Tabs from "@radix-ui/react-tabs";
import { RefreshCw, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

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
import { deriveLiveDetail } from "@/lib/scorecard-client";
import type {
  Ball,
  ChatMessage,
  InningsSummary,
  LeaderboardRow,
  MatchDetailResponse,
  Prediction,
} from "@/lib/types";
import { useNetworkOnline } from "@/lib/use-network-online";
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

  const networkOnline = useNetworkOnline();
  const [wsConnected, setWsConnected] = useState(false);
  const [feedOnline, setFeedOnline] = useState(true);

  const [wicketBanner, setWicketBanner] = useState<{ title: string; body: string } | null>(
    null
  );
  const [authOpen, setAuthOpen] = useState(false);

  const [pushSupported, setPushSupported] = useState(false);
  const [pushEnabled, setPushEnabled] = useState(false);
  const [pushStatusNote, setPushStatusNote] = useState<string | null>(null);

  const lastSeqRef = useRef<number>(0);
  const gapAttemptRef = useRef<string | null>(null);
  const userRef = useRef(user);
  userRef.current = user;

  const connectionState: "live" | "reconnecting" | "offline" =
    !networkOnline || !feedOnline ? "offline" : wsConnected ? "live" : "reconnecting";

  const liveDetail = useMemo(
    () => (detail ? deriveLiveDetail(detail, balls) : null),
    [detail, balls]
  );

  useEffect(() => {
    if (liveDetail) {
      saveMatchSnapshot(matchId, liveDetail);
    }
  }, [matchId, liveDetail]);

  const hydrateAll = useCallback(async () => {
    setError(null);
    if (!networkOnline) {
      const cachedDetail = loadMatchSnapshot(matchId);
      const cachedBalls = loadBallsSnapshot(matchId);
      if (cachedDetail) {
        setDetail((prev) => prev ?? cachedDetail.detail);
        const restoredBalls = cachedBalls?.balls ?? [];
        setBalls((prev) => (prev.length > 0 ? prev : restoredBalls));
      }
      setLoading(false);
      return;
    }

    try {
      const [detailData, ballsData, lbData, chatData] = await Promise.all([
        api.getMatchDetail(matchId),
        api.getBallsSince(matchId, 0),
        api.getLeaderboard(matchId),
        api.getChat(matchId),
      ]);
      setDetail(detailData);
      setFeedOnline(detailData.match.feed_online ?? true);
      setBalls((prev) => {
        const bySeq = new Map<number, Ball>();
        // Keep existing balls only if same match cycle (max seq <= incoming max or incoming empty)
        const maxIncoming =
          ballsData.balls.length > 0 ? ballsData.balls[ballsData.balls.length - 1].seq : 0;
        const maxPrev = prev.length > 0 ? prev[prev.length - 1].seq : 0;
        if (maxIncoming >= maxPrev) {
          for (const b of prev) bySeq.set(b.seq, b);
        }
        for (const b of ballsData.balls) bySeq.set(b.seq, b);
        const merged = Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
        saveBallsSnapshot(matchId, merged);
        return merged;
      });
      setLeaderboard(lbData.entries);
      setChat(chatData);

      saveMatchSnapshot(matchId, detailData);
    } catch {
      const cachedDetail = loadMatchSnapshot(matchId);
      const cachedBalls = loadBallsSnapshot(matchId);
      if (cachedDetail) {
        setDetail(cachedDetail.detail);
        const restoredBalls = cachedBalls?.balls ?? [];
        setBalls(restoredBalls);
        lastSeqRef.current =
          restoredBalls.length > 0 ? restoredBalls[restoredBalls.length - 1].seq : 0;
      } else {
        setError("Failed to load match data. Please retry.");
      }
    } finally {
      setLoading(false);
    }
  }, [matchId, networkOnline]);

  useEffect(() => {
    void hydrateAll();
  }, [hydrateAll]);

  // Self-healing contiguity guard: keep lastSeqRef at highest contiguous seq and
  // immediately backfill any missing seq gap if one ever appears.
  useEffect(() => {
    if (balls.length === 0) {
      lastSeqRef.current = 0;
      gapAttemptRef.current = null;
      return;
    }
    let contiguous = 0;
    for (const b of balls) {
      if (b.seq === contiguous + 1) {
        contiguous = b.seq;
      } else if (b.seq > contiguous + 1) {
        break;
      }
    }
    lastSeqRef.current = contiguous;

    const maxSeq = balls[balls.length - 1].seq;
    if (contiguous < maxSeq && networkOnline) {
      const gapKey = `${contiguous}:${maxSeq}`;
      if (gapAttemptRef.current === gapKey) return;
      gapAttemptRef.current = gapKey;

      api
        .getBallsSince(matchId, contiguous)
        .then((res) => {
          if (res.balls.length === 0) return;
          setBalls((prev) => {
            const bySeq = new Map<number, Ball>();
            for (const b of prev) bySeq.set(b.seq, b);
            for (const b of res.balls) bySeq.set(b.seq, b);
            const merged = Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
            saveBallsSnapshot(matchId, merged);
            return merged;
          });
        })
        .catch(() => {
          gapAttemptRef.current = null;
        });
    } else if (contiguous === maxSeq) {
      gapAttemptRef.current = null;
    }
  }, [balls, matchId, networkOnline]);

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

  // Reconnecting WebSocket with ?since=<lastSeq> replay + 4s heartbeat
  useEffect(() => {
    let closed = false;
    let socket: WebSocket | null = null;
    let retryTimer: number | null = null;
    let heartbeatTimer: number | null = null;
    let attempt = 0;
    let lastActivityAt = Date.now();

    function stopHeartbeat() {
      if (heartbeatTimer !== null) {
        window.clearInterval(heartbeatTimer);
        heartbeatTimer = null;
      }
    }

    function connect() {
      if (closed) return;
      if (!networkOnline) {
        setWsConnected(false);
        return;
      }

      setWsConnected(false);
      const url = buildMatchWsUrl(matchId, lastSeqRef.current);
      socket = new WebSocket(url);

      socket.onopen = () => {
        attempt = 0;
        lastActivityAt = Date.now();
        setWsConnected(true);

        stopHeartbeat();
        heartbeatTimer = window.setInterval(() => {
          if (!socket || socket.readyState !== WebSocket.OPEN) return;
          if (!networkOnline) {
            setWsConnected(false);
            socket.close();
            return;
          }
          if (Date.now() - lastActivityAt > 7500) {
            setWsConnected(false);
            socket.close();
            return;
          }
          try {
            socket.send("ping");
          } catch {
            setWsConnected(false);
            socket.close();
          }
        }, 3500);
      };

      socket.onmessage = (event) => {
        lastActivityAt = Date.now();
        try {
          const frame = JSON.parse(event.data);
          if (frame.type === "pong") {
            setWsConnected(true);
            return;
          }

          if (frame.type === "feed_status") {
            const online = Boolean(frame.online);
            setFeedOnline(online);
            if (online) {
              void hydrateAll();
            }
            return;
          }

          if (frame.type === "snapshot" && frame.detail) {
            const snap = frame.detail as MatchDetailResponse;
            setDetail(snap);
            setFeedOnline(snap.match.feed_online ?? true);
            saveMatchSnapshot(matchId, snap);
            return;
          }

          if (frame.type === "ball" && frame.ball) {
            const incoming = frame.ball as Ball;
            setFeedOnline(true);
            setBalls((prev) => {
              if (prev.some((b) => b.seq === incoming.seq)) return prev;
              const next = [...prev, incoming].sort((a, b) => a.seq - b.seq);
              saveBallsSnapshot(matchId, next);
              return next;
            });
            return;
          }

          if (frame.type === "replay_complete") {
            void Promise.all([
              api.getMatchDetail(matchId).then((fresh) => {
                setDetail(fresh);
                setFeedOnline(fresh.match.feed_online ?? true);
              }),
              api.getLeaderboard(matchId).then((lb) => setLeaderboard(lb.entries)),
              api.getChat(matchId).then(setChat),
            ]).catch(() => undefined);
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
            if (userRef.current) {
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
            gapAttemptRef.current = null;
            setBalls([]);
            setLeaderboard([]);
            setMyPredictions([]);
            setDetail((prev) =>
              prev
                ? {
                    ...prev,
                    summaries: [],
                    innings: [],
                    match: { ...prev.match, status: "live", current_innings: 1 },
                  }
                : prev
            );
            void hydrateAll();
          }
        } catch {
          // Ignore malformed WS frame
        }
      };

      socket.onclose = () => {
        stopHeartbeat();
        setWsConnected(false);
        if (closed || !networkOnline) return;
        const delayMs = Math.min(8000, 1000 * 2 ** Math.min(attempt, 3));
        attempt += 1;
        retryTimer = window.setTimeout(connect, delayMs);
      };

      socket.onerror = () => {
        setWsConnected(false);
        socket?.close();
      };
    }

    if (networkOnline) {
      connect();
    } else {
      setWsConnected(false);
    }

    return () => {
      closed = true;
      stopHeartbeat();
      if (retryTimer) window.clearTimeout(retryTimer);
      socket?.close();
    };
  }, [matchId, hydrateAll, networkOnline]);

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

  if (loading && !liveDetail) {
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

  if (error && !liveDetail) {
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

  if (!liveDetail) return null;

  const activeInnings =
    liveDetail.innings.find((i) => i.innings_number === liveDetail.match.current_innings) ??
    liveDetail.innings[liveDetail.innings.length - 1] ??
    null;

  return (
    <div className="min-h-screen bg-[#090d16]">
      <TopBar connectionState={connectionState} />
      <ScoreboardHeader
        match={liveDetail.match}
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
            matchId={liveDetail.match.id}
            isDemo={liveDetail.match.is_demo}
            paused={liveDetail.simulator_paused}
            onSimulated={() => void hydrateAll()}
          />
        )}

        <InningsSummaryBanner summaries={liveDetail.summaries} />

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
              <ScorecardTables innings={liveDetail.innings} />
            </Tabs.Content>
            <Tabs.Content value="predict" className="focus:outline-none">
              <PredictionsPanel
                matchId={liveDetail.match.id}
                currentInnings={liveDetail.match.current_innings}
                nextPredictableOver={liveDetail.next_predictable_over}
                matchStatus={liveDetail.match.status}
                myPredictions={myPredictions}
                leaderboard={leaderboard}
                onPredicted={(pred) => setMyPredictions((prev) => [...prev, pred])}
                onRequireAuth={() => setAuthOpen(true)}
              />
            </Tabs.Content>
            <Tabs.Content value="chat" className="focus:outline-none">
              <FanChatPanel
                matchId={liveDetail.match.id}
                messages={chat}
                onSent={(msg) =>
                  setChat((prev) => (prev.some((m) => m.id === msg.id) ? prev : [...prev, msg]))
                }
                onRequireAuth={() => setAuthOpen(true)}
              />
            </Tabs.Content>
            <Tabs.Content value="ask" className="focus:outline-none">
              <AskMatchPanel matchId={liveDetail.match.id} />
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
                <ScorecardTables innings={liveDetail.innings} />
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
                  matchId={liveDetail.match.id}
                  currentInnings={liveDetail.match.current_innings}
                  nextPredictableOver={liveDetail.next_predictable_over}
                  matchStatus={liveDetail.match.status}
                  myPredictions={myPredictions}
                  leaderboard={leaderboard}
                  onPredicted={(pred) => setMyPredictions((prev) => [...prev, pred])}
                  onRequireAuth={() => setAuthOpen(true)}
                />
              </Tabs.Content>
              <Tabs.Content value="chat" className="focus:outline-none">
                <FanChatPanel
                  matchId={liveDetail.match.id}
                  messages={chat}
                  onSent={(msg) =>
                    setChat((prev) => (prev.some((m) => m.id === msg.id) ? prev : [...prev, msg]))
                  }
                  onRequireAuth={() => setAuthOpen(true)}
                />
              </Tabs.Content>
              <Tabs.Content value="ask" className="focus:outline-none">
                <AskMatchPanel matchId={liveDetail.match.id} />
              </Tabs.Content>
            </Tabs.Root>
          </div>
        </div>
      </main>

      <AuthDialog open={authOpen} onOpenChange={setAuthOpen} />
    </div>
  );
}
