import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Ball, InningsSummary, Match
from app.services import groq_ai
from app.services.scorecard import ingest_ball


async def _login_headers(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


@pytest.mark.asyncio
async def test_predictions_auto_lock_and_over_scoring_leaderboard(
    client: AsyncClient, db_session: AsyncSession, fake_redis
) -> None:
    settings = get_settings()
    fan_headers = await _login_headers(client, settings.seed_fan_email, settings.seed_fan_password)
    demo = await db_session.scalar(select(Match).where(Match.slug == "demo-live-t20"))
    assert demo is not None
    demo_id = demo.id

    # Over 1 has already started (seq 1..4) -> must be locked (409)
    locked_resp = await client.post(
        f"/api/matches/{demo_id}/predictions",
        headers=fan_headers,
        json={"innings": 1, "over": 1, "bucket": "11+"},
    )
    assert locked_resp.status_code == 409

    # Over 2 has not started -> fan predicts "6-10"
    ok_resp = await client.post(
        f"/api/matches/{demo_id}/predictions",
        headers=fan_headers,
        json={"innings": 1, "over": 2, "bucket": "6-10"},
    )
    assert ok_resp.status_code == 201

    # Duplicate entry for same over -> 409
    dup_resp = await client.post(
        f"/api/matches/{demo_id}/predictions",
        headers=fan_headers,
        json={"innings": 1, "over": 2, "bucket": "0-5"},
    )
    assert dup_resp.status_code == 409

    # Complete Over 1 (3 more legal balls)
    for _ in range(3):
        await ingest_ball(db_session, fake_redis, match_id=demo_id, runs_batter=0)

    # Complete Over 2 with 4 runs total -> bucket "0-5" (adjacent to "6-10" -> +3 points)
    for runs in (1, 1, 1, 1, 0, 0):
        await ingest_ball(db_session, fake_redis, match_id=demo_id, runs_batter=runs)

    lb_resp = await client.get(f"/api/matches/{demo_id}/leaderboard")
    assert lb_resp.status_code == 200
    entries = lb_resp.json()["entries"]
    assert len(entries) == 1
    assert entries[0]["total_points"] == 3
    assert entries[0]["adjacent_hits"] == 1
    assert entries[0]["exact_hits"] == 0


@pytest.mark.asyncio
async def test_chat_moderation_422_and_rate_limit_429(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    fan_headers = await _login_headers(client, settings.seed_fan_email, settings.seed_fan_password)

    # Deterministic abuse filter -> 422
    abuse_resp = await client.post(
        "/api/matches/demo-live-t20/chat",
        headers=fan_headers,
        json={"text": "You are such a bastard"},
    )
    assert abuse_resp.status_code == 422

    # Mocked Groq moderation blocking subtle toxicity -> 422
    async def _mock_mod(text: str):
        if "toxic" in text.lower():
            return False, "Harassment detected by AI moderator"
        return True, None

    monkeypatch.setattr(groq_ai, "moderate_chat_message", _mock_mod)

    ai_block = await client.post(
        "/api/matches/demo-live-t20/chat",
        headers=fan_headers,
        json={"text": "toxic insult"},
    )
    assert ai_block.status_code == 422
    assert "moderation" in ai_block.json()["detail"].lower()

    # 5 approved messages succeed in 10s window, 6th hits 429
    # Wait: the 2 blocked attempts above already consumed 2 rate-limit slots in the window!
    # So 3 more succeed (total 5), and the 4th (6th overall) hits 429.
    for i in range(3):
        ok_msg = await client.post(
            "/api/matches/demo-live-t20/chat",
            headers=fan_headers,
            json={"text": f"What a shot #{i}!"},
        )
        assert ok_msg.status_code == 201

    rate_limited = await client.post(
        "/api/matches/demo-live-t20/chat",
        headers=fan_headers,
        json={"text": "Message #6 too fast"},
    )
    assert rate_limited.status_code == 429
    assert "Retry-After" in rate_limited.headers

    history = await client.get("/api/matches/demo-live-t20/chat")
    assert history.status_code == 200
    assert len(history.json()) == 3


@pytest.mark.asyncio
async def test_grounded_ask_the_match_and_innings_end_summary(
    client: AsyncClient, db_session: AsyncSession, fake_redis
) -> None:
    # Deterministic SQL-grounded Q&A
    top_scorer_resp = await client.post(
        "/api/matches/demo-live-t20/ask",
        json={"question": "Who is the top scorer?"},
    )
    assert top_scorer_resp.status_code == 200
    assert "R. Sharma" in top_scorer_resp.json()["answer"]
    assert "10" in top_scorer_resp.json()["answer"]

    # Unplayed over -> explicit refusal without inventing data
    missing_over_resp = await client.post(
        "/api/matches/demo-live-t20/ask",
        json={"question": "What happened in over 4?"},
    )
    assert missing_over_resp.status_code == 200
    ans_lower = missing_over_resp.json()["answer"].lower()
    assert "don't have" in ans_lower or "cannot" in ans_lower

    # End innings via admin simulate -> triggers 3-highlight innings summary
    settings = get_settings()
    admin_headers = await _login_headers(
        client, settings.seed_admin_email, settings.seed_admin_password
    )
    end_resp = await client.post(
        "/api/matches/demo-live-t20/simulate",
        headers=admin_headers,
        json={"action": "end_innings"},
    )
    assert end_resp.status_code == 200

    demo = await db_session.scalar(select(Match).where(Match.slug == "demo-live-t20"))
    assert demo is not None
    assert demo.current_innings == 2

    summary = await db_session.scalar(
        select(InningsSummary).where(
            InningsSummary.match_id == demo.id, InningsSummary.innings_number == 1
        )
    )
    assert summary is not None
    assert len(summary.highlights) == 3

    # Verify Ball commentary generator produces 1-line commentary from single-ball data
    first_ball = await db_session.scalar(
        select(Ball).where(Ball.match_id == demo.id, Ball.seq == 1)
    )
    assert first_ball is not None
    line = await groq_ai.generate_ball_commentary(
        {
            "over_number": first_ball.over_number,
            "ball_in_over": first_ball.ball_in_over,
            "legal_ball": first_ball.legal_ball,
            "striker": first_ball.striker,
            "non_striker": first_ball.non_striker,
            "bowler": first_ball.bowler,
            "runs_batter": first_ball.runs_batter,
            "extras_type": first_ball.extras_type,
            "extras_runs": first_ball.extras_runs,
            "is_wicket": first_ball.is_wicket,
        }
    )
    assert isinstance(line, str) and len(line) > 5 and "\n" not in line
