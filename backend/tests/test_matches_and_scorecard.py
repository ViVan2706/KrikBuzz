import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Match
from app.services.scorecard import ingest_ball


@pytest.mark.asyncio
async def test_list_matches_and_balls_since_seq(client: AsyncClient) -> None:
    matches_resp = await client.get("/api/matches")
    assert matches_resp.status_code == 200
    matches = matches_resp.json()
    assert len(matches) >= 1
    demo = next(m for m in matches if m["slug"] == "demo-live-t20")
    assert demo["is_demo"] is True
    assert demo["score"]["runs"] == 11
    assert demo["score"]["overs"] == "0.3"
    assert demo["score"]["latest_seq"] == 4

    # All balls since=2 -> strictly 3, 4 in ascending seq order
    balls_resp = await client.get(f"/api/matches/{demo['id']}/balls?since=2")
    assert balls_resp.status_code == 200
    balls = balls_resp.json()["balls"]
    assert [b["seq"] for b in balls] == [3, 4]


@pytest.mark.asyncio
async def test_deterministic_scorecard_overs_extras_and_idempotency(
    client: AsyncClient, db_session: AsyncSession, fake_redis
) -> None:
    demo = await db_session.scalar(select(Match).where(Match.slug == "demo-live-t20"))
    assert demo is not None

    # Seed has 3 legal balls + 1 wide (seq 1..4, 11 runs).
    # Add 3 more legal balls + 1 noball -> should reach 1.0 over cleanly!
    await ingest_ball(
        db_session,
        fake_redis,
        match_id=demo.id,
        runs_batter=2,
        extras_type="noball",
        extras_runs=1,
    )
    await ingest_ball(db_session, fake_redis, match_id=demo.id, runs_batter=1)
    await ingest_ball(db_session, fake_redis, match_id=demo.id, runs_batter=0)
    await ingest_ball(
        db_session,
        fake_redis,
        match_id=demo.id,
        runs_batter=0,
        is_wicket=True,
        wicket_kind="bowled",
    )

    # Idempotent replay of seq=5 must not duplicate or double-count
    dup = await ingest_ball(
        db_session,
        fake_redis,
        match_id=demo.id,
        runs_batter=6,
        expected_seq=5,
    )
    assert dup.seq == 5
    assert dup.runs_batter == 2

    detail_resp = await client.get(f"/api/matches/{demo.id}")
    assert detail_resp.status_code == 200
    inn1 = detail_resp.json()["innings"][0]
    # Runs: 11 (seed) + (2+1 nb) + 1 + 0 + 0 = 15; legal balls = 6 => overs "1.0"
    assert inn1["total_runs"] == 15
    assert inn1["legal_balls"] == 6
    assert inn1["overs"] == "1.0"
    assert inn1["wickets"] == 1
    assert inn1["extras"]["wides"] == 1
    assert inn1["extras"]["noballs"] == 1
    assert inn1["run_rate"] == 15.0


@pytest.mark.asyncio
async def test_admin_simulate_actions_next_over_pause_and_reset(client: AsyncClient) -> None:
    settings = get_settings()
    login = await client.post(
        "/api/auth/login",
        json={"email": settings.seed_admin_email, "password": settings.seed_admin_password},
    )
    headers = {"Authorization": f"Bearer {login.json()['token']}"}

    pause_resp = await client.post(
        "/api/matches/demo-live-t20/simulate",
        headers=headers,
        json={"action": "pause"},
    )
    assert pause_resp.status_code == 200

    detail = (await client.get("/api/matches/demo-live-t20")).json()
    assert detail["simulator_paused"] is True

    next_over_resp = await client.post(
        "/api/matches/demo-live-t20/simulate",
        headers=headers,
        json={"action": "next_over"},
    )
    assert next_over_resp.status_code == 200
    assert len(next_over_resp.json()["emitted_balls"]) >= 3

    reset_resp = await client.post(
        "/api/matches/demo-live-t20/simulate",
        headers=headers,
        json={"action": "reset_demo"},
    )
    assert reset_resp.status_code == 200

    balls_after_reset = (await client.get("/api/matches/demo-live-t20/balls?since=0")).json()
    assert balls_after_reset["balls"] == []
