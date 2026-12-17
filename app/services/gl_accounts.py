from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GlAccount, Invoice, User
from app.models.enums import AuditEvent
from app.services.audit import record_event
from app.services.corrections import REVIEWABLE_STATUSES, NotReviewable


class UnknownGlAccount(Exception):
    pass


def list_gl_accounts(session: Session) -> list[GlAccount]:
    return list(session.scalars(select(GlAccount).order_by(GlAccount.code)))


def account_code(account: GlAccount | None) -> str | None:
    return account.code if account is not None else None


def set_gl_account(
    session: Session, invoice: Invoice, gl_account_id: int | None, user: User
) -> bool:
    if invoice.status not in REVIEWABLE_STATUSES:
        raise NotReviewable(
            f"The expense account of an invoice in status {invoice.status.value} cannot change"
        )
    account = None
    if gl_account_id is not None:
        account = session.get(GlAccount, gl_account_id)
        if account is None:
            raise UnknownGlAccount(f"GL account {gl_account_id} does not exist")
    if invoice.gl_account_id == gl_account_id:
        return False
    old = account_code(invoice.gl_account)
    invoice.gl_account = account
    record_event(
        session, invoice.id, AuditEvent.GL_ACCOUNT_SET, user, old=old, new=account_code(account)
    )
    return True
