from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

CLEAN = "pending_approval"
TEXT_FIELDS = {"vendor_name"}
NUMBER_FIELDS = {"subtotal", "tax_amount", "total", "quantity", "unit_price", "line_total"}
LINE_FIELDS = ("description", "quantity", "unit_price", "line_total")


def number(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def loose_text(value: Any) -> str:
    return " ".join(str(value).split()).casefold()


def same_value(name: str, expected: Any, actual: Any) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    if name in NUMBER_FIELDS:
        return number(expected) == number(actual)
    if name in TEXT_FIELDS or name == "description":
        return loose_text(expected) == loose_text(actual)
    return str(expected).strip() == str(actual).strip()


def same_lines(expected: list[dict], actual: list[dict]) -> bool:
    if len(expected) != len(actual):
        return False
    return all(
        same_value(name, want.get(name), got.get(name))
        for want, got in zip(expected, actual, strict=True)
        for name in LINE_FIELDS
    )


@dataclass(frozen=True)
class CaseScore:
    id: str
    scenario: str
    group: str
    scanned: bool
    field_hits: dict[str, bool]
    lines_correct: bool
    expected_status: str
    actual_status: str
    expected_exceptions: tuple[str, ...]
    actual_exceptions: tuple[str, ...]
    error: str | None = None

    @property
    def has_fields(self) -> bool:
        return bool(self.field_hits)

    @property
    def invoice_correct(self) -> bool:
        return self.has_fields and all(self.field_hits.values()) and self.lines_correct

    @property
    def decision_correct(self) -> bool:
        return self.expected_status == self.actual_status and set(self.expected_exceptions) == set(
            self.actual_exceptions
        )

    @property
    def bad_auto_approved(self) -> bool:
        return self.expected_status != CLEAN and self.actual_status == CLEAN


def score_case(entry: dict, result: dict) -> CaseScore:
    expected = entry["expected"]
    fields = result.get("fields") or {}
    return CaseScore(
        id=entry["id"],
        scenario=entry["scenario"],
        group=entry["group"],
        scanned=entry["scanned"],
        field_hits={
            name: same_value(name, want, fields.get(name))
            for name, want in expected["fields"].items()
        },
        lines_correct=same_lines(expected["lines"], result.get("lines") or []),
        expected_status=expected["status"],
        actual_status=result.get("status") or "error",
        expected_exceptions=tuple(expected["exceptions"]),
        actual_exceptions=tuple(result.get("exceptions") or ()),
        error=result.get("error"),
    )


def share(hits: int, total: int) -> float | None:
    return round(hits / total, 4) if total else None


@dataclass(frozen=True)
class Summary:
    cases: int
    field_accuracy: float | None
    invoice_accuracy: float | None
    line_accuracy: float | None
    decision_accuracy: float | None
    touchless_rate: float | None
    clean_touchless_rate: float | None
    bad_auto_approved: list[str]
    errors: list[str]
    by_field: dict[str, float | None] = field(default_factory=dict)


def summarize(scores: list[CaseScore]) -> Summary:
    readable = [score for score in scores if score.has_fields]
    field_hits = [hit for score in readable for hit in score.field_hits.values()]
    names = sorted({name for score in readable for name in score.field_hits})
    clean = [score for score in scores if score.expected_status == CLEAN]
    return Summary(
        cases=len(scores),
        field_accuracy=share(sum(field_hits), len(field_hits)),
        invoice_accuracy=share(sum(score.invoice_correct for score in readable), len(readable)),
        line_accuracy=share(sum(score.lines_correct for score in readable), len(readable)),
        decision_accuracy=share(sum(score.decision_correct for score in scores), len(scores)),
        touchless_rate=share(sum(score.actual_status == CLEAN for score in scores), len(scores)),
        clean_touchless_rate=share(
            sum(score.actual_status == CLEAN for score in clean), len(clean)
        ),
        bad_auto_approved=[score.id for score in scores if score.bad_auto_approved],
        errors=[score.id for score in scores if score.error],
        by_field={
            name: share(
                sum(score.field_hits[name] for score in readable if name in score.field_hits),
                sum(name in score.field_hits for score in readable),
            )
            for name in names
        },
    )


def summarize_groups(scores: list[CaseScore]) -> dict[str, Summary]:
    groups = {"all": scores}
    for group in sorted({score.group for score in scores}):
        groups[group] = [score for score in scores if score.group == group]
    groups["scanned"] = [score for score in scores if score.scanned]
    return {name: summarize(members) for name, members in groups.items() if members}
