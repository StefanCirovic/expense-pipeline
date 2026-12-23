"""Data structures shared by the pipeline steps."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Decision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    MANUAL_REVIEW = "MANUAL_REVIEW"


Category = Literal[
    "meal", "transport", "accommodation", "equipment", "software", "services", "other"
]


@dataclass(frozen=True)
class Claim:
    id: str
    employee: str
    submitted_date: str
    amount_eur: Decimal | None  # None when the value in the CSV is not a number
    description: str
    document: str


@dataclass(frozen=True)
class Result:
    id: str
    category: str
    amount_eur: Decimal
    decision: Decision
    reasoning: str


# The models below are the JSON schema the AI must answer with. The field
# descriptions are part of the prompt.


class LineItem(BaseModel):
    description: str
    amount: float = Field(description="Line total (quantity x price), negative for refunds.")
    category: Category
    is_alcohol: bool
    is_personal: bool = Field(
        description="True if the item itself is for leisure or private life (such as games, toys, "
        "gifts, clothing or cosmetics), whatever the claim says it is."
    )
    transport_type: Literal["public", "taxi", "other", "none"] = Field(
        description="'none' unless the category is transport."
    )
    nights: int = Field(description="Accommodation only: nights paid by this line, otherwise 0.")


class DocumentAnalysis(BaseModel):
    vendor: str
    document_number: str = Field(description="Number printed on the document, empty if missing.")
    is_credit_note: bool
    currency: str = Field(description="ISO code, for example EUR.")
    total: float = Field(description="Final total printed on the document.")
    line_items: list[LineItem]
    is_client_meal: bool = Field(description="True if the claim is for a meal with a client.")
    client_name: str = Field(description="Client named in the claim, empty if none is named.")
    purpose_analysis: str = Field(
        description="Compare the claim description with the document (items, vendor, place, "
        "date, time) and weigh whether the business purpose holds."
    )
    purpose_status: Literal["clear", "unclear", "contradicted", "personal"]
    purpose_reason: str = Field(
        description="Conclusion for the manager: one plain English clause of at most 20 words, "
        "naming the concrete evidence."
    )
