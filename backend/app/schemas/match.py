import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    match_id: uuid.UUID
    innings_number: int
    seq: int
    over_number: int
    ball_in_over: int
    legal_ball: bool
    striker: str
    non_striker: str
    bowler: str
    runs_batter: int
    extras_type: str | None
    extras_runs: int
    is_wicket: bool
    wicket_kind: str | None
    dismissed_player: str | None
    commentary: str | None
    created_at: datetime


class BallsResponse(BaseModel):
    balls: list[BallOut]


class BatterStats(BaseModel):
    name: str
    runs: int
    balls: int
    fours: int
    sixes: int
    strike_rate: float
    out: bool
    wicket_kind: str | None = None


class BowlerStats(BaseModel):
    name: str
    legal_balls: int
    overs: str
    runs: int
    wickets: int
    economy: float
    wides: int
    noballs: int


class ExtrasBreakdown(BaseModel):
    wides: int = 0
    noballs: int = 0
    byes: int = 0
    legbyes: int = 0
    total: int = 0


class InningsScorecard(BaseModel):
    innings_number: int
    batting_team: str
    bowling_team: str
    total_runs: int
    wickets: int
    legal_balls: int
    overs: str
    run_rate: float
    target_runs: int | None = None
    required_run_rate: float | None = None
    status: str
    extras: ExtrasBreakdown
    striker: str | None = None
    non_striker: str | None = None
    bowler: str | None = None
    recent_strip: list[str]
    batters: list[BatterStats]
    bowlers: list[BowlerStats]


class InningsSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    innings_number: int
    summary_text: str
    highlights: list[str]
    model_name: str | None
    created_at: datetime


class MatchSummaryScore(BaseModel):
    innings_number: int
    batting_team: str
    bowling_team: str
    runs: int
    wickets: int
    overs: str
    run_rate: float
    target_runs: int | None = None
    striker: str | None = None
    non_striker: str | None = None
    bowler: str | None = None
    recent_strip: list[str]
    latest_seq: int


class MatchListItem(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    format: str
    team_a: str
    team_b: str
    status: str
    is_demo: bool
    overs_limit: int
    current_innings: int
    started_at: datetime | None
    feed_online: bool = True
    score: MatchSummaryScore | None = None


class MatchDetailResponse(BaseModel):
    match: MatchListItem
    innings: list[InningsScorecard]
    summaries: list[InningsSummaryOut]
    next_predictable_over: int | None = None
    simulator_paused: bool = False


class SimulateRequest(BaseModel):
    action: Literal["ball", "next_over", "end_innings", "reset_demo", "pause", "resume"] = "ball"
    seq: int | None = Field(default=None, ge=0, le=1000)
    runs_batter: int | None = Field(default=None, ge=0, le=6)
    extras_type: Literal["wide", "noball", "bye", "legbye"] | None = None
    extras_runs: int = Field(default=0, ge=0, le=6)
    is_wicket: bool = False
    wicket_kind: str | None = Field(default=None, max_length=32)


class SimulateResponse(BaseModel):
    action: str
    match_id: uuid.UUID
    emitted_balls: list[BallOut] = Field(default_factory=list)
    message: str


class PredictionRequest(BaseModel):
    innings: int = Field(ge=1, le=2)
    over: int = Field(ge=1, le=50)
    bucket: Literal["0-5", "6-10", "11+"]


class PredictionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    match_id: uuid.UUID
    user_id: uuid.UUID
    innings_number: int
    over_number: int
    bucket: str
    actual_runs: int | None
    points_awarded: int | None
    status: str
    created_at: datetime


class LeaderboardRow(BaseModel):
    rank: int
    user_id: uuid.UUID
    name: str
    total_points: int
    exact_hits: int
    adjacent_hits: int


class LeaderboardResponse(BaseModel):
    match_id: uuid.UUID
    entries: list[LeaderboardRow]


class ChatCreateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)

    @field_validator("text")
    @classmethod
    def clean_text(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty")
        return cleaned


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    match_id: uuid.UUID
    user_id: uuid.UUID
    user_name: str
    text: str
    created_at: datetime


class AskMatchRequest(BaseModel):
    question: str = Field(min_length=2, max_length=400)

    @field_validator("question")
    @classmethod
    def clean_question(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Question is too short")
        return cleaned


class AskMatchResponse(BaseModel):
    answer: str
    grounded: bool = True
    model: str
