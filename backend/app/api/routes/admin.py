import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, require_roles
from app.core.database import get_db
from app.models import AuditLog, User
from app.schemas.auth import AuditLogOut
from app.services.audit import write_audit_log

router = APIRouter(tags=["admin"])


@router.get("/api/admin/audit-logs", response_model=list[AuditLogOut])
async def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    admin_user: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
) -> list[AuditLogOut]:
    rows = (
        await db.scalars(select(AuditLog).order_by(desc(AuditLog.created_at)).limit(limit))
    ).all()
    return [AuditLogOut.model_validate(row) for row in rows]


@router.post("/api/matches/{match_id}/simulate", status_code=status.HTTP_501_NOT_IMPLEMENTED)
async def simulate_match_event_stub(
    match_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("admin")),
    db: AsyncSession = Depends(get_db),
) -> None:
    """RBAC-enforced placeholder until the Phase 3 match simulator engine is wired."""
    await write_audit_log(
        db,
        action="admin.simulate_requested",
        resource_type="match",
        actor_user_id=admin_user.id,
        resource_id=str(match_id),
        ip_address=get_client_ip(request),
    )
    await db.commit()
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Match simulator engine will be implemented in the next phase",
    )
