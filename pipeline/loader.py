"""Reads the inputs (claims, policy) and writes results.csv."""

import csv
import tomllib
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pipeline.models import Claim, Result


@dataclass(frozen=True)
class Policy:
    text: str
    meal: Decimal
    client_meal: Decimal
    accommodation_per_night: Decimal
    equipment_software_services: Decimal


def load_policy(path: Path) -> Policy:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    limits = {
        name: Decimal(str(value)).quantize(Decimal("0.01"))
        for name, value in data["limits"].items()
    }
    return Policy(text=data["policy"]["text"].strip(), **limits)


def load_claims(path: Path) -> list[Claim]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return [
            Claim(
                id=row["id"].strip(),
                employee=row["employee"].strip(),
                submitted_date=row["submitted_date"].strip(),
                amount_eur=_parse_amount(row["amount_eur"]),
                description=row["description"].strip(),
                document=row["document"].strip(),
            )
            for row in csv.DictReader(file)
        ]


def save_results(path: Path, results: list[Result]) -> None:
    """Write a temporary file first, so an interrupted run never leaves half a results file."""
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["id", "category", "amount_eur", "decision", "reasoning"])
        for result in results:
            writer.writerow(
                [
                    result.id,
                    result.category,
                    f"{result.amount_eur:.2f}",
                    result.decision,
                    result.reasoning,
                ]
            )
    temporary.replace(path)


def _parse_amount(value: str) -> Decimal | None:
    try:
        amount = Decimal(value.strip())
    except InvalidOperation:
        return None
    return amount if amount.is_finite() else None
