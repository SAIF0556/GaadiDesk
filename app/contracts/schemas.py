"""FROZEN CONTRACTS (wave 0). Pydantic v2 models shared by every package.
Change only through the lead. Everything cross-package is typed here."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Lang(str, Enum):
    en = "en"
    hi_latn = "hi-Latn"
    hi_deva = "hi-Deva"
    mixed = "mixed"
    other = "other"


class Kind(str, Enum):  # mirrors simulator `expect.kind`
    bug = "bug"
    flow_confusion = "flow_confusion"
    unclear = "unclear"
    other = "other"


class Action(str, Enum):  # mirrors simulator `expect.action`
    reply_sop = "reply_sop"
    raise_ticket = "raise_ticket"
    ask_clarification = "ask_clarification"
    hold_for_approval = "hold_for_approval"
    ignore = "ignore"


class RiskTier(str, Enum):
    auto = "auto"
    notify = "notify"
    approve = "approve"
    block = "block"


class MsgType(str, Enum):
    text = "text"
    image = "image"
    document = "document"
    audio = "audio"
    video = "video"
    sticker = "sticker"
    reaction = "reaction"
    edit = "edit"
    unsupported = "unsupported"


MONEY_ACTIONS = {"approve_maintenance_invoice", "reimburse_expense", "waive_penalty", "adjust_payout", "refund_deposit"}
PORTAL_WRITE_ACTIONS = {"reassign_vehicle", "deactivate_vehicle", "deactivate_driver"}
ARMS = ("full", "no_rerank", "no_decide", "no_ocr_fix", "no_portal_rules", "decide_on_gloss")


# ---------------------------------------------------------------- channel ---------------------------

class MediaAsset(BaseModel):
    asset_id: str
    provider_media_id: str | None = None
    mime_type: str
    sha256: str | None = None
    filename: str | None = None
    caption: str | None = None
    is_voice: bool = False
    local_path: str | None = None  # data/media/<asset_id>.<ext>, TTL-purged
    size_bytes: int | None = None
    derived_text: str | None = None  # OCR / PDF markdown / transcript
    derived_by: str | None = None  # model id that produced derived_text
    derive_status: Literal["pending", "ok", "empty", "failed"] = "pending"


class ChatRef(BaseModel):
    chat_id: str
    chat_type: Literal["group", "direct"] = "group"
    phone_number_id: str = "SIM_PHONE_ID"


class InboundMessage(BaseModel):
    provider: Literal["meta_cloud", "simulator", "waha"] = "simulator"
    wamid: str
    chat_id: str  # group_id or sender id for 1:1
    chat_type: Literal["group", "direct"] = "group"
    sender_id: str  # BSUID (from_user_id) preferred, else phone
    sender_phone: str | None = None
    sender_name: str | None = None
    sender_role: Literal["field_agent", "approver", "bot", "unknown"] = "unknown"
    ts: datetime  # webhook timestamp, IST
    type: MsgType
    text: str | None = None
    media: MediaAsset | None = None
    reply_to_wamid: str | None = None  # context.id
    reaction_emoji: str | None = None
    edit_of_wamid: str | None = None
    phone_number_id: str = "SIM_PHONE_ID"
    raw: dict = Field(default_factory=dict, exclude=True)


class StatusEvent(BaseModel):
    status_id: str
    status: str  # sent | delivered | read | failed
    recipient_id: str | None = None
    ts: datetime | None = None


InboundEvent = InboundMessage | StatusEvent


class TextBlock(BaseModel):
    """One piece of text the pipeline reasons over, tagged with where it came from."""

    block_id: str
    wamid: str
    source: Literal["text", "caption", "ocr", "pdf", "asr"]
    text: str
    derived_by: str | None = None


# ---------------------------------------------------------------- extraction / matching --------------

class Span(BaseModel):
    block_id: str
    start: int
    end: int
    text: str


class ExtractedEntity(BaseModel):
    label: Literal["vehicle_reg", "driver_partner_id", "driver_name", "error_code", "error_message",
                   "portal_screen", "amount_inr", "other"]
    raw: str
    normalised: str | None = None  # e.g. MH01EW6115
    score: float  # model or regex confidence 0..1
    source: Literal["regex", "sie.gliner2", "llm", "user_reply"]
    origin_format: Literal["text", "caption", "ocr", "pdf", "asr"]
    span: Span | None = None


class Candidate(BaseModel):
    id: str
    display: str
    confidence: float
    reasons: list[str] = Field(default_factory=list)


class MatchResult(BaseModel):
    entity_label: str
    query: str
    status: Literal["matched", "ambiguous", "no_match"]
    best: Candidate | None = None
    alternatives: list[Candidate] = Field(default_factory=list)
    method: Literal["exact", "weighted_edit", "suffix", "sie_embed_rerank", "user_confirmed"]
    thresholds: dict[str, float] = Field(default_factory=dict)  # what was applied, for the explanation


class VehicleRec(BaseModel):
    """Catalogue row returned by GET /portal/vehicles/catalogue."""

    reg_canonical: str
    reg_display: str
    state: str
    rto: int
    series: str
    num: int
    status: str


class ErrorCodeRec(BaseModel):
    code: str
    title: str
    module: str
    kind_hint: Literal["bug", "user_error", "ambiguous"]
    sop: str | None = None
    portal_check: str | None = None
    note: str | None = None


# ---------------------------------------------------------------- classification / SOP ---------------

class Classification(BaseModel):
    kind: Kind
    kind_probs: dict[str, float]
    kind_margin: float
    module: str
    module_probs: dict[str, float]
    module_margin: float
    urgency: float | None = None
    instructs_bot: float | None = None  # shield P(yes)
    model: str = "fastino/GLiNER2.5-Decide"
    overridden_by_rule: str | None = None  # e.g. R05_KNOWN_USER_ERROR


class SOPHit(BaseModel):
    chunk_id: str
    sop_id: str
    title: str
    section: str
    dense: float
    sparse: float
    rerank: float | None = None
    rank: int
    text: str = ""


class SOPAnswer(BaseModel):
    answerable: bool
    hits: list[SOPHit] = Field(default_factory=list)
    cited_chunk_ids: list[str] = Field(default_factory=list)
    reply_text: str | None = None
    degraded: bool = False


# ---------------------------------------------------------------- tickets / approvals -----------------

class Ticket(BaseModel):
    ticket_id: str | None = None  # set by ticketing
    pod: str
    module: str
    title: str
    summary_masked: str
    severity: Literal["low", "normal", "high", "urgent"] = "normal"
    dedupe_key: str
    entity_refs: list[str] = Field(default_factory=list)
    error_code: str | None = None
    evidence: list[dict] = Field(default_factory=list)  # {kind, url, wamid, masked_excerpt}
    reporters: list[str] = Field(default_factory=list)  # masked sender ids
    portal_snapshot: dict = Field(default_factory=dict)
    source_incident_ids: list[str] = Field(default_factory=list)
    status: Literal["open", "in_progress", "resolved", "closed"] = "open"


class PendingAction(BaseModel):
    action_id: str
    incident_id: str
    action_type: Literal["approve_maintenance_invoice", "reimburse_expense", "waive_penalty", "adjust_payout",
                         "refund_deposit", "reassign_vehicle", "deactivate_vehicle", "deactivate_driver",
                         "other_portal_write"]
    args: dict = Field(default_factory=dict)
    amount_inr: float | None = None
    risk_tier: RiskTier = RiskTier.approve
    rule_id: str
    explanation: str
    status: Literal["PENDING", "APPROVED", "REJECTED", "EXECUTED", "FAILED", "EXPIRED"] = "PENDING"
    idempotency_key: str
    created_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    execution_result: dict | None = None


class ApprovalDecision(BaseModel):
    approver_id: str
    note: str | None = None
    reason: str | None = None


# ---------------------------------------------------------------- guard / planner / decision ----------

class GuardResult(BaseModel):
    safety: Literal["Safe", "Unsafe", "Controversial", "invalid_guard_verdict"]
    language_ok: bool = True
    pii_ok: bool = True
    promise_ok: bool = True
    id_echo_ok: bool = True
    grounding_ok: bool = True
    regenerated: bool = False
    used_template: bool = False
    detail: str | None = None

    @property
    def passed(self) -> bool:
        return (self.safety == "Safe" and self.language_ok and self.pii_ok and self.promise_ok
                and self.id_echo_ok and self.grounding_ok)


class ProposedPortalAction(BaseModel):
    type: Literal["none", "approve_maintenance_invoice", "reimburse_expense", "waive_penalty", "adjust_payout",
                  "refund_deposit", "reassign_vehicle", "deactivate_vehicle", "deactivate_driver"] = "none"
    target_id: str = ""
    amount_inr: float = 0
    reason: str = ""


class Plan(BaseModel):
    """What the planner returns through submit_plan. Code validates it against the rules."""

    action: Action
    reply_text: str
    reply_language: Literal["en", "hi-Latn", "hi-Deva"] = "en"
    clarifying_slot: Literal["none", "vehicle", "driver", "module", "confirm_entity", "description"] = "none"
    sop_chunk_ids: list[str] = Field(default_factory=list)
    ticket_title: str = ""
    ticket_summary: str = ""
    severity: Literal["low", "normal", "high", "urgent"] = "normal"
    proposed_portal_action: ProposedPortalAction = Field(default_factory=ProposedPortalAction)
    rationale: str = ""


class Evidence(BaseModel):
    """Everything code computed about an incident. Input to the planner and to the rule engine."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    incident_id: str
    chat_id: str = ""
    sender: dict = Field(default_factory=dict)  # {id_masked, name, role, id_raw}
    language: Lang = Lang.en
    blocks: list[TextBlock] = Field(default_factory=list)  # unmasked, internal only
    masked_text: str = ""
    entities: list[ExtractedEntity] = Field(default_factory=list)
    matches: list[MatchResult] = Field(default_factory=list)
    portal: dict = Field(default_factory=dict)  # snapshot; "available": bool
    classification: Classification | None = None
    sop: SOPAnswer | None = None
    error_codes: list[dict] = Field(default_factory=list)  # {code,title,kind_hint,sop,source:'exact'|'semantic',score}
    open_tickets: list[dict] = Field(default_factory=list)
    distinct_reporters_15m: int = 1
    attempts: int = 0  # clarifying questions already asked for this incident
    money_signal: bool = False  # deterministic money detector
    arm: str = "full"
    degraded: list[str] = Field(default_factory=list)


class Decision(BaseModel):
    rule_id: str
    explanation: str  # human sentence with the numbers that triggered it
    action: Action
    risk_tier: RiskTier
    requires_approval: bool = False
    planner_action: Action | None = None
    overrode_planner: bool = False
    clarifying_slot: str = "none"
    reply_hint: str | None = None  # template key when the planner reply must be replaced


class DecisionRecord(BaseModel):  # THE Track 1 structured output, one per incident
    schema_version: Literal["1.0"] = "1.0"
    incident_id: str
    trace_id: str
    chat_id: str
    message_ids: list[str]
    sender: dict
    received_at: datetime
    inputs: list[dict]  # {wamid, format: text|image|pdf|voice, derived_by}
    language: Lang
    extraction: list[ExtractedEntity]
    match: list[MatchResult]
    portal: dict
    classification: Classification | None = None
    sop: SOPAnswer | None = None
    decision: Decision
    ticket: Ticket | None = None
    pending_action: PendingAction | None = None
    guard: GuardResult | None = None
    reply: dict | None = None  # {text, language, wamid, quoted_wamid}
    sie_calls: list[dict] = Field(default_factory=list)
    degraded: list[str] = Field(default_factory=list)
    timings_ms: dict[str, float] = Field(default_factory=dict)


class TraceEvent(BaseModel):
    trace_id: str
    span_id: str
    parent_id: str | None = None
    ts_start: datetime
    ts_end: datetime
    latency_ms: float
    step: str  # receive|thread|burst|ocr|pdf|asr|lang|redact|sie.extract|match|portal.lookup|sie.classify|
    # sie.encode|sie.score|llm.plan|rules|guard|act|hold|ask|reply
    provider: Literal["sie", "anthropic", "local", "portal", "ticketing", "whatsapp"]
    model: str | None = None
    method: str | None = None
    request_id: str | None = None
    credits: float | None = None
    input_summary: str = ""  # masked, <=300 chars
    output_summary: str = ""  # masked, <=300 chars
    scores: dict[str, Any] = Field(default_factory=dict)
    spans: list[Span] = Field(default_factory=list)
    tokens: dict[str, Any] = Field(default_factory=dict)
    status: Literal["ok", "empty", "degraded", "error"] = "ok"
    error: str | None = None
