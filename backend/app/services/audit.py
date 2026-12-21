import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.middleware import get_request_id
from app.models import AuditLog


async def write_audit_log(
    db: AsyncSession,
    *,
    action: str,
    resource_type: str,
    actor_user_id: uuid.UUID | None = None,
    resource_id: str | None = None,
    ip_address: str | None = None,
    metadata: dict | None = None,
) -> AuditLog:
    """Append an immutable audit log entry inside the caller's DB session."""
    entry = AuditLog(
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=ip_address,
        request_id=get_request_id() or None,
        metadata_json=metadata or {},
    )
    db.add(entry)
    return entry
