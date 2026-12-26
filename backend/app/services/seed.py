import asyncio
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.core.security import hash_password
from app.models import Innings, Match, User


async def seed_database(db: AsyncSession) -> None:
    """Idempotently seed demo admin, demo fan, and the 2023 CWC Final live match."""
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

    # Seed 2023 ICC Cricket World Cup Final with slug "demo"
    cwc_match = await db.scalar(
        select(Match).where(Match.slug.in_(["demo", "cwc-2023-final"]))
    )
    if cwc_match is not None:
        if cwc_match.slug != "demo":
            cwc_match.slug = "demo"
    else:
        cwc_match = Match(
            slug="demo",
            title="ICC Cricket World Cup 2023 Final — India vs Australia",
            format="ODI",
            team_a="India",
            team_b="Australia",
            status="live",
            is_demo=True,
            overs_limit=settings.demo_overs_limit,
            current_innings=1,
            started_at=datetime.now(UTC),
        )
        db.add(cwc_match)
        await db.flush()

        db.add(
            Innings(
                match_id=cwc_match.id,
                innings_number=1,
                batting_team="India",
                bowling_team="Australia",
                total_runs=0,
                wickets=0,
                legal_balls=0,
                status="in_progress",
            )
        )

    await db.commit()


async def main() -> None:
    async with AsyncSessionLocal() as session:
        await seed_database(session)


if __name__ == "__main__":
    asyncio.run(main())
