import asyncio
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from redis.asyncio import Redis
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redis import distributed_lock
from app.models import (
    Ball,
    Innings,
    InningsSummary,
    LeaderboardEntry,
    Match,
    Prediction,
)
from app.schemas.match import (
    BallOut,
    BatterStats,
    BowlerStats,
    ExtrasBreakdown,
    InningsScorecard,
    InningsSummaryOut,
    MatchDetailResponse,
    MatchListItem,
    MatchSummaryScore,
)
from app.services import groq_ai
from app.services.predictions import score_over_predictions
from app.services.push import send_wicket_push_notifications
from app.services.ws_hub import CommentaryWorker, publish_match_event

TEAM_SQUADS: dict[str, dict[str, list[str]]] = {
    "India": {
        "batters": [
            "R. Sharma",
            "V. Kohli",
            "S. Yadav",
            "R. Pant",
            "H. Pandya",
            "R. Jadeja",
            "A. Patel",
            "K. Yadav",
            "J. Bumrah",
            "A. Singh",
            "M. Siraj",
        ],
        "bowlers": ["J. Bumrah", "A. Singh", "M. Siraj", "H. Pandya", "K. Yadav"],
    },
    "Australia": {
        "batters": [
            "T. Head",
            "M. Marsh",
            "S. Smith",
            "G. Maxwell",
            "M. Stoinis",
            "T. David",
            "M. Wade",
            "P. Cummins",
            "M. Starc",
            "A. Zampa",
            "J. Hazlewood",
        ],
        "bowlers": ["M. Starc", "J. Hazlewood", "P. Cummins", "A. Zampa", "G. Maxwell"],
    },
}


def format_overs(legal_balls: int) -> str:
    return f"{legal_balls // 6}.{legal_balls % 6}"


def format_ball_badge(ball: Ball) -> str:
    if ball.is_wicket:
        return "W"
    if ball.extras_type == "wide":
        return f"{ball.extras_runs}wd" if ball.extras_runs > 1 else "wd"
    if ball.extras_type == "noball":
        total = ball.runs_batter + ball.extras_runs
        return f"{total}nb"
    if ball.extras_type == "bye":
        return f"{ball.extras_runs}b"
    if ball.extras_type == "legbye":
        return f"{ball.extras_runs}lb"
    return str(ball.runs_batter)


async def resolve_match(db: AsyncSession, match_id_or_slug: str) -> Match:
    """Resolve a match by UUID, slug, or 'demo' alias, raising 404 if missing."""
    match: Match | None = None
    try:
        parsed_id = uuid.UUID(str(match_id_or_slug))
        match = await db.get(Match, parsed_id)
    except ValueError:
        match = await db.scalar(select(Match).where(Match.slug == match_id_or_slug))
        if match is None and match_id_or_slug in ("demo", "cwc-2023-final"):
            match = await db.scalar(select(Match).where(Match.is_demo.is_(True)))

    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Match not found",
        )
    return match


def compute_innings_scorecard(innings_row: Innings, balls: list[Ball]) -> InningsScorecard:
    """Deterministically compute full innings scorecard from sequenced balls."""
    total_runs = 0
    wickets = 0
    legal_balls = 0
    extras = {"wides": 0, "noballs": 0, "byes": 0, "legbyes": 0}

    batters_map: dict[str, dict[str, Any]] = {}
    bowlers_map: dict[str, dict[str, Any]] = {}

    def _ensure_batter(name: str) -> dict[str, Any]:
        if name not in batters_map:
            batters_map[name] = {
                "name": name,
                "runs": 0,
                "balls": 0,
                "fours": 0,
                "sixes": 0,
                "out": False,
                "wicket_kind": None,
            }
        return batters_map[name]

    def _ensure_bowler(name: str) -> dict[str, Any]:
        if name not in bowlers_map:
            bowlers_map[name] = {
                "name": name,
                "legal_balls": 0,
                "runs": 0,
                "wickets": 0,
                "wides": 0,
                "noballs": 0,
            }
        return bowlers_map[name]

    last_ball: Ball | None = None
    for b in balls:
        last_ball = b
        total_runs += b.runs_batter + b.extras_runs
        if b.legal_ball:
            legal_balls += 1
        if b.is_wicket:
            wickets += 1

        if b.extras_type == "wide":
            extras["wides"] += b.extras_runs
        elif b.extras_type == "noball":
            extras["noballs"] += b.extras_runs
        elif b.extras_type == "bye":
            extras["byes"] += b.extras_runs
        elif b.extras_type == "legbye":
            extras["legbyes"] += b.extras_runs

        striker_stat = _ensure_batter(b.striker)
        _ensure_batter(b.non_striker)
        if b.extras_type != "wide":
            striker_stat["balls"] += 1
        striker_stat["runs"] += b.runs_batter
        if b.runs_batter == 4:
            striker_stat["fours"] += 1
        elif b.runs_batter == 6:
            striker_stat["sixes"] += 1

        if b.is_wicket:
            dismissed_name = b.dismissed_player or b.striker
            d_stat = _ensure_batter(dismissed_name)
            d_stat["out"] = True
            d_stat["wicket_kind"] = b.wicket_kind or "out"

        bowler_stat = _ensure_bowler(b.bowler)
        if b.legal_ball:
            bowler_stat["legal_balls"] += 1
        bowler_stat["runs"] += b.runs_batter
        if b.extras_type == "wide":
            bowler_stat["runs"] += b.extras_runs
            bowler_stat["wides"] += 1
        elif b.extras_type == "noball":
            bowler_stat["runs"] += b.extras_runs
            bowler_stat["noballs"] += 1
        if b.is_wicket and (b.wicket_kind or "").lower() != "run out":
            bowler_stat["wickets"] += 1

    run_rate = round((total_runs * 6) / legal_balls, 2) if legal_balls > 0 else 0.0
    required_rr: float | None = None
    if innings_row.target_runs is not None and innings_row.status == "in_progress":
        remaining_runs = max(0, innings_row.target_runs - total_runs)
        # Note: overs_limit applied if known externally; caller can enrich if needed
        required_rr = float(remaining_runs)

    # Recent over strip: balls from current (or last) over, fallback to last 6
    if balls:
        current_over = balls[-1].over_number
        recent_balls = [b for b in balls if b.over_number == current_over]
        if len(recent_balls) > 8:
            recent_balls = recent_balls[-8:]
        recent_strip = [format_ball_badge(b) for b in recent_balls]
    else:
        recent_strip = []

    batters = [
        BatterStats(
            name=st["name"],
            runs=st["runs"],
            balls=st["balls"],
            fours=st["fours"],
            sixes=st["sixes"],
            strike_rate=round((st["runs"] * 100) / st["balls"], 2) if st["balls"] > 0 else 0.0,
            out=st["out"],
            wicket_kind=st["wicket_kind"],
        )
        for st in batters_map.values()
    ]
    bowlers = [
        BowlerStats(
            name=st["name"],
            legal_balls=st["legal_balls"],
            overs=format_overs(st["legal_balls"]),
            runs=st["runs"],
            wickets=st["wickets"],
            economy=(
                round((st["runs"] * 6) / st["legal_balls"], 2)
                if st["legal_balls"] > 0
                else 0.0
            ),
            wides=st["wides"],
            noballs=st["noballs"],
        )
        for st in bowlers_map.values()
    ]

    extras_total = sum(extras.values())
    return InningsScorecard(
        innings_number=innings_row.innings_number,
        batting_team=innings_row.batting_team,
        bowling_team=innings_row.bowling_team,
        total_runs=total_runs,
        wickets=wickets,
        legal_balls=legal_balls,
        overs=format_overs(legal_balls),
        run_rate=run_rate,
        target_runs=innings_row.target_runs,
        required_run_rate=required_rr,
        status=innings_row.status,
        extras=ExtrasBreakdown(
            wides=extras["wides"],
            noballs=extras["noballs"],
            byes=extras["byes"],
            legbyes=extras["legbyes"],
            total=extras_total,
        ),
        striker=last_ball.striker if last_ball else None,
        non_striker=last_ball.non_striker if last_ball else None,
        bowler=last_ball.bowler if last_ball else None,
        recent_strip=recent_strip,
        batters=batters,
        bowlers=bowlers,
    )


async def build_match_summary_item(
    db: AsyncSession, match: Match, *, redis: Redis | None = None
) -> MatchListItem:
    innings_row = await db.scalar(
        select(Innings).where(
            Innings.match_id == match.id,
            Innings.innings_number == match.current_innings,
        )
    )
    score_summary: MatchSummaryScore | None = None
    if innings_row is not None:
        balls = (
            await db.scalars(
                select(Ball)
                .where(Ball.match_id == match.id, Ball.innings_number == innings_row.innings_number)
                .order_by(Ball.seq)
            )
        ).all()
        card = compute_innings_scorecard(innings_row, balls)
        latest_seq = balls[-1].seq if balls else 0
        if latest_seq == 0:
            max_seq = await db.scalar(
                select(func.coalesce(func.max(Ball.seq), 0)).where(Ball.match_id == match.id)
            )
            latest_seq = int(max_seq or 0)
        score_summary = MatchSummaryScore(
            innings_number=card.innings_number,
            batting_team=card.batting_team,
            bowling_team=card.bowling_team,
            runs=card.total_runs,
            wickets=card.wickets,
            overs=card.overs,
            run_rate=card.run_rate,
            target_runs=card.target_runs,
            striker=card.striker,
            non_striker=card.non_striker,
            bowler=card.bowler,
            recent_strip=card.recent_strip,
            latest_seq=latest_seq,
        )

    feed_online = True
    if redis is not None and match.is_demo and get_settings().feed_api_base_url.strip():
        flag = await redis.get(f"feed:online:{match.id}")
        if flag == "0":
            feed_online = False

    return MatchListItem(
        id=match.id,
        slug=match.slug,
        title=match.title,
        format=match.format,
        team_a=match.team_a,
        team_b=match.team_b,
        status=match.status,
        is_demo=match.is_demo,
        overs_limit=match.overs_limit,
        current_innings=match.current_innings,
        started_at=match.started_at,
        feed_online=feed_online,
        score=score_summary,
    )


async def build_match_detail(
    db: AsyncSession, redis: Redis, match: Match
) -> MatchDetailResponse:
    cache_key = f"match:snapshot:{match.id}"
    cached = await redis.get(cache_key)
    if cached:
        try:
            return MatchDetailResponse.model_validate_json(cached)
        except Exception:
            pass

    innings_rows = (
        await db.scalars(
            select(Innings)
            .where(Innings.match_id == match.id)
            .order_by(Innings.innings_number)
        )
    ).all()
    all_balls = (
        await db.scalars(
            select(Ball).where(Ball.match_id == match.id).order_by(Ball.seq)
        )
    ).all()
    summaries = (
        await db.scalars(
            select(InningsSummary)
            .where(InningsSummary.match_id == match.id)
            .order_by(InningsSummary.innings_number)
        )
    ).all()

    balls_by_innings: dict[int, list[Ball]] = defaultdict(list)
    for b in all_balls:
        balls_by_innings[b.innings_number].append(b)

    scorecards: list[InningsScorecard] = []
    for inn in innings_rows:
        card = compute_innings_scorecard(inn, balls_by_innings[inn.innings_number])
        if inn.target_runs is not None and inn.status == "in_progress":
            remaining_balls = max(0, (match.overs_limit * 6) - card.legal_balls)
            remaining_runs = max(0, inn.target_runs - card.total_runs)
            card.required_run_rate = (
                round((remaining_runs * 6) / remaining_balls, 2)
                if remaining_balls > 0
                else None
            )
        scorecards.append(card)

    current_card = next(
        (c for c in scorecards if c.innings_number == match.current_innings), None
    )
    next_over: int | None = None
    if match.status == "live" and current_card is not None:
        # Over currently in progress or not started yet:
        started_overs = {
            b.over_number for b in balls_by_innings.get(match.current_innings, [])
        }
        candidate = (current_card.legal_balls // 6) + 1
        while candidate in started_overs and candidate <= match.overs_limit:
            candidate += 1
        if candidate <= match.overs_limit:
            next_over = candidate

    list_item = await build_match_summary_item(db, match, redis=redis)
    paused = bool(await redis.get(f"sim:paused:{match.id}"))
    detail = MatchDetailResponse(
        match=list_item,
        innings=scorecards,
        summaries=[InningsSummaryOut.model_validate(s) for s in summaries],
        next_predictable_over=next_over,
        simulator_paused=paused,
    )
    await redis.set(cache_key, detail.model_dump_json(), ex=10)
    return detail


async def build_match_facts_for_ai(db: AsyncSession, match: Match) -> dict[str, Any]:
    """Compute grounded SQL aggregates for Ask-the-Match."""
    innings_rows = (
        await db.scalars(
            select(Innings)
            .where(Innings.match_id == match.id)
            .order_by(Innings.innings_number)
        )
    ).all()
    all_balls = (
        await db.scalars(
            select(Ball).where(Ball.match_id == match.id).order_by(Ball.seq)
        )
    ).all()

    balls_by_innings: dict[int, list[Ball]] = defaultdict(list)
    for b in all_balls:
        balls_by_innings[b.innings_number].append(b)

    innings_facts: list[dict[str, Any]] = []
    for inn in innings_rows:
        inn_balls = balls_by_innings[inn.innings_number]
        card = compute_innings_scorecard(inn, inn_balls)

        overs_map: dict[int, dict[str, Any]] = {}
        wickets_fall: list[dict[str, Any]] = []
        running_score = 0
        running_wickets = 0
        for b in inn_balls:
            running_score += b.runs_batter + b.extras_runs
            if b.is_wicket:
                running_wickets += 1
                wickets_fall.append(
                    {
                        "over": f"{max(0, b.over_number - 1)}.{b.ball_in_over}",
                        "player": b.dismissed_player or b.striker,
                        "kind": b.wicket_kind or "out",
                        "bowler": b.bowler,
                        "team_score": f"{running_score}/{running_wickets}",
                    }
                )
            ov = overs_map.setdefault(
                b.over_number,
                {"over_number": b.over_number, "runs": 0, "wickets": 0, "balls": []},
            )
            ov["runs"] += b.runs_batter + b.extras_runs
            if b.is_wicket:
                ov["wickets"] += 1
            ov["balls"].append(format_ball_badge(b))

        innings_facts.append(
            {
                "innings_number": card.innings_number,
                "batting_team": card.batting_team,
                "bowling_team": card.bowling_team,
                "total_runs": card.total_runs,
                "wickets": card.wickets,
                "overs": card.overs,
                "run_rate": card.run_rate,
                "target_runs": card.target_runs,
                "status": card.status,
                "extras": card.extras.model_dump(),
                "batters": [b.model_dump() for b in card.batters],
                "bowlers": [bw.model_dump() for bw in card.bowlers],
                "wickets_fall": wickets_fall,
                "overs_breakdown": list(overs_map.values()),
            }
        )

    return {
        "match_title": match.title,
        "format": match.format,
        "team_a": match.team_a,
        "team_b": match.team_b,
        "status": match.status,
        "overs_limit": match.overs_limit,
        "current_innings": match.current_innings,
        "innings": innings_facts,
    }


def _next_players_state(
    innings_row: Innings,
    balls: list[Ball],
) -> tuple[str, str, str]:
    """Determine (striker, non_striker, bowler) for the next delivery."""
    bat_squad = TEAM_SQUADS.get(innings_row.batting_team, {}).get(
        "batters",
        [f"{innings_row.batting_team} Batter {i}" for i in range(1, 12)],
    )
    bowl_squad = TEAM_SQUADS.get(innings_row.bowling_team, {}).get(
        "bowlers",
        [f"{innings_row.bowling_team} Bowler {i}" for i in range(1, 6)],
    )

    if not balls:
        return bat_squad[0], bat_squad[1], bowl_squad[0]

    striker = balls[0].striker
    non_striker = balls[0].non_striker
    used_batters: set[str] = {striker, non_striker}
    legal_count = 0

    for b in balls:
        striker = b.striker
        non_striker = b.non_striker
        used_batters.add(striker)
        used_batters.add(non_striker)

        # Rotate strike on odd physical runs
        phys_extras = b.extras_runs if b.extras_type in ("bye", "legbye") else 0
        odd_runs = (b.runs_batter + phys_extras) % 2 == 1
        if b.is_wicket:
            next_batter = next(
                (p for p in bat_squad if p not in used_batters),
                f"{innings_row.batting_team} Batter {len(used_batters) + 1}",
            )
            used_batters.add(next_batter)
            dismissed = b.dismissed_player or striker
            if dismissed == striker:
                striker = next_batter
            else:
                non_striker = next_batter
        elif odd_runs:
            striker, non_striker = non_striker, striker

        if b.legal_ball:
            legal_count += 1
            if legal_count % 6 == 0:
                striker, non_striker = non_striker, striker

    current_over_index = legal_count // 6
    bowler = bowl_squad[current_over_index % len(bowl_squad)]
    return striker, non_striker, bowler


async def _ensure_innings_summary(
    db: AsyncSession,
    redis: Redis,
    *,
    match: Match,
    innings_row: Innings,
    innings_balls: list[Ball],
) -> InningsSummary | None:
    lock_name = f"innings_summary:{match.id}:{innings_row.innings_number}"
    async with distributed_lock(redis, lock_name, ttl_seconds=20) as acquired:
        if not acquired:
            return None

        existing = await db.scalar(
            select(InningsSummary).where(
                InningsSummary.match_id == match.id,
                InningsSummary.innings_number == innings_row.innings_number,
            )
        )
        if existing is not None:
            return existing

        card = compute_innings_scorecard(innings_row, innings_balls)
        facts = card.model_dump()
        summary_text, highlights, model_name = await groq_ai.generate_innings_summary(facts)
        row = InningsSummary(
            match_id=match.id,
            innings_number=innings_row.innings_number,
            summary_text=summary_text,
            highlights=highlights,
            model_name=model_name,
        )
        db.add(row)
        try:
            await db.commit()
            await db.refresh(row)
            return row
        except IntegrityError:
            await db.rollback()
            return await db.scalar(
                select(InningsSummary).where(
                    InningsSummary.match_id == match.id,
                    InningsSummary.innings_number == innings_row.innings_number,
                )
            )


async def ingest_ball(
    db: AsyncSession,
    redis: Redis,
    *,
    match_id: uuid.UUID,
    runs_batter: int = 0,
    extras_type: str | None = None,
    extras_runs: int = 0,
    is_wicket: bool = False,
    wicket_kind: str | None = None,
    expected_seq: int | None = None,
    commentary_worker: CommentaryWorker | None = None,
) -> Ball:
    """Persist a single delivery deterministically, update innings/match, score overs,
    generate innings summaries if ended, and publish events over Redis Pub/Sub."""
    match = await db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Match not found")
    if match.status != "live":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Match is not live"
        )

    # Idempotency check if caller supplied expected_seq
    if expected_seq is not None:
        existing_ball = await db.scalar(
            select(Ball).where(Ball.match_id == match.id, Ball.seq == expected_seq)
        )
        if existing_ball is not None:
            return existing_ball

    innings_row = await db.scalar(
        select(Innings).where(
            Innings.match_id == match.id,
            Innings.innings_number == match.current_innings,
        )
    )
    if innings_row is None or innings_row.status != "in_progress":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Active innings is not in progress",
        )

    innings_balls = (
        await db.scalars(
            select(Ball)
            .where(Ball.match_id == match.id, Ball.innings_number == innings_row.innings_number)
            .order_by(Ball.seq)
        )
    ).all()

    max_seq = await db.scalar(
        select(func.coalesce(func.max(Ball.seq), 0)).where(Ball.match_id == match.id)
    )
    next_seq = expected_seq if expected_seq is not None else int(max_seq or 0) + 1

    striker, non_striker, bowler = _next_players_state(innings_row, innings_balls)

    legal_ball = extras_type not in ("wide", "noball")
    legal_before = sum(1 for b in innings_balls if b.legal_ball)
    over_number = (legal_before // 6) + 1
    ball_in_over = (legal_before % 6) + (1 if legal_ball else 0)
    if ball_in_over == 0:
        ball_in_over = 1

    if extras_type == "wide":
        runs_batter = 0
        extras_runs = max(1, extras_runs)
    elif extras_type == "noball":
        extras_runs = max(1, extras_runs)
    elif extras_type in ("bye", "legbye"):
        runs_batter = 0
        extras_runs = max(1, extras_runs)

    ball = Ball(
        match_id=match.id,
        innings_number=innings_row.innings_number,
        seq=next_seq,
        over_number=over_number,
        ball_in_over=ball_in_over,
        legal_ball=legal_ball,
        striker=striker,
        non_striker=non_striker,
        bowler=bowler,
        runs_batter=runs_batter,
        extras_type=extras_type,
        extras_runs=extras_runs,
        is_wicket=is_wicket,
        wicket_kind=(wicket_kind or "caught") if is_wicket else None,
        dismissed_player=striker if is_wicket else None,
        commentary=None,
    )
    db.add(ball)
    return await _finalize_ball_ingestion(
        db,
        redis,
        match=match,
        innings_row=innings_row,
        innings_balls=innings_balls,
        ball=ball,
        commentary_worker=commentary_worker,
        quiet=False,
    )


async def _finalize_ball_ingestion(
    db: AsyncSession,
    redis: Redis,
    *,
    match: Match,
    innings_row: Innings,
    innings_balls: list[Ball],
    ball: Ball,
    commentary_worker: CommentaryWorker | None,
    quiet: bool = False,
) -> Ball:
    updated_balls = [*innings_balls, ball]
    card_after = compute_innings_scorecard(innings_row, updated_balls)
    innings_row.total_runs = card_after.total_runs
    innings_row.wickets = card_after.wickets
    innings_row.legal_balls = card_after.legal_balls
    innings_row.extras_wides = card_after.extras.wides
    innings_row.extras_noballs = card_after.extras.noballs
    innings_row.extras_byes = card_after.extras.byes
    innings_row.extras_legbyes = card_after.extras.legbyes

    over_completed = ball.legal_ball and (card_after.legal_balls % 6 == 0)
    innings_ended = (
        card_after.wickets >= 10
        or card_after.legal_balls >= match.overs_limit * 6
        or (
            innings_row.target_runs is not None
            and card_after.total_runs >= innings_row.target_runs
        )
    )

    if innings_ended:
        innings_row.status = "completed"
        if innings_row.innings_number == 1:
            match.current_innings = 2
            second_exists = await db.scalar(
                select(Innings.id).where(
                    Innings.match_id == match.id, Innings.innings_number == 2
                )
            )
            if second_exists is None:
                db.add(
                    Innings(
                        match_id=match.id,
                        innings_number=2,
                        batting_team=innings_row.bowling_team,
                        bowling_team=innings_row.batting_team,
                        target_runs=card_after.total_runs + 1,
                        status="in_progress",
                    )
                )
        else:
            match.status = "completed"

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(
            select(Ball).where(Ball.match_id == match.id, Ball.seq == ball.seq)
        )
        if existing is not None:
            return existing
        raise

    await db.refresh(ball)
    await redis.delete(f"match:snapshot:{match.id}")

    if over_completed or innings_ended:
        lb_event = await score_over_predictions(
            db,
            redis,
            match_id=match.id,
            innings_number=innings_row.innings_number,
            over_number=ball.over_number,
        )
        if lb_event is not None:
            await publish_match_event(redis, match.id, lb_event)

    if innings_ended:
        summary = await _ensure_innings_summary(
            db,
            redis,
            match=match,
            innings_row=innings_row,
            innings_balls=updated_balls,
        )
        if summary is not None:
            await publish_match_event(
                redis,
                match.id,
                {
                    "type": "innings_summary",
                    "match_id": str(match.id),
                    "innings_number": summary.innings_number,
                    "summary_text": summary.summary_text,
                    "highlights": summary.highlights,
                    "model_name": summary.model_name,
                },
            )

    ball_out = BallOut.model_validate(ball)
    await publish_match_event(
        redis,
        match.id,
        {
            "type": "ball",
            "seq": ball.seq,
            "match_id": str(match.id),
            "ball": ball_out.model_dump(mode="json"),
            "score": {
                "innings_number": card_after.innings_number,
                "batting_team": card_after.batting_team,
                "bowling_team": card_after.bowling_team,
                "runs": card_after.total_runs,
                "wickets": card_after.wickets,
                "overs": card_after.overs,
                "run_rate": card_after.run_rate,
                "target_runs": card_after.target_runs,
                "recent_strip": card_after.recent_strip,
                "match_status": match.status,
                "current_innings": match.current_innings,
            },
        },
    )

    if quiet:
        return ball

    if ball.is_wicket:
        wicket_payload = {
            "type": "wicket_alert",
            "match_id": str(match.id),
            "seq": ball.seq,
            "title": f"WICKET! {ball.dismissed_player} out!",
            "body": (
                f"{ball.bowler} gets {ball.dismissed_player} ({ball.wicket_kind}). "
                f"{card_after.batting_team}: {card_after.total_runs}/{card_after.wickets} "
                f"({card_after.overs} ov)"
            ),
            "url": f"/matches/{match.id}",
        }
        await publish_match_event(redis, match.id, wicket_payload)
        if get_settings().app_env != "test":
            asyncio.create_task(send_wicket_push_notifications(match.id, wicket_payload))

    if commentary_worker is not None and ball.commentary is None:
        commentary_worker.enqueue(
            {
                "match_id": str(match.id),
                "ball_id": str(ball.id),
                "seq": ball.seq,
                "ball_data": {
                    "over_number": ball.over_number,
                    "ball_in_over": ball.ball_in_over,
                    "legal_ball": ball.legal_ball,
                    "striker": ball.striker,
                    "non_striker": ball.non_striker,
                    "bowler": ball.bowler,
                    "runs_batter": ball.runs_batter,
                    "extras_type": ball.extras_type,
                    "extras_runs": ball.extras_runs,
                    "is_wicket": ball.is_wicket,
                    "wicket_kind": ball.wicket_kind,
                    "dismissed_player": ball.dismissed_player,
                },
            }
        )

    return ball


async def ingest_external_ball(
    db: AsyncSession,
    redis: Redis,
    *,
    match_id: uuid.UUID,
    ball_payload: dict[str, Any],
    commentary_worker: CommentaryWorker | None = None,
    quiet: bool = False,
) -> Ball:
    """Ingest a verified delivery from the external CWC23 feed API idempotently."""
    seq = int(ball_payload["seq"])
    existing_ball = await db.scalar(
        select(Ball).where(Ball.match_id == match_id, Ball.seq == seq)
    )
    if existing_ball is not None:
        return existing_ball

    match = await db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Match not found")

    inn_num = int(ball_payload["innings_number"])
    innings_row = await db.scalar(
        select(Innings).where(Innings.match_id == match.id, Innings.innings_number == inn_num)
    )
    if innings_row is None:
        prev_inn = await db.scalar(
            select(Innings).where(
                Innings.match_id == match.id, Innings.innings_number == inn_num - 1
            )
        )
        target = (prev_inn.total_runs + 1) if prev_inn is not None else None
        if prev_inn is not None and prev_inn.status != "completed":
            prev_inn.status = "completed"
        innings_row = Innings(
            match_id=match.id,
            innings_number=inn_num,
            batting_team=str(ball_payload["batting_team"]),
            bowling_team=str(ball_payload["bowling_team"]),
            target_runs=target,
            status="in_progress",
        )
        db.add(innings_row)
        await db.flush()
    match.current_innings = inn_num

    innings_balls = (
        await db.scalars(
            select(Ball)
            .where(Ball.match_id == match.id, Ball.innings_number == inn_num)
            .order_by(Ball.seq)
        )
    ).all()

    ball_data = {
        "over_number": int(ball_payload["over_number"]),
        "ball_in_over": int(ball_payload["ball_in_over"]),
        "legal_ball": bool(ball_payload["legal_ball"]),
        "striker": str(ball_payload["striker"]),
        "non_striker": str(ball_payload["non_striker"]),
        "bowler": str(ball_payload["bowler"]),
        "runs_batter": int(ball_payload.get("runs_batter", 0)),
        "extras_type": ball_payload.get("extras_type"),
        "extras_runs": int(ball_payload.get("extras_runs", 0)),
        "is_wicket": bool(ball_payload.get("is_wicket", False)),
        "wicket_kind": ball_payload.get("wicket_kind"),
        "dismissed_player": ball_payload.get("dismissed_player"),
    }

    commentary = groq_ai._deterministic_ball_commentary(ball_data) if quiet else None
    ball = Ball(
        match_id=match.id,
        innings_number=inn_num,
        seq=seq,
        commentary=commentary,
        **ball_data,
    )
    db.add(ball)
    return await _finalize_ball_ingestion(
        db,
        redis,
        match=match,
        innings_row=innings_row,
        innings_balls=innings_balls,
        ball=ball,
        commentary_worker=commentary_worker,
        quiet=quiet,
    )


async def reset_demo_match(
    db: AsyncSession, redis: Redis, match: Match
) -> None:
    """Reset a demo match back to Innings 1 Ball 0 and notify WS clients."""
    await db.execute(delete(Ball).where(Ball.match_id == match.id))
    await db.execute(delete(InningsSummary).where(InningsSummary.match_id == match.id))
    await db.execute(delete(Prediction).where(Prediction.match_id == match.id))
    await db.execute(delete(LeaderboardEntry).where(LeaderboardEntry.match_id == match.id))
    await db.execute(delete(Innings).where(Innings.match_id == match.id))

    settings = get_settings()
    match.status = "live"
    match.current_innings = 1
    match.overs_limit = settings.demo_overs_limit
    match.started_at = datetime.now(UTC)

    db.add(
        Innings(
            match_id=match.id,
            innings_number=1,
            batting_team=match.team_a,
            bowling_team=match.team_b,
            total_runs=0,
            wickets=0,
            legal_balls=0,
            status="in_progress",
        )
    )
    await db.commit()
    await redis.delete(f"match:snapshot:{match.id}")
    await publish_match_event(
        redis,
        match.id,
        {
            "type": "match_reset",
            "match_id": str(match.id),
            "seq": 0,
            "message": "New demo match cycle started",
        },
    )
