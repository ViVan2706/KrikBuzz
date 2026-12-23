from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.models import AuditLog, User
from app.schemas.auth import AuditLogOut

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
