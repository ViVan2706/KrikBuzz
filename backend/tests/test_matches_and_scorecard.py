import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Innings, Match
from app.services import feed_sync
from app.services.scorecard import ingest_ball


@pytest.mark.asyncio
async def test_list_matches_and_balls_since_seq(
    client: AsyncClient, db_session: AsyncSession, fake_redis
) -> None:
    cwc = await db_session.scalar(select(Match).where(Match.slug == "cwc-2023-final"))
    assert cwc is not None
    cwc_id = cwc.id

    for runs in (4, 0, 6):
        await ingest_ball(db_session, fake_redis, match_id=cwc_id, runs_batter=runs)
    await ingest_ball(
        db_session, fake_redis, match_id=cwc_id, extras_type="wide", extras_runs=1
    )

    matches_resp = await client.get("/api/matches")
    assert matches_resp.status_code == 200
    matches = matches_resp.json()
    demo = next(m for m in matches if m["slug"] == "cwc-2023-final")
    assert demo["is_demo"] is True
    assert demo["score"]["runs"] == 11
    assert demo["score"]["overs"] == "0.3"
    assert demo["score"]["latest_seq"] == 4

    balls_resp = await client.get(f"/api/matches/{demo['id']}/balls?since=2")
    assert balls_resp.status_code == 200
    balls = balls_resp.json()["balls"]
    assert [b["seq"] for b in balls] == [3, 4]


@pytest.mark.asyncio
async def test_deterministic_scorecard_overs_extras_and_idempotency(
    client: AsyncClient, db_session: AsyncSession, fake_redis
) -> None:
    cwc = await db_session.scalar(select(Match).where(Match.slug == "cwc-2023-final"))
    assert cwc is not None
    cwc_id = cwc.id

    await ingest_ball(db_session, fake_redis, match_id=cwc_id, runs_batter=4)
    await ingest_ball(db_session, fake_redis, match_id=cwc_id, runs_batter=0)
    await ingest_ball(db_session, fake_redis, match_id=cwc_id, runs_batter=6)
    await ingest_ball(
        db_session, fake_redis, match_id=cwc_id, extras_type="wide", extras_runs=1
    )

    # 3 more legal balls + 1 noball -> reaches 1.0 over cleanly
    await ingest_ball(
        db_session,
        fake_redis,
        match_id=cwc_id,
        runs_batter=2,
        extras_type="noball",
        extras_runs=1,
    )
    await ingest_ball(db_session, fake_redis, match_id=cwc_id, runs_batter=1)
    await ingest_ball(db_session, fake_redis, match_id=cwc_id, runs_batter=0)
    await ingest_ball(
        db_session,
        fake_redis,
        match_id=cwc_id,
        runs_batter=0,
        is_wicket=True,
        wicket_kind="bowled",
    )

    # Idempotent replay of seq=5 must not duplicate or double-count
    dup = await ingest_ball(
        db_session,
        fake_redis,
        match_id=cwc_id,
        runs_batter=6,
        expected_seq=5,
    )
    assert dup.seq == 5
    assert dup.runs_batter == 2

    detail_resp = await client.get(f"/api/matches/{cwc_id}")
    assert detail_resp.status_code == 200
    inn1 = detail_resp.json()["innings"][0]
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
        "/api/matches/cwc-2023-final/simulate",
        headers=headers,
        json={"action": "pause"},
    )
    assert pause_resp.status_code == 200

    detail = (await client.get("/api/matches/cwc-2023-final")).json()
    assert detail["simulator_paused"] is True

    next_over_resp = await client.post(
        "/api/matches/cwc-2023-final/simulate",
        headers=headers,
        json={"action": "next_over"},
    )
    assert next_over_resp.status_code == 200
    assert len(next_over_resp.json()["emitted_balls"]) >= 6

    reset_resp = await client.post(
        "/api/matches/cwc-2023-final/simulate",
        headers=headers,
        json={"action": "reset_demo"},
    )
    assert reset_resp.status_code == 200

    balls_after_reset = (await client.get("/api/matches/cwc-2023-final/balls?since=0")).json()
    assert balls_after_reset["balls"] == []


@pytest.mark.asyncio
async def test_external_cwc23_feed_sync_innings_transition_and_reset(
    client: AsyncClient,
    db_session: AsyncSession,
    fake_redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(
        settings, "feed_api_base_url", "https://cwcfinal23simulatorapi.onrender.com"
    )
    cwc = await db_session.scalar(select(Match).where(Match.slug == "cwc-2023-final"))
    assert cwc is not None

    batches = [
        {
            "current_seq": 2,
            "total_balls": 569,
            "balls": [
                {
                    "seq": 1,
                    "innings_number": 1,
                    "batting_team": "India",
                    "bowling_team": "Australia",
                    "over_number": 1,
                    "ball_in_over": 1,
                    "legal_ball": True,
                    "striker": "RG Sharma",
                    "non_striker": "Shubman Gill",
                    "bowler": "MA Starc",
                    "runs_batter": 4,
                    "extras_type": None,
                    "extras_runs": 0,
                    "is_wicket": False,
                    "wicket_kind": None,
                    "dismissed_player": None,
                },
                {
                    "seq": 2,
                    "innings_number": 1,
                    "batting_team": "India",
                    "bowling_team": "Australia",
                    "over_number": 1,
                    "ball_in_over": 2,
                    "legal_ball": True,
                    "striker": "RG Sharma",
                    "non_striker": "Shubman Gill",
                    "bowler": "MA Starc",
                    "runs_batter": 0,
                    "extras_type": None,
                    "extras_runs": 0,
                    "is_wicket": True,
                    "wicket_kind": "caught",
                    "dismissed_player": "RG Sharma",
                },
            ],
        },
        # Next tick jumps to innings 2 start (seq=3) to test innings transition
        {
            "current_seq": 3,
            "total_balls": 569,
            "balls": [
                {
                    "seq": 3,
                    "innings_number": 2,
                    "batting_team": "Australia",
                    "bowling_team": "India",
                    "over_number": 1,
                    "ball_in_over": 1,
                    "legal_ball": True,
                    "striker": "DA Warner",
                    "non_striker": "TM Head",
                    "bowler": "JJ Bumrah",
                    "runs_batter": 4,
                    "extras_type": None,
                    "extras_runs": 0,
                    "is_wicket": False,
                    "wicket_kind": None,
                    "dismissed_player": None,
                }
            ],
        },
        # Remote looped back to seq=0 -> must reset locally
        {"current_seq": 0, "total_balls": 569, "balls": []},
        {"current_seq": 0, "total_balls": 569, "balls": []},
    ]

    async def _fake_fetch(_base_url: str, *, since: int, timeout_seconds: float = 30.0):
        return batches.pop(0)

    monkeypatch.setattr(feed_sync, "fetch_external_balls_since", _fake_fetch)

    synced1 = await feed_sync.sync_match_from_external_api(db_session, fake_redis, cwc)
    assert [b.seq for b in synced1] == [1, 2]
    assert synced1[0].striker == "RG Sharma"
    assert synced1[1].is_wicket is True

    synced2 = await feed_sync.sync_match_from_external_api(db_session, fake_redis, cwc)
    assert len(synced2) == 1
    assert synced2[0].innings_number == 2
    assert synced2[0].striker == "DA Warner"

    inn2 = await db_session.scalar(
        select(Innings).where(Innings.match_id == cwc.id, Innings.innings_number == 2)
    )
    assert inn2 is not None and inn2.target_runs == 5

    # Wrap-around reset check
    synced3 = await feed_sync.sync_match_from_external_api(db_session, fake_redis, cwc)
    assert synced3 == []
    balls_after = (await client.get("/api/matches/cwc-2023-final/balls?since=0")).json()["balls"]
    assert balls_after == []

    # Network outage sets feed_online=False on match list/detail
    async def _failing_fetch(_base_url: str, *, since: int, timeout_seconds: float = 15.0):
        raise ConnectionError("Internet disconnected")

    monkeypatch.setattr(feed_sync, "fetch_external_balls_since", _failing_fetch)
    offline_synced = await feed_sync.sync_match_from_external_api(db_session, fake_redis, cwc)
    assert offline_synced == []
    detail_offline = (await client.get("/api/matches/cwc-2023-final")).json()
    assert detail_offline["match"]["feed_online"] is False
