import asyncio
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.core.security import hash_password
from app.models import Ball, Innings, Match, User


async def seed_database(db: AsyncSession) -> None:
    """Idempotently seed demo admin, demo fan, and the always-live demo match."""
    settings = get_settings()

    # Seed admin user
    admin = await db.scalar(select(User).where(User.email == settings.seed_admin_email.lower()))
    if admin is None:
        db.add(
            User(
                email=settings.seed_admin_email.lower(),
                password_hash=hash_password(settings.seed_admin_password),
                name="Krikbuzz Admin",
                role="admin",
                email_verified=True,
                is_active=True,
            )
        )

    # Seed demo fan user
    fan = await db.scalar(select(User).where(User.email == settings.seed_fan_email.lower()))
    if fan is None:
        db.add(
            User(
                email=settings.seed_fan_email.lower(),
                password_hash=hash_password(settings.seed_fan_password),
                name="Demo Fan",
                role="fan",
                email_verified=True,
                is_active=True,
            )
        )

    # Seed always-live demo match
    demo_match = await db.scalar(select(Match).where(Match.slug == "demo-live-t20"))
    if demo_match is None:
        demo_match = Match(
            slug="demo-live-t20",
            title="India vs Australia - Always-Live Demo Match",
            format="T5",
            team_a="India",
            team_b="Australia",
            status="live",
            is_demo=True,
            overs_limit=settings.demo_overs_limit,
            current_innings=1,
            started_at=datetime.now(UTC),
        )
        db.add(demo_match)
        await db.flush()

        db.add(
            Innings(
                match_id=demo_match.id,
                innings_number=1,
                batting_team="India",
                bowling_team="Australia",
                total_runs=11,
                wickets=0,
                legal_balls=3,
                extras_wides=1,
                status="in_progress",
            )
        )

        initial_balls = [
            Ball(
                match_id=demo_match.id,
                innings_number=1,
                seq=1,
                over_number=1,
                ball_in_over=1,
                legal_ball=True,
                striker="R. Sharma",
                non_striker="V. Kohli",
                bowler="M. Starc",
                runs_batter=4,
                extras_runs=0,
                is_wicket=False,
                commentary="Crisp cover drive through the gap for four!",
            ),
            Ball(
                match_id=demo_match.id,
                innings_number=1,
                seq=2,
                over_number=1,
                ball_in_over=2,
                legal_ball=True,
                striker="R. Sharma",
                non_striker="V. Kohli",
                bowler="M. Starc",
                runs_batter=0,
                extras_runs=0,
                is_wicket=False,
                commentary="Good length on off stump, solidly defended.",
            ),
            Ball(
                match_id=demo_match.id,
                innings_number=1,
                seq=3,
                over_number=1,
                ball_in_over=3,
                legal_ball=True,
                striker="R. Sharma",
                non_striker="V. Kohli",
                bowler="M. Starc",
                runs_batter=6,
                extras_runs=0,
                is_wicket=False,
                commentary="Picked up off the pads and launched over square leg for six!",
            ),
            Ball(
                match_id=demo_match.id,
                innings_number=1,
                seq=4,
                over_number=1,
                ball_in_over=3,
                legal_ball=False,
                striker="R. Sharma",
                non_striker="V. Kohli",
                bowler="M. Starc",
                runs_batter=0,
                extras_type="wide",
                extras_runs=1,
                is_wicket=False,
                commentary="Slips down leg side, called wide.",
            ),
        ]
        db.add_all(initial_balls)

    await db.commit()


async def main() -> None:
    async with AsyncSessionLocal() as session:
        await seed_database(session)


if __name__ == "__main__":
    asyncio.run(main())
