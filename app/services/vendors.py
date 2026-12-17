from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import PurchaseOrder, Vendor


def list_vendors(session: Session) -> list[tuple[Vendor, int]]:
    order_count = (
        select(func.count(PurchaseOrder.id))
        .where(PurchaseOrder.vendor_id == Vendor.id)
        .correlate(Vendor)
        .scalar_subquery()
    )
    statement = select(Vendor, order_count).order_by(Vendor.name)
    return [(vendor, count) for vendor, count in session.execute(statement)]
