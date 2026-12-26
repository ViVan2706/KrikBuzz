export type UserRole = "fan" | "admin";

export interface User {
  id: string;
  email: string;
  name: string;
  role: UserRole;
  email_verified: boolean;
  created_at: string;
}

export interface AuthResponse {
  token: string;
  user: User;
}

export interface Ball {
  id: string;
  match_id: string;
  innings_number: number;
  seq: number;
  over_number: number;
  ball_in_over: number;
  legal_ball: boolean;
  striker: string;
  non_striker: string;
  bowler: string;
  runs_batter: number;
  extras_type: string | null;
  extras_runs: number;
  is_wicket: boolean;
  wicket_kind: string | null;
  dismissed_player: string | null;
  commentary: string | null;
  created_at: string;
}

export interface BatterStats {
  name: string;
  runs: number;
  balls: number;
  fours: number;
  sixes: number;
  strike_rate: number;
  out: boolean;
  wicket_kind: string | null;
}

export interface BowlerStats {
  name: string;
  legal_balls: number;
  overs: string;
  runs: number;
  wickets: number;
  economy: number;
  wides: number;
  noballs: number;
}

export interface InningsScorecard {
  innings_number: number;
  batting_team: string;
  bowling_team: string;
  total_runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
  run_rate: number;
  target_runs: number | null;
  required_run_rate: number | null;
  status: string;
  extras: {
    wides: number;
    noballs: number;
    byes: number;
    legbyes: number;
    total: number;
  };
  striker: string | null;
  non_striker: string | null;
  bowler: string | null;
  recent_strip: string[];
  batters: BatterStats[];
  bowlers: BowlerStats[];
}

export interface InningsSummary {
  innings_number: number;
  summary_text: string;
  highlights: string[];
  model_name: string | null;
  created_at: string;
}

export interface MatchSummaryScore {
  innings_number: number;
  batting_team: string;
  bowling_team: string;
  runs: number;
  wickets: number;
  overs: string;
  run_rate: number;
  target_runs: number | null;
  striker: string | null;
  non_striker: string | null;
  bowler: string | null;
  recent_strip: string[];
  latest_seq: number;
}

export interface MatchListItem {
  id: string;
  slug: string;
  title: string;
  format: string;
  team_a: string;
  team_b: string;
  status: string;
  is_demo: boolean;
  overs_limit: number;
  current_innings: number;
  started_at: string | null;
  feed_online?: boolean;
  score: MatchSummaryScore | null;
}

export interface MatchDetailResponse {
  match: MatchListItem;
  innings: InningsScorecard[];
  summaries: InningsSummary[];
  next_predictable_over: number | null;
  simulator_paused: boolean;
}

export type PredictionBucket = "0-5" | "6-10" | "11+";

export interface Prediction {
  id: string;
  match_id: string;
  user_id: string;
  innings_number: number;
  over_number: number;
  bucket: PredictionBucket;
  actual_runs: number | null;
  points_awarded: number | null;
  status: string;
  created_at: string;
}

export interface LeaderboardRow {
  rank: number;
  user_id: string;
  name: string;
  total_points: number;
  exact_hits: number;
  adjacent_hits: number;
}

export interface ChatMessage {
  id: string;
  match_id: string;
  user_id: string;
  user_name: string;
  text: string;
  created_at: string;
}

export interface AskMatchResponse {
  answer: string;
  grounded: boolean;
  model: string;
}
