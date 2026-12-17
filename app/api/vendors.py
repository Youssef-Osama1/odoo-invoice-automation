from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.schemas.vendor import VendorRead
from app.services.vendors import list_vendors

router = APIRouter(prefix="/vendors", tags=["vendors"])


@router.get("")
def get_vendors(session: DbSession, user: CurrentUser) -> list[VendorRead]:
    return [
        VendorRead(
            id=vendor.id,
            odoo_id=vendor.odoo_id,
            name=vendor.name,
            tax_id=vendor.tax_id,
            iban=vendor.iban,
            match_policy=vendor.match_policy,
            purchase_order_count=count,
            updated_at=vendor.updated_at,
        )
        for vendor, count in list_vendors(session)
    ]
