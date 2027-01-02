from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from ldi.taxonomy import Taxonomy  # noqa: F401


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    document_id: str
    sha256: str
    generation: int
    page: int = Field(ge=1)
    element: str
    text: str
    engine: str | None = None
    bbox: dict | None = None
    table: dict | None = None


class Extraction(BaseModel):
    schema_version: int = 1
    sources: list[Source]
    markdown: str
    docling: dict
    views: dict[str, str] = Field(default_factory=dict)


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    title: str | None = Field(default=None, max_length=300)
    type: str = "unclassified"
    classification_domain: str = "UNASSIGNED"
    organisation: str | None = None
    project: str | None = None
    property: str | None = None
    subjects: list[str] = Field(default_factory=list, max_length=5)
    sender_name: str | None = Field(default=None, max_length=300)
    recipient_name: str | None = Field(default=None, max_length=300)
    correspondent: str | None = None
    document_date: date | None = None
    received_date: date | None = None
    due_date: date | None = None
    language: str | None = None
    domain: str = "unclassified"
    tags: list[str] = Field(default_factory=list)
    summary: str | None = Field(default=None, max_length=3000)
    amount: Decimal | None = None
    net: Decimal | None = None
    tax: Decimal | None = None
    additional_expenses: Decimal | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    invoice_number: str | None = None
    customer_number: str | None = None
    order_number: str | None = None
    delivery_date: date | None = None
    contract_reference: str | None = None
    contract_start: date | None = None
    contract_end: date | None = None
    notice_period: str | None = Field(default=None, max_length=500)
    renewal_terms: str | None = Field(default=None, max_length=1000)
    payment_interval: str | None = Field(default=None, max_length=200)
    contract_parties: str | None = Field(default=None, max_length=1000)
    evidence: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def amounts(self):
        amounts = [
            v for v in (self.amount, self.net, self.tax, self.additional_expenses) if v is not None
        ]
        if any(not v.is_finite() for v in amounts):
            raise ValueError("Betrag nicht endlich")
        if amounts and not self.currency:
            raise PydanticCustomError("missing_currency", "Währung fehlt")
        if self.amount is not None and self.net is not None and self.tax is not None:
            if abs(
                self.amount - self.net - self.tax - (self.additional_expenses or Decimal("0"))
            ) > Decimal("0.01"):
                raise PydanticCustomError(
                    "inconsistent_amounts",
                    "Gesamtbetrag muss Netto plus Steuer plus zusätzliche Auslagen entsprechen",
                )
        return self


class Claim(BaseModel):
    """Small provider schema; domain types are validated after decoding claims."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    field: Literal[
        "title",
        "type",
        "correspondent",
        "document_date",
        "received_date",
        "due_date",
        "language",
        "domain",
        "classification_domain",
        "organisation",
        "project",
        "property",
        "subject",
        "sender_name",
        "recipient_name",
        "customer_number",
        "order_number",
        "delivery_date",
        "contract_start",
        "contract_end",
        "notice_period",
        "renewal_terms",
        "payment_interval",
        "contract_parties",
        "tag",
        "summary",
        "amount",
        "net",
        "tax",
        "additional_expenses",
        "currency",
        "invoice_number",
        "contract_reference",
    ]
    value: str = Field(min_length=1, max_length=3000)
    source_ids: list[str] = Field(min_length=1, max_length=20)


class ClaimDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    claims: list[Claim] = Field(max_length=40)
