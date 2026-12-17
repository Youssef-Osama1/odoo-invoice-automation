from dataclasses import dataclass
from decimal import Decimal

from app.core.config import Settings
from app.models.enums import ExceptionType


@dataclass(frozen=True)
class Finding:
    type: ExceptionType
    details: str
    line_position: int | None = None


@dataclass(frozen=True)
class Tolerances:
    price_percent: Decimal
    amount: Decimal

    @classmethod
    def from_settings(cls, settings: Settings) -> "Tolerances":
        return cls(price_percent=settings.price_tolerance_percent, amount=settings.amount_tolerance)
