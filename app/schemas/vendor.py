from datetime import datetime

from pydantic import BaseModel

from app.models.enums import MatchPolicy


class VendorRead(BaseModel):
    id: int
    odoo_id: int
    name: str
    tax_id: str | None
    iban: str | None
    match_policy: MatchPolicy
    purchase_order_count: int
    updated_at: datetime
