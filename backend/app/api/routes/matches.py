from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from redis.asyncio import Redis
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, get_current_user, rate_limit, require_roles
from app.core.config import get_settings
from app.core.database import get_db
from app.core.redis import check_rate_limit, get_redis
from app.models import Ball, ChatMessage, Innings, Match, Prediction, User
from app.schemas.match import (
    AskMatchRequest,
    AskMatchResponse,
    BallOut,
    BallsResponse,
    ChatCreateRequest,
    ChatMessageOut,
    LeaderboardResponse,
    MatchDetailResponse,
    MatchListItem,
    PredictionOut,
    PredictionRequest,
    SimulateRequest,
    SimulateResponse,
)
from app.services import groq_ai, predictions, scorecard
from app.services.audit import write_audit_log
from app.services.feed_sync import post_external_simulator, sync_match_from_external_api
from app.services.simulator import pick_random_ball_outcome
from app.services.ws_hub import publish_match_event

router = APIRouter(prefix="/api/matches", tags=["matches"])


@router.get("", response_model=list[MatchListItem])
async def list_matches(
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> list[MatchListItem]:
    rows = (
        await db.scalars(
            select(Match).order_by(desc(Match.is_demo), desc(Match.created_at))
        )
    ).all()
    items: list[MatchListItem] = []
    for match in rows:
        items.append(await scorecard.build_match_summary_item(db, match, redis=redis))
    return items


@router.get("/{match_id}", response_model=MatchDetailResponse)
async def get_match_detail(
    match_id: str,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> MatchDetailResponse:
    match = await scorecard.resolve_match(db, match_id)
    return await scorecard.build_match_detail(db, redis, match)


@router.get("/{match_id}/balls", response_model=BallsResponse)
async def get_match_balls(
    match_id: str,
    since: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> BallsResponse:
    match = await scorecard.resolve_match(db, match_id)
    balls = (
        await db.scalars(
            select(Ball)
            .where(Ball.match_id == match.id, Ball.seq > since)
            .order_by(Ball.seq.asc())
        )
    ).all()
    return BallsResponse(balls=[BallOut.model_validate(b) for b in balls])


@router.post("/{match_id}/simulate", response_model=SimulateResponse)
async def simulate_match_event(
    match_id: str,
    request: Request,
    payload: SimulateRequest = Body(default_factory=SimulateRequest),
    admin_user: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> SimulateResponse:
    match = await scorecard.resolve_match(db, match_id)
    commentary_worker = getattr(request.app.state, "commentary_worker", None)
    settings = get_settings()
    feed_url = settings.feed_api_base_url.strip()
    emitted: list[BallOut] = []
    message = "Simulation applied"

    # When connected to the external CWC23 feed API and no local custom ball override is specified,
    # forward simulator controls to the external feed and sync immediately.
    has_custom_override = (
        payload.runs_batter is not None
        or payload.extras_type is not None
        or payload.is_wicket
    )
    if match.is_demo and feed_url and not has_custom_override:
        if payload.action == "pause":
            await post_external_simulator(feed_url, path="/api/simulator/pause")
            await redis.set(f"sim:paused:{match.id}", "1")
            message = "External CWC23 feed paused"
        elif payload.action == "resume":
            await post_external_simulator(feed_url, path="/api/simulator/resume")
            await redis.delete(f"sim:paused:{match.id}")
            message = "External CWC23 feed resumed"
        elif payload.action == "reset_demo":
            target_seq = payload.seq if payload.seq is not None else 0
            await post_external_simulator(
                feed_url, path="/api/simulator/reset", payload={"seq": target_seq}
            )
            await scorecard.reset_demo_match(db, redis, match)
            synced = await sync_match_from_external_api(
                db, redis, match, commentary_worker=commentary_worker
            )
            emitted = [BallOut.model_validate(b) for b in synced]
            message = f"External CWC23 feed reset to seq={target_seq}"
        elif payload.action == "ball":
            await post_external_simulator(
                feed_url, path="/api/simulator/step", payload={"count": 1}
            )
            synced = await sync_match_from_external_api(
                db, redis, match, commentary_worker=commentary_worker
            )
            emitted = [BallOut.model_validate(b) for b in synced]
            message = f"Synced {len(emitted)} ball(s) from CWC23 feed"
        elif payload.action == "next_over":
            await post_external_simulator(
                feed_url, path="/api/simulator/step", payload={"count": 6}
            )
            synced = await sync_match_from_external_api(
                db, redis, match, commentary_worker=commentary_worker
            )
            emitted = [BallOut.model_validate(b) for b in synced]
            message = f"Stepped & synced {len(emitted)} deliveries from CWC23 feed"
        elif payload.action == "end_innings":
            # Jump directly to start of Australia's chase (seq 307 = end of India's 240/10)
            await post_external_simulator(
                feed_url, path="/api/simulator/reset", payload={"seq": 307}
            )
            await scorecard.reset_demo_match(db, redis, match)
            synced = await sync_match_from_external_api(
                db, redis, match, commentary_worker=commentary_worker
            )
            emitted = [BallOut.model_validate(b) for b in synced]
            message = "Synced end of India innings (240/10, seq=307)"
    elif payload.action == "pause":
        await redis.set(f"sim:paused:{match.id}", "1")
        message = "Simulator paused"
    elif payload.action == "resume":
        await redis.delete(f"sim:paused:{match.id}")
        message = "Simulator resumed"
    elif payload.action == "reset_demo":
        await scorecard.reset_demo_match(db, redis, match)
        message = "Demo match reset"
    elif payload.action == "ball":
        if has_custom_override:
            kwargs = {
                "runs_batter": payload.runs_batter or 0,
                "extras_type": payload.extras_type,
                "extras_runs": payload.extras_runs,
                "is_wicket": payload.is_wicket,
                "wicket_kind": payload.wicket_kind,
            }
        else:
            kwargs = pick_random_ball_outcome()
        ball = await scorecard.ingest_ball(
            db,
            redis,
            match_id=match.id,
            commentary_worker=commentary_worker,
            **kwargs,
        )
        emitted.append(BallOut.model_validate(ball))
        message = f"Simulated ball seq={ball.seq}"
    elif payload.action == "next_over":
        innings_row = await db.scalar(
            select(Innings).where(
                Innings.match_id == match.id,
                Innings.innings_number == match.current_innings,
            )
        )
        if innings_row is None or innings_row.status != "in_progress":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No active innings to advance",
            )
        remaining = 6 - (innings_row.legal_balls % 6)
        if remaining == 0:
            remaining = 6
        legal_done = 0
        while legal_done < remaining:
            refreshed_match = await db.get(Match, match.id)
            if refreshed_match is None or refreshed_match.status != "live":
                break
            current_inn_num = refreshed_match.current_innings
            ball = await scorecard.ingest_ball(
                db,
                redis,
                match_id=match.id,
                commentary_worker=commentary_worker,
                **pick_random_ball_outcome(),
            )
            emitted.append(BallOut.model_validate(ball))
            if ball.legal_ball:
                legal_done += 1
            refreshed_after = await db.get(Match, match.id)
            if refreshed_after and refreshed_after.current_innings != current_inn_num:
                break
        message = f"Simulated {len(emitted)} deliveries"
    elif payload.action == "end_innings":
        innings_row = await db.scalar(
            select(Innings).where(
                Innings.match_id == match.id,
                Innings.innings_number == match.current_innings,
            )
        )
        if innings_row is None or innings_row.status != "in_progress":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Active innings already ended",
            )
        while True:
            refreshed_inn = await db.scalar(
                select(Innings).where(
                    Innings.match_id == match.id,
                    Innings.innings_number == innings_row.innings_number,
                )
            )
            if refreshed_inn is None or refreshed_inn.status == "completed":
                break
            ball = await scorecard.ingest_ball(
                db,
                redis,
                match_id=match.id,
                runs_batter=0,
                is_wicket=True,
                wicket_kind="bowled",
                commentary_worker=commentary_worker,
            )
            emitted.append(BallOut.model_validate(ball))
        message = f"Ended innings {innings_row.innings_number}"

    await write_audit_log(
        db,
        action="admin.simulate",
        resource_type="match",
        actor_user_id=admin_user.id,
        resource_id=str(match.id),
        ip_address=get_client_ip(request),
        metadata={"sim_action": payload.action, "emitted_count": len(emitted)},
    )
    await db.commit()

    return SimulateResponse(
        action=payload.action,
        match_id=match.id,
        emitted_balls=emitted,
        message=message,
    )


@router.post("/{match_id}/predictions", response_model=PredictionOut, status_code=201)
async def create_prediction(
    match_id: str,
    payload: PredictionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PredictionOut:
    match = await scorecard.resolve_match(db, match_id)
    pred = await predictions.place_prediction(
        db,
        match=match,
        user_id=current_user.id,
        innings_number=payload.innings,
        over_number=payload.over,
        bucket=payload.bucket,
    )
    return PredictionOut.model_validate(pred)


@router.get("/{match_id}/predictions", response_model=list[PredictionOut])
async def list_my_predictions(
    match_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[PredictionOut]:
    match = await scorecard.resolve_match(db, match_id)
    rows = (
        await db.scalars(
            select(Prediction)
            .where(Prediction.match_id == match.id, Prediction.user_id == current_user.id)
            .order_by(Prediction.innings_number, Prediction.over_number)
        )
    ).all()
    return [PredictionOut.model_validate(r) for r in rows]


@router.get("/{match_id}/leaderboard", response_model=LeaderboardResponse)
async def get_match_leaderboard(
    match_id: str,
    db: AsyncSession = Depends(get_db),
) -> LeaderboardResponse:
    match = await scorecard.resolve_match(db, match_id)
    entries = await predictions.get_leaderboard(db, match.id)
    return LeaderboardResponse(match_id=match.id, entries=entries)


@router.get("/{match_id}/chat", response_model=list[ChatMessageOut])
async def list_chat_messages(
    match_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> list[ChatMessageOut]:
    match = await scorecard.resolve_match(db, match_id)
    stmt = (
        select(ChatMessage, User.name)
        .join(User, User.id == ChatMessage.user_id)
        .where(
            ChatMessage.match_id == match.id,
            ChatMessage.moderation_status == "approved",
        )
        .order_by(desc(ChatMessage.created_at))
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()
    return [
        ChatMessageOut(
            id=msg.id,
            match_id=msg.match_id,
            user_id=msg.user_id,
            user_name=name,
            text=msg.text,
            created_at=msg.created_at,
        )
        for msg, name in reversed(rows)
    ]


@router.post("/{match_id}/chat", response_model=ChatMessageOut, status_code=201)
async def post_chat_message(
    match_id: str,
    payload: ChatCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> ChatMessageOut:
    match = await scorecard.resolve_match(db, match_id)

    # Per-user sliding-window rate limit: 5 messages per 10 seconds
    allowed, _, retry_after = await check_rate_limit(
        redis,
        key=f"rl:chat:{current_user.id}",
        limit=5,
        window_seconds=10,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Chat rate limit exceeded (5 messages per 10 seconds).",
            headers={"Retry-After": str(retry_after)},
        )

    is_allowed, reason = await groq_ai.moderate_chat_message(payload.text)
    if not is_allowed:
        blocked = ChatMessage(
            match_id=match.id,
            user_id=current_user.id,
            text=payload.text,
            moderation_status="blocked",
            moderation_reason=reason,
        )
        db.add(blocked)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Message blocked by moderation: {reason}",
        )

    msg = ChatMessage(
        match_id=match.id,
        user_id=current_user.id,
        text=payload.text,
        moderation_status="approved",
    )
    db.add(msg)
    await db.commit()
    await db.refresh(msg)

    out = ChatMessageOut(
        id=msg.id,
        match_id=msg.match_id,
        user_id=msg.user_id,
        user_name=current_user.name,
        text=msg.text,
        created_at=msg.created_at,
    )
    await publish_match_event(
        redis,
        match.id,
        {
            "type": "chat",
            "match_id": str(match.id),
            "message": out.model_dump(mode="json"),
        },
    )
    return out


@router.post(
    "/{match_id}/ask",
    response_model=AskMatchResponse,
    dependencies=[Depends(rate_limit(scope="match:ask", limit=20, window_seconds=60))],
)
async def ask_the_match(
    match_id: str,
    payload: AskMatchRequest,
    db: AsyncSession = Depends(get_db),
) -> AskMatchResponse:
    match = await scorecard.resolve_match(db, match_id)
    facts = await scorecard.build_match_facts_for_ai(db, match)
    answer, model_used = await groq_ai.answer_match_question(payload.question, facts)
    return AskMatchResponse(answer=answer, grounded=True, model=model_used)
