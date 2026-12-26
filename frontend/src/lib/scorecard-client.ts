import type {
  Ball,
  BatterStats,
  BowlerStats,
  InningsScorecard,
  MatchDetailResponse,
} from "./types";
import { formatBallBadge } from "./utils";

function formatOvers(legalBalls: number): string {
  return `${Math.floor(legalBalls / 6)}.${legalBalls % 6}`;
}

export function computeInningsScorecardFromBalls(
  inningsNumber: number,
  battingTeam: string,
  bowlingTeam: string,
  oversLimit: number,
  targetRuns: number | null,
  baseStatus: string,
  balls: Ball[]
): InningsScorecard {
  let totalRuns = 0;
  let wickets = 0;
  let legalBalls = 0;
  const extras = { wides: 0, noballs: 0, byes: 0, legbyes: 0 };

  const battersMap = new Map<string, BatterStats>();
  const bowlersMap = new Map<
    string,
    {
      name: string;
      legal_balls: number;
      runs: number;
      wickets: number;
      wides: number;
      noballs: number;
    }
  >();

  const ensureBatter = (name: string): BatterStats => {
    let entry = battersMap.get(name);
    if (!entry) {
      entry = {
        name,
        runs: 0,
        balls: 0,
        fours: 0,
        sixes: 0,
        strike_rate: 0,
        out: false,
        wicket_kind: null,
      };
      battersMap.set(name, entry);
    }
    return entry;
  };

  const ensureBowler = (name: string) => {
    let entry = bowlersMap.get(name);
    if (!entry) {
      entry = {
        name,
        legal_balls: 0,
        runs: 0,
        wickets: 0,
        wides: 0,
        noballs: 0,
      };
      bowlersMap.set(name, entry);
    }
    return entry;
  };

  let lastBall: Ball | null = null;
  for (const b of balls) {
    lastBall = b;
    totalRuns += b.runs_batter + b.extras_runs;
    if (b.legal_ball) legalBalls += 1;
    if (b.is_wicket) wickets += 1;

    if (b.extras_type === "wide") extras.wides += b.extras_runs;
    else if (b.extras_type === "noball") extras.noballs += b.extras_runs;
    else if (b.extras_type === "bye") extras.byes += b.extras_runs;
    else if (b.extras_type === "legbye") extras.legbyes += b.extras_runs;

    const striker = ensureBatter(b.striker);
    ensureBatter(b.non_striker);
    if (b.extras_type !== "wide") striker.balls += 1;
    striker.runs += b.runs_batter;
    if (b.runs_batter === 4) striker.fours += 1;
    else if (b.runs_batter === 6) striker.sixes += 1;

    if (b.is_wicket) {
      const dismissed = ensureBatter(b.dismissed_player || b.striker);
      dismissed.out = true;
      dismissed.wicket_kind = b.wicket_kind || "out";
    }

    const bowler = ensureBowler(b.bowler);
    if (b.legal_ball) bowler.legal_balls += 1;
    bowler.runs += b.runs_batter;
    if (b.extras_type === "wide") {
      bowler.runs += b.extras_runs;
      bowler.wides += 1;
    } else if (b.extras_type === "noball") {
      bowler.runs += b.extras_runs;
      bowler.noballs += 1;
    }
    if (b.is_wicket && (b.wicket_kind || "").toLowerCase() !== "run out") {
      bowler.wickets += 1;
    }
  }

  const batters: BatterStats[] = Array.from(battersMap.values()).map((st) => ({
    ...st,
    strike_rate: st.balls > 0 ? Math.round(((st.runs * 100) / st.balls) * 100) / 100 : 0,
  }));

  const bowlers: BowlerStats[] = Array.from(bowlersMap.values()).map((bw) => ({
    name: bw.name,
    legal_balls: bw.legal_balls,
    overs: formatOvers(bw.legal_balls),
    runs: bw.runs,
    wickets: bw.wickets,
    economy:
      bw.legal_balls > 0 ? Math.round(((bw.runs * 6) / bw.legal_balls) * 100) / 100 : 0,
    wides: bw.wides,
    noballs: bw.noballs,
  }));

  const runRate = legalBalls > 0 ? Math.round(((totalRuns * 6) / legalBalls) * 100) / 100 : 0;
  const ended =
    baseStatus === "completed" ||
    wickets >= 10 ||
    legalBalls >= oversLimit * 6 ||
    (targetRuns !== null && totalRuns >= targetRuns);

  let requiredRunRate: number | null = null;
  if (targetRuns !== null && !ended) {
    const remainingBalls = Math.max(0, oversLimit * 6 - legalBalls);
    const remainingRuns = Math.max(0, targetRuns - totalRuns);
    requiredRunRate =
      remainingBalls > 0 ? Math.round(((remainingRuns * 6) / remainingBalls) * 100) / 100 : null;
  }

  let recentStrip: string[] = [];
  if (lastBall) {
    recentStrip = balls
      .filter((b) => b.over_number === lastBall.over_number)
      .slice(-8)
      .map(formatBallBadge);
  }

  return {
    innings_number: inningsNumber,
    batting_team: battingTeam,
    bowling_team: bowlingTeam,
    total_runs: totalRuns,
    wickets,
    legal_balls: legalBalls,
    overs: formatOvers(legalBalls),
    run_rate: runRate,
    target_runs: targetRuns,
    required_run_rate: requiredRunRate,
    status: ended ? "completed" : "in_progress",
    extras: {
      ...extras,
      total: extras.wides + extras.noballs + extras.byes + extras.legbyes,
    },
    striker: lastBall?.striker ?? null,
    non_striker: lastBall?.non_striker ?? null,
    bowler: lastBall?.bowler ?? null,
    recent_strip: recentStrip,
    batters,
    bowlers,
  };
}

/**
 * Derive up-to-the-ball scorecards synchronously from the client ball feed
 * so headers and batting/bowling tables never lag behind replayed deliveries.
 */
export function deriveLiveDetail(
  base: MatchDetailResponse,
  balls: Ball[]
): MatchDetailResponse {
  if (balls.length === 0) return base;

  const ballsByInnings = new Map<number, Ball[]>();
  for (const b of balls) {
    const list = ballsByInnings.get(b.innings_number);
    if (list) list.push(b);
    else ballsByInnings.set(b.innings_number, [b]);
  }

  const inningsNumbers = new Set<number>();
  for (const inn of base.innings) inningsNumbers.add(inn.innings_number);
  for (const num of ballsByInnings.keys()) inningsNumbers.add(num);

  const sortedNums = Array.from(inningsNumbers).sort((a, b) => a - b);
  const derivedInnings: InningsScorecard[] = [];
  let inn1Runs: number | null = null;

  for (const num of sortedNums) {
    const baseInn = base.innings.find((i) => i.innings_number === num);
    const innBalls = ballsByInnings.get(num) ?? [];
    const battingTeam =
      baseInn?.batting_team ?? (num === 1 ? base.match.team_a : base.match.team_b);
    const bowlingTeam =
      baseInn?.bowling_team ?? (num === 1 ? base.match.team_b : base.match.team_a);
    const targetRuns =
      baseInn?.target_runs ?? (num === 2 && inn1Runs !== null ? inn1Runs + 1 : null);

    const card = computeInningsScorecardFromBalls(
      num,
      battingTeam,
      bowlingTeam,
      base.match.overs_limit,
      targetRuns,
      baseInn?.status ?? "in_progress",
      innBalls
    );
    if (num === 1) inn1Runs = card.total_runs;
    derivedInnings.push(card);
  }

  const latestBall = balls[balls.length - 1];
  const currentInnings = latestBall ? latestBall.innings_number : base.match.current_innings;
  const currentCard = derivedInnings.find((i) => i.innings_number === currentInnings);
  const matchCompleted =
    base.match.status === "completed" ||
    (currentInnings === 2 && currentCard?.status === "completed");

  let nextPredictableOver = base.next_predictable_over;
  if (!matchCompleted && currentCard) {
    const startedOvers = new Set(
      (ballsByInnings.get(currentInnings) ?? []).map((b) => b.over_number)
    );
    let candidate = Math.floor(currentCard.legal_balls / 6) + 1;
    while (startedOvers.has(candidate) && candidate <= base.match.overs_limit) {
      candidate += 1;
    }
    nextPredictableOver = candidate <= base.match.overs_limit ? candidate : null;
  } else if (matchCompleted) {
    nextPredictableOver = null;
  }

  return {
    ...base,
    match: {
      ...base.match,
      current_innings: currentInnings,
      status: matchCompleted ? "completed" : base.match.status,
    },
    innings: derivedInnings,
    next_predictable_over: nextPredictableOver,
  };
}
