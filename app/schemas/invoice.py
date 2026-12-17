from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import InvoiceSource, InvoiceStatus


class InvoiceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: InvoiceSource
    status: InvoiceStatus
    original_filename: str
    file_hash: str
    sender_email: str | None
    created_at: datetime
