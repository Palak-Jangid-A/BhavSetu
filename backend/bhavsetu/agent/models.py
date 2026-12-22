"""Domain models. A case is checkpointed as JSON after every step, so it survives
restarts and can resume mid-negotiation."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Lang = Literal["en", "kn", "hi", "ta", "te"]


class Contact(BaseModel):
    id: str
    role: Literal["owner", "supplier", "buyer"]
    name: str
    phone: str = ""
    lang: str = "en"
    channel: Literal["sim", "whatsapp", "telegram"] = "sim"
    profile: dict = Field(default_factory=dict)


class Button(BaseModel):
    id: str
    title: str


class OutMessage(BaseModel):
    contact_id: str
    text: str
    en: str | None = None                  # English gloss shown under non-English text
    kind: Literal["text", "buttons", "po", "quote", "summary"] = "text"
    buttons: list[Button] = Field(default_factory=list)
    payload: dict = Field(default_factory=dict)
    case_id: str | None = None


# ---------- extraction results (from the LLM or the offline parser) ----------

class OwnerIntent(BaseModel):
    intent: Literal["purchase", "enquiry", "approve", "reject", "change", "price", "override",
                    "status", "stop", "resume", "received", "help", "unknown"] = "unknown"
    material: str | None = None            # catalog key, e.g. "ms_sheet"
    thickness_mm: float | None = None
    quantity: float | None = None
    unit: str | None = None                 # "t" | "kg" | "pcs"
    order_ref: str | None = None            # customer or order the material is for
    # buyer enquiry fields
    buyer: str | None = None
    part: str | None = None
    pieces: int | None = None
    kg_per_piece: float | None = None
    finish: str | None = None
    need_by: date | None = None
    target_price: float | None = None
    price: float | None = None              # "send at 170"
    reason: str | None = None               # override reason
    confidence: float = 0.9


class SupplierReply(BaseModel):
    kind: Literal["quote", "accept", "decline", "counter", "confirm_yes", "confirm_no",
                  "date_ok", "date_no", "po_ack", "dispatched", "delivered", "other"] = "other"
    rate: float | None = None               # per tonne after normalisation
    gst_included: bool | None = None
    freight: float | None = None
    freight_free: bool = False
    ex_works: bool = False
    loading: float | None = None
    credit_days: int | None = None
    delivery_date: date | None = None
    dispatch_date: date | None = None
    date_answer: Literal["ok", "no"] | None = None   # reply to "can you deliver by …?"
    confidence: float = 0.9                  # lowest confidence across the critical fields
    note: str | None = None


# ---------- purchase case ----------

class Quote(BaseModel):
    rate: float
    first_rate: float
    gst_included: bool = False
    freight: float = 0.0
    loading: float = 0.0
    credit_days: int = 0
    promised: date
    estimated_fields: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    source: str = "text"                    # text | voice | image


class RfqLine(BaseModel):
    supplier_id: str
    status: Literal["invited", "reminded", "confirming", "quoted", "negotiating", "declined",
                    "no_response", "awarded", "not_selected"] = "invited"
    invited_at: datetime
    reminded_at: datetime | None = None
    last_sent_at: datetime | None = None
    quote: Quote | None = None
    pending: dict | None = None             # what we are waiting for: confirm / counter / date
    rounds: int = 0
    raw_replies: list[str] = Field(default_factory=list)
    scored: bool = False                    # counted once toward the supplier's response record


class PurchaseOrder(BaseModel):
    number: str
    supplier_id: str
    quantity: float
    unit: str
    rate: float
    landed_total: float
    promised: date
    issued_at: datetime
    approved_by: str
    dispatch_status: Literal["awaiting", "acknowledged", "dispatched", "delivered", "received"] = "awaiting"
    dispatch_pinged: bool = False
    owner_alerted: bool = False
    delivered_on: date | None = None
    docs_ok: bool = False                   # GST invoice, e-way bill and test certificate came with the goods
    inspection: dict | None = None          # owner's check at the gate: accepted, rejected kg, short
    payment: dict | None = None             # terms, method, payee, amount, status, UTR
    score_before: float | None = None       # supplier score when the PO went out


class PurchaseCase(BaseModel):
    id: str
    kind: Literal["purchase"] = "purchase"
    state: Literal["collecting", "negotiating", "awaiting_approval", "awaiting_dispatch",
                   "awaiting_inspection", "awaiting_payment", "closed", "rejected"] = "collecting"
    created_at: datetime
    owner_text: str
    material: str
    material_label: str
    quantity: float
    unit: str = "t"
    order: dict = Field(default_factory=dict)       # ref, customer, due, production_days, buffer_days, cost_per_day
    need_by: date
    policy: dict = Field(default_factory=dict)      # ceiling_rate, target_rate, max_rounds
    plan: list[str] = Field(default_factory=list)
    lines: dict[str, RfqLine] = Field(default_factory=dict)
    ranking: dict | None = None
    recommended_id: str | None = None
    negotiation_started_at: datetime | None = None
    po: PurchaseOrder | None = None
    frozen: bool = False
    saved_vs_first_quote: float = 0.0


# ---------- quote case (Lagat) ----------

class QuoteCase(BaseModel):
    id: str
    kind: Literal["quote"] = "quote"
    state: Literal["awaiting_approval", "blocked", "sent", "won", "cancelled"] = "awaiting_approval"
    created_at: datetime
    buyer_id: str
    enquiry_text: str
    part: str
    pieces: int
    kg_per_piece: float
    finish: str | None = None
    material: str
    material_rate_per_kg: float
    material_rate_source: str
    job: dict = Field(default_factory=dict)          # JobSpec fields
    cost: dict = Field(default_factory=dict)         # CostBuildUp.as_dict()
    proposed_price: float
    price: float                                     # price the owner wants to send
    buyer_target_price: float | None = None
    verdict: dict | None = None
    delivery_date: date
    override_reason: str | None = None
    frozen: bool = False
    loss_avoided: float = 0.0                        # loss at the price Loss Guard blocked, if a safe price went out
    receivable: dict | None = None                   # advance and balance: amounts, due dates, reminders, UTRs


class TraceEvent(BaseModel):
    id: int | None = None
    ts: datetime
    case_id: str | None
    agent: str                                         # Munim, Kharid, Lagat, Engines, LLM, Guard, Channel
    action: str
    detail: str
    kind: Literal["plan", "tool", "llm", "engine", "recovery", "approval", "guard", "message", "info"] = "info"
    data: dict = Field(default_factory=dict)
