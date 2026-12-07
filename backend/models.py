"""The shapes the API takes and returns."""

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["waiting", "in_progress", "waiting_for_signoff", "decided"]
DecisionKind = Literal["approve", "decline", "refer"]
StepKind = Literal["message", "tool_call", "tool_result", "reading", "error"]
TodoStatus = Literal["todo", "in_progress", "done", "left_for_handler"]


class Health(BaseModel):
    status: str


class ClaimItem(BaseModel):
    description: str
    category: str
    amount: float


class ClaimDocument(BaseModel):
    name: str
    type: str
    content: str


class ClaimSummary(BaseModel):
    claim_id: str
    claim_type: str
    summary: str
    amount_claimed: float
    status: Status
    decision: DecisionKind | None
    payout: float | None
    attempts: int


class Decision(BaseModel):
    decision: DecisionKind
    payout: float
    reason: str
    policy_section: str
    decided_at: str


class SignOff(BaseModel):
    handler_id: str
    handler_name: str
    signed_off_at: str


class Payment(BaseModel):
    amount: float
    paid_at: str


class Claim(BaseModel):
    claim_id: str
    policy_id: str
    customer_id: str
    claim_type: str
    submitted_on: str
    incident_date: str
    incident_location: str
    summary: str
    story: str
    items: list[ClaimItem]
    amount_claimed: float
    documents: list[ClaimDocument]
    status: Status
    attempts: int
    decision: Decision | None
    sign_off: SignOff | None
    payment: Payment | None


class Plan(BaseModel):
    plan: str
    name: str
    trip_cancellation_max: float
    trip_delay_waiting_hours: int
    trip_delay_max: float
    baggage_delay_waiting_hours: int
    baggage_delay_max: float
    baggage_max: float
    per_item_limit: float
    passport_max: float
    emergency_medical_max: float
    deductible: float
    deductible_applies_to: list[str]


class AddOn(BaseModel):
    add_on: str
    name: str
    effect: str
    electronics_per_item_limit: float | None = None


class Trip(BaseModel):
    destination: str
    departs_on: str
    returns_on: str
    trip_cost: float


class Policy(BaseModel):
    policy_id: str
    customer_id: str
    plan: Plan
    add_ons: list[AddOn]
    purchased_on: str
    sold_through: str
    trip: Trip
    travelers: list[str]
    status: str


class PreviousClaim(BaseModel):
    claim_id: str
    filed_on: str
    incident_date: str
    claim_type: str
    summary: str
    outcome: str
    amount_paid: float


class CustomerHistory(BaseModel):
    customer_id: str
    name: str
    previous_claims: list[PreviousClaim]


class Handler(BaseModel):
    handler_id: str
    name: str
    role: str


class Step(BaseModel):
    step_id: int
    claim_id: str
    kind: StepKind
    text: str
    created_at: str


class NewStep(BaseModel):
    kind: StepKind
    text: str


class NewDecision(BaseModel):
    decision: DecisionKind
    payout: float
    reason: str
    policy_section: str


class NewPayment(BaseModel):
    amount: float


class NewSignOff(BaseModel):
    handler_id: str


class NewStart(BaseModel):
    run_id: str


class NewFailure(BaseModel):
    error: str


class NewRun(BaseModel):
    cap: int = Field(ge=1)


class Todo(BaseModel):
    content: str
    status: TodoStatus


class NewTodos(BaseModel):
    todos: list[Todo]


class NewSummary(BaseModel):
    summary: str


class Run(BaseModel):
    run_id: str
    cap: int
    started_at: str
    finished_at: str | None
    claims_started: int
    todos: list[Todo]
    still_to_work: list[str]
    summary: str | None


class Instructions(BaseModel):
    queue: str
    claim: str


class Document(BaseModel):
    document: str
    title: str


class Section(BaseModel):
    number: int
    title: str


class SectionText(BaseModel):
    document: str
    number: int
    title: str
    text: str
