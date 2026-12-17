from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, User
from app.models.enums import AuditEvent


def record_event(
    session: Session,
    invoice_id: int,
    event: AuditEvent,
    user: User | None = None,
    **data: Any,
) -> AuditLog:
    entry = AuditLog(
        invoice_id=invoice_id,
        event=event,
        user_id=user.id if user is not None else None,
        data=to_jsonable_python(data),
    )
    session.add(entry)
    session.flush()
    return entry


def invoice_events(session: Session, invoice_id: int) -> list[AuditLog]:
    statement = select(AuditLog).where(AuditLog.invoice_id == invoice_id).order_by(AuditLog.id)
    return list(session.scalars(statement))
