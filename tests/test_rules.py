from decimal import Decimal
from pathlib import Path

import pytest

from pipeline.loader import load_policy
from pipeline.models import Claim, DocumentAnalysis, LineItem
from pipeline.rules import decide

POLICY = load_policy(Path(__file__).parent.parent / "policy.toml")


def item(amount, category, **overrides):
    values = {
        "description": f"{category} item",
        "is_alcohol": False,
        "is_personal": False,
        "transport_type": "none",
        "nights": 0,
    }
    return LineItem(amount=amount, category=category, **(values | overrides))


def decide_for(*items, claimed=None, duplicate_ids=(), total_printed=True, **overrides):
    total = round(sum(i.amount for i in items), 2)
    values = {
        "vendor": "Vendor",
        "document_number": "1/2026",
        "is_credit_note": False,
        "currency": "EUR",
        "total": total,
        "is_client_meal": False,
        "client_name": "",
        "purpose_analysis": "",
        "purpose_status": "clear",
        "purpose_reason": "Ordinary work expense.",
    }
    analysis = DocumentAnalysis(line_items=list(items), **(values | overrides))
    amount = Decimal(str(total if claimed is None else claimed))
    claim = Claim("1", "Ana", "2026-12-01", amount, "description", "a.pdf")
    return decide(claim, analysis, POLICY, duplicate_ids, total_printed)


CLIENT = {"is_client_meal": True, "client_name": "Beta Ltd"}


@pytest.mark.parametrize(
    ("items", "overrides", "expected"),
    [
        ([item(30, "meal")], {}, "APPROVED"),
        ([item(30.01, "meal")], {}, "REJECTED"),
        ([item(80, "meal")], CLIENT, "APPROVED"),
        ([item(80.01, "meal")], CLIENT, "REJECTED"),
        ([item(60, "meal")], {"is_client_meal": True}, "MANUAL_REVIEW"),
        ([item(240, "accommodation", nights=2)], {}, "APPROVED"),
        ([item(241, "accommodation", nights=2)], {}, "REJECTED"),
        ([item(100, "accommodation")], {}, "MANUAL_REVIEW"),
        ([item(200, "equipment")], {}, "APPROVED"),
        ([item(200.01, "software")], {}, "MANUAL_REVIEW"),
        ([item(150, "equipment"), item(60, "services")], {}, "MANUAL_REVIEW"),
        ([item(20, "other")], {}, "MANUAL_REVIEW"),
    ],
)
def test_limits(items, overrides, expected):
    assert decide_for(*items, **overrides).decision == expected


def test_limits_apply_per_category_on_a_mixed_document():
    room = item(110, "accommodation", nights=1)
    parking = item(10, "transport", transport_type="other")
    result = decide_for(room, item(20, "meal"), parking)
    assert (result.category, result.decision) == ("accommodation", "APPROVED")
    assert decide_for(room, item(31, "meal"), parking).decision == "REJECTED"


def test_alcohol_and_personal_items_are_rejected():
    assert decide_for(item(5, "meal", is_alcohol=True)).decision == "REJECTED"
    assert decide_for(item(5, "equipment", is_personal=True)).decision == "REJECTED"


@pytest.mark.parametrize(
    ("status", "transport_type", "expected"),
    [
        ("clear", "taxi", "APPROVED"),
        ("unclear", "taxi", "MANUAL_REVIEW"),
        ("contradicted", "taxi", "MANUAL_REVIEW"),
        ("personal", "taxi", "REJECTED"),
        ("unclear", "public", "APPROVED"),
    ],
)
def test_business_purpose(status, transport_type, expected):
    ride = item(12, "transport", transport_type=transport_type)
    assert decide_for(ride, purpose_status=status).decision == expected


def test_amount_mismatch_is_rejected_and_document_amount_reported():
    result = decide_for(item(10, "transport", transport_type="public"), claimed=30)
    assert (result.decision, result.amount_eur) == ("REJECTED", Decimal("10.00"))


def test_duplicate_and_credit_note_go_to_review_even_with_a_violation():
    beer = item(5, "meal", is_alcohol=True)
    result = decide_for(beer, duplicate_ids=["7"])
    assert result.decision == "MANUAL_REVIEW"
    assert "claim 7" in result.reasoning
    assert decide_for(item(-20, "equipment")).decision == "MANUAL_REVIEW"


def test_unconfirmed_total_goes_to_review():
    assert decide_for(item(10, "meal"), total=12, claimed=12).decision == "MANUAL_REVIEW"
    assert decide_for(item(10, "meal"), total_printed=False).decision == "MANUAL_REVIEW"


def test_foreign_currency_goes_to_review():
    assert decide_for(item(10, "meal"), currency="RSD").decision == "MANUAL_REVIEW"
