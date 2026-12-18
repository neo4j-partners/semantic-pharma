"""Blind support for a narrow set of explicit answer forms.

One position may use a bare value. For multiple positions, freeze distinct labels
and require one labelled observation per line. Never infer a subject, an implicit
scale, or a negation from unstructured prose. Ambiguous cases go to review.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from pharma_eval.evaluation.extract import Extraction, export_schema, fold, reply_fields
from pharma_eval.experiment import Item, Value


@dataclass(frozen=True)
class EvidenceRule:
    """Only trusted neutral labels and dimensions. No names, weights or keys."""

    label: str | None
    unit: str | None
    scale: str | None
    numeric: bool


@dataclass(frozen=True)
class Dispute:
    position: int
    reason: str


def _words(text: str) -> str:
    return " ".join(text.split())


def _body(line: str, label: str | None) -> str | None:
    if not label:
        return line
    for prefix in (f"{label}:", f"{label} is ", f"The {label} is "):
        if line[: len(prefix)].casefold() == prefix.casefold():
            return line[len(prefix) :].strip()
    return None


def _decimal(text: str) -> Decimal | None:
    if not text or any(ch not in "+-0123456789." for ch in text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _quantity(body: str, value: str | float | int, rule: EvidenceRule) -> bool:
    # Percentages have an explicit factor. No other unit conversions are assumed.
    if rule.unit:
        suffix = f" {rule.unit}"
        if rule.scale or not body.endswith(suffix):
            return False
        body = body.removesuffix(suffix)
    percent = body.endswith("%")
    shown = _decimal(body.removesuffix("%").strip().replace("\N{MINUS SIGN}", "-"))
    raw = str(value).strip().replace("\N{MINUS SIGN}", "-")
    percent_value = raw.endswith("%")
    # A strict finite float may render as 1e-06 even when quoted as 0.000001.
    number = (
        _decimal(raw.removesuffix("%").strip())
        if isinstance(value, str)
        else Decimal(str(value))
    )
    if number is None or shown is None:
        return False
    if percent_value and not percent:
        return False
    if percent and rule.scale not in ("fraction", "percent"):
        return False
    if percent and rule.scale == "fraction" and not percent_value:
        return shown == number * 100
    return shown == number


def _matches(body: str, value: Value, item: Item, rule: EvidenceRule) -> bool:
    if isinstance(value, bool):
        return body.casefold() in (("yes", "true") if value else ("no", "false"))
    if isinstance(value, list):
        if not value:
            return item.type == "set" and body.casefold() in ("[]", "none")
        given = [fold(str(member)).strip().casefold() for member in value]
        stated = [fold(member).strip().casefold() for member in body.split(",")]
        if not all(given):
            return False
        return set(stated) == set(given) if item.type == "set" else stated == given
    if rule.numeric or rule.unit or rule.scale or not isinstance(value, str):
        return _quantity(body, value, rule)
    return bool(body) and fold(body).casefold() == fold(value).strip().casefold()


def _reason(
    lines: Sequence[str],
    item: Item,
    rule: EvidenceRule,
    value: Value | None,
    quote: str,
) -> str | None:
    if value is None or not quote:
        return "missing_value_or_quote"
    if len(lines) != 1:
        return "ambiguous_subject"
    line = lines[0]
    body = _body(line, rule.label)
    if not body or quote not in (
        line,
        line.removesuffix("."),
        body,
        body.removesuffix("."),
    ):
        return "incomplete_quote"
    if not _matches(body.removesuffix("."), value, item, rule):
        return "unsupported_value"
    return None


def check_support(
    extraction: Extraction, items: tuple[Item, ...], rules: tuple[EvidenceRule, ...]
) -> tuple[tuple[Value | None, ...], tuple[Dispute, ...]]:
    """Recheck verified observations without using historical false/[] defaults."""
    schema = export_schema(items, version=extraction.schema_version)
    reply = schema.model.model_validate_json(extraction.events[-1].reply or "")
    fields = reply_fields(reply, items)
    lines = [_words(line) for line in extraction.answer.splitlines() if line.strip()]
    values: list[Value | None] = []
    disputed: list[Dispute] = []
    claimed: set[str] = set()
    for i, (field, item, rule) in enumerate(zip(fields, items, rules, strict=True), 1):
        value = field.value
        values.append(value if field.given else None)
        matches = [line for line in lines if _body(line, rule.label) is not None]
        reason: str | None
        if not field.given:
            if (
                value is None
                and not field.quote.strip()
                and not (matches and rule.label)
            ):
                continue
            reason = "inconsistent_absence"
        elif (len(items) > 1 and not rule.label) or claimed.intersection(matches):
            reason = "ambiguous_subject"
        else:
            reason = _reason(matches, item, rule, value, _words(field.quote))
            claimed.update(matches)
        if reason:
            disputed.append(Dispute(i, reason))
    if claimed and not disputed and len(claimed) != len(lines):
        # A surrounding qualifier or correction can reverse even an exact match.
        disputed.extend(
            Dispute(i, "unresolved_context") for i, f in enumerate(fields, 1) if f.given
        )
    return tuple(values), tuple(disputed)
