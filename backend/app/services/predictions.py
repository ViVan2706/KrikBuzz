import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status
from redis.asyncio import Redis
from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import distributed_lock
from app.models import Ball, Innings, LeaderboardEntry, Match, Prediction, User
from app.schemas.match import LeaderboardRow

BUCKET_INDEX = {"0-5": 0, "6-10": 1, "11+": 2}


def runs_to_bucket(runs: int) -> str:
    if runs <= 5:
        return "0-5"
    if runs <= 10:
        return "6-10"
    return "11+"


def compute_prediction_points(predicted_bucket: str, actual_bucket: str) -> tuple[int, bool, bool]:
    """Return (points, is_exact, is_adjacent)."""
    if predicted_bucket == actual_bucket:
        return 10, True, False
    if abs(BUCKET_INDEX[predicted_bucket] - BUCKET_INDEX[actual_bucket]) == 1:
        return 3, False, True
    return 0, False, False


async def place_prediction(
    db: AsyncSession,
    *,
    match: Match,
    user_id: uuid.UUID,
    innings_number: int,
    over_number: int,
    bucket: str,
) -> Prediction:
    if match.status != "live":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Predictions are only accepted for live matches",
        )
    if over_number > match.overs_limit:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Over must be between 1 and {match.overs_limit}",
        )
    if innings_number < match.current_innings:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Predictions for completed innings are closed",
        )

    innings_row = await db.scalar(
        select(Innings).where(
            Innings.match_id == match.id,
            Innings.innings_number == innings_number,
        )
    )
    if innings_row is not None and innings_row.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This innings has already completed",
        )

    # Auto-lock once the over has started (any ball recorded in this over)
    started_ball = await db.scalar(
        select(Ball.id)
        .where(
            Ball.match_id == match.id,
            Ball.innings_number == innings_number,
            Ball.over_number == over_number,
        )
        .limit(1)
    )
    if started_ball is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Predictions for innings {innings_number} over {over_number} are locked",
        )

    prediction = Prediction(
        match_id=match.id,
        user_id=user_id,
        innings_number=innings_number,
        over_number=over_number,
        bucket=bucket,
        status="open",
    )
    db.add(prediction)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already submitted a prediction for this over",
        ) from exc

    await db.refresh(prediction)
    return prediction


async def get_leaderboard(db: AsyncSession, match_id: uuid.UUID) -> list[LeaderboardRow]:
    stmt = (
        select(LeaderboardEntry, User.name)
        .join(User, User.id == LeaderboardEntry.user_id)
        .where(LeaderboardEntry.match_id == match_id)
        .order_by(
            desc(LeaderboardEntry.total_points),
            desc(LeaderboardEntry.exact_hits),
            desc(LeaderboardEntry.adjacent_hits),
            LeaderboardEntry.updated_at,
        )
        .limit(100)
    )
    rows = (await db.execute(stmt)).all()
    return [
        LeaderboardRow(
            rank=idx + 1,
            user_id=entry.user_id,
            name=name,
            total_points=entry.total_points,
            exact_hits=entry.exact_hits,
            adjacent_hits=entry.adjacent_hits,
        )
        for idx, (entry, name) in enumerate(rows)
    ]


async def score_over_predictions(
    db: AsyncSession,
    redis: Redis,
    *,
    match_id: uuid.UUID,
    innings_number: int,
    over_number: int,
) -> dict | None:
    """Score all open predictions for a completed over under a distributed lock."""
    lock_key = f"score_over:{match_id}:{innings_number}:{over_number}"
    async with distributed_lock(redis, lock_key, ttl_seconds=15) as acquired:
        if not acquired:
            return None

        open_preds = (
            await db.scalars(
                select(Prediction).where(
                    Prediction.match_id == match_id,
                    Prediction.innings_number == innings_number,
                    Prediction.over_number == over_number,
                    Prediction.status == "open",
                )
            )
        ).all()

        if not open_preds:
            return None

        actual_runs = await db.scalar(
            select(func.coalesce(func.sum(Ball.runs_batter + Ball.extras_runs), 0)).where(
                Ball.match_id == match_id,
                Ball.innings_number == innings_number,
                Ball.over_number == over_number,
            )
        )
        actual_runs_int = int(actual_runs or 0)
        actual_bucket = runs_to_bucket(actual_runs_int)
        now = datetime.now(UTC)

        for pred in open_preds:
            pts, is_exact, is_adj = compute_prediction_points(pred.bucket, actual_bucket)
            pred.actual_runs = actual_runs_int
            pred.points_awarded = pts
            pred.status = "scored"

            lb_entry = await db.scalar(
                select(LeaderboardEntry).where(
                    LeaderboardEntry.match_id == match_id,
                    LeaderboardEntry.user_id == pred.user_id,
                )
            )
            if lb_entry is None:
                lb_entry = LeaderboardEntry(
                    match_id=match_id,
                    user_id=pred.user_id,
                    total_points=pts,
                    exact_hits=1 if is_exact else 0,
                    adjacent_hits=1 if is_adj else 0,
                    updated_at=now,
                )
                db.add(lb_entry)
            else:
                lb_entry.total_points += pts
                if is_exact:
                    lb_entry.exact_hits += 1
                if is_adj:
                    lb_entry.adjacent_hits += 1
                lb_entry.updated_at = now

        await db.commit()
        entries = await get_leaderboard(db, match_id)
        return {
            "type": "leaderboard",
            "match_id": str(match_id),
            "innings_number": innings_number,
            "over_number": over_number,
            "actual_runs": actual_runs_int,
            "actual_bucket": actual_bucket,
            "entries": [row.model_dump(mode="json") for row in entries],
        }
