"""The policy step: turns the AI's findings into a decision with plain code."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from pipeline.loader import Policy
from pipeline.models import Claim, Decision, DocumentAnalysis, LineItem, Result

PURCHASES = {"equipment", "software", "services"}
CENT = Decimal("0.01")


@dataclass(frozen=True)
class Finding:
    """A policy rule that prevents automatic approval."""

    decision: Decision
    reason: str
    check: str = ""  # what the reviewer should check
    final: bool = False  # goes to manual review whatever else is found


def decide(
    claim: Claim,
    analysis: DocumentAnalysis,
    policy: Policy,
    duplicate_ids: Iterable[str] = (),
    total_printed: bool | None = None,
) -> Result:
    total = money(analysis.total)
    findings = [
        *_document_findings(claim, analysis, total, list(duplicate_ids), total_printed),
        *_item_findings(analysis),
        *_limit_findings(analysis, policy),
        *_purpose_findings(analysis),
    ]
    decision, reasoning = _conclude(findings, analysis)
    return Result(claim.id, main_category(analysis.line_items), total, decision, reasoning)


def money(value: float) -> Decimal:
    return Decimal(str(value)).quantize(CENT)


def main_category(items: list[LineItem]) -> str:
    """The category with the largest total amount."""
    totals = _totals_by_category(items)
    return max(totals, key=lambda category: abs(totals[category])) if totals else "other"


def _document_findings(
    claim: Claim,
    analysis: DocumentAnalysis,
    total: Decimal,
    duplicate_ids: list[str],
    total_printed: bool | None,
) -> list[Finding]:
    findings = []
    if duplicate_ids:
        others = "claim " + ", ".join(duplicate_ids)
        findings.append(
            _review(
                f"the same document ({analysis.vendor}, No. {analysis.document_number}) "
                f"was also submitted in {others}",
                f"which submission is valid and that {others} is not paid as well",
                final=True,
            )
        )
    if analysis.is_credit_note or total < 0:
        findings.append(
            _review(
                f"this is a credit note for {total} EUR",
                "that the original purchase was reimbursed and the refund is settled",
                final=True,
            )
        )
    if analysis.currency.upper() != "EUR":
        findings.append(
            _review(
                f"the document is in {analysis.currency}, not EUR",
                "the exchange rate and the amount in EUR",
                final=True,
            )
        )
    elif claim.amount_eur is None:
        findings.append(_review("the claimed amount is not a number", "the claimed amount"))
    elif claim.amount_eur != total:
        findings.append(
            _reject(
                f"the claimed {claim.amount_eur:.2f} EUR does not match the document ({total} EUR)"
            )
        )

    items_sum = sum((money(item.amount) for item in analysis.line_items), Decimal(0))
    if items_sum != total or total_printed is False:
        findings.append(
            _review(
                f"the total could not be confirmed (read {total}, items add up to {items_sum})",
                "the amounts on the document",
                final=True,
            )
        )
    return findings


def _item_findings(analysis: DocumentAnalysis) -> list[Finding]:
    findings = []
    alcohol = [item.description for item in analysis.line_items if item.is_alcohol]
    if alcohol:
        findings.append(_reject(f"alcohol is not reimbursed ({', '.join(alcohol)})"))
    personal = [
        item.description for item in analysis.line_items if item.is_personal and not item.is_alcohol
    ]
    if personal:
        findings.append(_reject(f"personal expenses are not reimbursed ({', '.join(personal)})"))
    return findings


def _limit_findings(analysis: DocumentAnalysis, policy: Policy) -> list[Finding]:
    """Limits apply per category, so dinner on a hotel invoice counts as a meal."""
    findings = []
    totals = _totals_by_category(analysis.line_items)

    meal = totals["meal"]
    if analysis.is_client_meal and analysis.client_name:
        if meal > policy.client_meal:
            findings.append(
                _reject(
                    f"the client meal costs {meal} EUR, over the {policy.client_meal} EUR limit"
                )
            )
    elif analysis.is_client_meal and policy.meal < meal <= policy.client_meal:
        findings.append(
            _review(
                f"a client meal of {meal} EUR needs the client's name, which is not stated",
                "who the client was",
            )
        )
    elif meal > policy.meal:
        findings.append(_reject(f"the meal costs {meal} EUR, over the {policy.meal} EUR limit"))

    lodging = totals["accommodation"]
    if lodging > 0:
        nights = sum(i.nights for i in analysis.line_items if i.category == "accommodation")
        if nights < 1:
            findings.append(
                _review("the number of nights is not stated", "the price per night of the stay")
            )
        elif lodging / nights > policy.accommodation_per_night:
            findings.append(
                _reject(
                    f"accommodation costs {lodging / nights:.2f} EUR per night, "
                    f"over the {policy.accommodation_per_night} EUR limit"
                )
            )

    purchases = sum((totals[category] for category in PURCHASES), Decimal(0))
    if purchases > policy.equipment_software_services:
        findings.append(
            _review(
                f"equipment, software and services cost {purchases} EUR, "
                f"over the {policy.equipment_software_services} EUR limit for automatic approval",
                "that the purchase is needed and was agreed in advance",
            )
        )

    if totals["other"] > 0:
        findings.append(
            _review(
                "the policy has no rule for some of the items",
                "what exactly was bought and whether it is reimbursable",
            )
        )
    return findings


def _purpose_findings(analysis: DocumentAnalysis) -> list[Finding]:
    reason = _clause(analysis.purpose_reason)
    match analysis.purpose_status:
        case "personal":
            return [_reject(f"the expense is personal: {reason}")]
        case "contradicted":
            return [
                _review(
                    f"the document does not support the description: {reason}",
                    "the business purpose with the employee",
                )
            ]
        case "unclear" if not _is_public_transport(analysis):
            return [
                _review(
                    f"the business purpose is unclear: {reason}",
                    "the purpose of the purchase with the employee",
                )
            ]
    return []


def _conclude(findings: list[Finding], analysis: DocumentAnalysis) -> tuple[Decision, str]:
    """A definite violation is rejected. Missing or doubtful information, and what the
    policy names explicitly, goes to a person."""
    rejections = [f for f in findings if f.decision is Decision.REJECTED]
    reviews = [f for f in findings if f.decision is Decision.MANUAL_REVIEW]

    if any(f.final for f in reviews) or (reviews and not rejections):
        reasons = "; ".join(f.reason for f in [*reviews, *rejections])
        checks = ", and ".join(f.check for f in reviews)
        return Decision.MANUAL_REVIEW, f"{_sentence(reasons)} Reviewer should check {checks}."
    if rejections:
        return Decision.REJECTED, _sentence("; ".join(f.reason for f in rejections))
    return (
        Decision.APPROVED,
        f"{_sentence(_clause(analysis.purpose_reason))} "
        "The amount matches the document and is within policy.",
    )


def _is_public_transport(analysis: DocumentAnalysis) -> bool:
    return bool(analysis.line_items) and all(
        item.transport_type == "public" for item in analysis.line_items
    )


def _totals_by_category(items: list[LineItem]) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for item in items:
        totals[item.category] += money(item.amount)
    return totals


def _review(reason: str, check: str, final: bool = False) -> Finding:
    return Finding(Decision.MANUAL_REVIEW, reason, check, final)


def _reject(reason: str) -> Finding:
    return Finding(Decision.REJECTED, reason)


def _clause(text: str) -> str:
    return " ".join(text.split()).rstrip(".")


def _sentence(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}."
