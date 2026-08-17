"""Validation models for every API input and output boundary.

External data is messy, so these coerce and normalise on the way in: indicator ids are
upper-cased and trimmed, decisions and bands are constrained enums, and free text is
length-bounded. Nothing downstream has to re-check what a field contains.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# --- shared aliases --------------------------------------------------------
IndicatorId = Annotated[str, Field(min_length=3, max_length=30,
                                   examples=["IAM-KRI-001"])]
RiskId = Annotated[str, Field(min_length=3, max_length=30, examples=["SEC-IAM-33"])]
PersonName = Annotated[str, Field(min_length=1, max_length=255, examples=["A. Khan"])]

Band = Literal["green", "amber", "red"]
Decision = Literal["accepted", "rejected", "deferred"]
Route = Literal["binding", "zero_tolerance", "statistical", "manual", "blocked"]
Direction = Literal["lower_is_better", "higher_is_better"]
Frequency = Literal["daily", "weekly", "fortnightly", "monthly", "quarterly",
                    "semiannual", "annual", "per_event"]
Unit = Literal["percent", "count", "hours", "days", "other"]


class _Base(BaseModel):
    # populate_by_name lets these models be built from the stage modules' internal
    # dict keys via validation_alias, while responses keep the clean public field
    # names. Using `alias` instead would rename the field in the JSON output too.
    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)


class _IdNormalising(_Base):
    """Indicator ids arrive lower-cased or padded from clients and spreadsheets."""

    @field_validator("indicator_id", mode="before", check_fields=False)
    @classmethod
    def _upper_indicator(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("risk_id", mode="before", check_fields=False)
    @classmethod
    def _upper_risk(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value


# ===================== health / status =====================
class HealthCheck(_Base):
    name: str
    ok: bool
    detail: str


class HealthResponse(_Base):
    status: Literal["ok", "degraded", "unavailable"]
    version: str
    model: str
    checks: list[HealthCheck]
    library: dict[str, int] = Field(default_factory=dict)


class StageTask(_Base):
    id: str
    description: str
    status: str


class StageStatus(_Base):
    id: str
    name: str
    status: str
    task_counts: dict[str, int]
    tasks: list[StageTask] = Field(default_factory=list)


class StatusResponse(_Base):
    project: str
    core_principle: str
    last_updated: str
    tasks_done: int
    tasks_total: int
    stages: list[StageStatus]


# ===================== indicators =====================
class IndicatorSummary(_Base):
    indicator_id: str
    name: str
    indicator_type: Literal["KRI", "KCI", "RAI"]
    departments: str | None = None
    unit: str | None = None
    frequency: str | None = None
    id_type_conflict: bool = Field(
        description="True when the id's middle segment contradicts indicator_type. "
                    "The TYPE is authoritative; the id is a serial namespace.")


class ThresholdRule(_Base):
    band: Band
    condition_seq: int
    metric_label: str | None = None
    operator: str | None = None
    value_low: Decimal | None = None
    value_high: Decimal | None = None
    unit: str | None = None
    parse_confidence: str | None = None
    raw_fragment: str | None = None


class IndicatorDetail(IndicatorSummary):
    definition: str | None = None
    formula: str | None = None
    example_risk_scenario: str | None = None
    data_source: str | None = None
    data_source_confirmed: bool = False
    data_owner: str | None = None
    data_owner_confirmed: bool = False
    threshold_basis: str | None = None
    threshold_basis_confirmed: bool = False
    threshold_raw: str | None = None
    evidence_requirement: str | None = None
    trigger_action: str | None = None
    escalation_route: str | None = None
    threshold_rules: list[ThresholdRule] = Field(default_factory=list)
    linked_risks: list[dict[str, Any]] = Field(default_factory=list)
    unconfirmed_placeholder_warning: str | None = Field(
        default=None,
        description="Set when data_owner / data_source / threshold_basis are "
                    "AI-suggested and nobody has confirmed them.")


# ===================== search (stage 2) =====================
class SearchRequest(_Base):
    risk: Annotated[str, Field(min_length=3, max_length=4000,
                               examples=["vendors keep having access after their "
                                         "contract ends"])]
    top_k: Annotated[int, Field(default=8, ge=1, le=25)] = 8


class Candidate(_Base):
    indicator_id: str
    indicator_type: str = Field(validation_alias="type")
    name: str
    departments: str | None = None
    score: float | None = None
    rationale: str | None = None
    early_warning: bool | None = None
    already_linked: bool = False
    id_type_conflict: bool = Field(validation_alias="id_prefix_conflict", default=False)
    band: Literal["recommended", "weak"]
    rank: int
    held_back_reason: str | None = Field(validation_alias="band_reason", default=None)


class OverlapWarning(_Base):
    indicator_a: str
    indicator_b: str
    verdict: str
    similarity: float
    name_a: str
    name_b: str
    note: str
    reason: str | None = None
    source: str | None = None


class QualityBar(_Base):
    min_score: float
    relative_drop: float


class SearchResponse(_Base):
    search_id: str = Field(
        description="Pass this to POST /api/reviews so the recorded decisions carry the "
                    "EXACT scores and wording the model produced. Re-running the search "
                    "would produce different values.")
    # `unknown_risk_id` means the input was SHAPED like a Risk ID but no such risk exists,
    # so it was analysed as free text. Distinguished from `free_text` because a shortlist
    # derived from eleven characters of unmatched id is not a result worth acting on, and
    # `agent_note` says so.
    resolved_as: Literal["existing_risk", "free_text", "unknown_risk_id"]
    risk_id: str | None = None
    risk_input: str
    no_good_match: bool
    no_good_match_reason: str | None = None
    propose_new: bool
    agent_note: str | None = None
    quality_bar: QualityBar
    recommended: list[Candidate]
    held_back: list[Candidate]
    overlaps: list[OverlapWarning] = Field(default_factory=list)
    hallucinated_ids_dropped: list[str] = Field(default_factory=list)
    model: str
    expires_at: dt.datetime


# ===================== reviews (stage 3) =====================
class DecisionInput(_IdNormalising):
    indicator_id: IndicatorId
    decision: Decision
    note: Annotated[str | None, Field(default=None, max_length=2000)] = None


class ReviewRequest(_Base):
    search_id: Annotated[str, Field(min_length=8, max_length=64)]
    # Optional because the RECORDED reviewer is derived from the authenticated principal
    # (api/security.py). It is read only when the API runs without API_KEYS, and is then
    # required - otherwise a decision would land in the trail signed by nobody.
    reviewer: Annotated[PersonName | None, Field(
        default=None,
        description="Ignored when authenticated - the API key's principal is recorded "
                    "instead. Required only when API_KEYS is unset.")] = None
    decisions: Annotated[list[DecisionInput], Field(min_length=1)]

    @field_validator("decisions")
    @classmethod
    def _no_duplicate_indicators(cls, value: list[DecisionInput]) -> list[DecisionInput]:
        seen = [d.indicator_id for d in value]
        dupes = {i for i in seen if seen.count(i) > 1}
        if dupes:
            raise ValueError(f"each indicator may appear once; repeated: {sorted(dupes)}")
        return value


class ReviewResponse(_Base):
    session_id: str
    reviewer: str
    risk_input: str
    risk_id: str | None = None
    counts: dict[str, int]
    queued_for_thresholds: list[str]
    message: str = ("Recorded. No threshold has been set and nothing is active - "
                    "threshold design is a separate step.")


class DecisionRecord(_Base):
    decided_at: dt.datetime
    session_id: str
    reviewer: str
    risk_id: str | None = None
    risk_input: str
    indicator_id: str
    name: str
    band: str
    rank_shown: int | None = None
    ai_score: Decimal | None = None
    decision: str
    reviewer_note: str | None = None
    ai_rationale: str | None = None


class AcceptedIndicator(_Base):
    session_id: str
    reviewer: str
    risk_id: str | None = None
    risk_input: str
    indicator_id: str
    name: str
    indicator_type: str
    ai_score: Decimal | None = None
    reviewer_note: str | None = None
    decided_at: dt.datetime
    threshold_basis: str | None = None
    threshold_raw: str | None = None
    has_threshold: bool = False


# ===================== thresholds (stage 4) =====================
class ThresholdCondition(_Base):
    band: Band
    condition_seq: int = 1
    metric_label: str | None = None
    operator: str | None = None
    value_low: Decimal | None = None
    value_high: Decimal | None = None
    unit: str | None = None
    join_to_next: str | None = None
    qualitative_note: str | None = None
    needs_human: bool = False


class ValidationFinding(_Base):
    severity: Literal["FAIL", "WARN", "INFO"]
    message: str


class ThresholdOption(_Base):
    key: str = Field(description="Pass this back as `option_key` to choose it.")
    label: str
    method_code: str
    route: Route
    method_source: Literal["rule", "ai"]
    recommended: bool
    ai_pick: bool
    requires_reason: bool = Field(validation_alias="needs_reason")
    conditions: list[ThresholdCondition] = Field(default_factory=list)
    derivation: str | None = Field(validation_alias="trace", default=None)
    validation_status: str | None = None
    validation_findings: list[ValidationFinding] = Field(default_factory=list)


class MethodShortfall(_Base):
    code: str
    label: str
    needs: int
    short_by: int


class ThresholdOptionsResponse(_Base):
    indicator_id: str
    name: str
    route: Route
    direction: Direction
    binding_source: str | None = None
    binding_note: str | None = None
    zero_tolerance: bool = False
    zero_tolerance_evidence: str | None = None
    zero_tolerance_scope: list[str] = Field(default_factory=list)
    observations: int
    ai_method: str | None = None
    ai_rationale: str | None = None
    ai_concerns: str | None = None
    options: list[ThresholdOption]
    unavailable_methods: list[MethodShortfall] = Field(default_factory=list)
    note: str = ("The AI names a METHOD only. Every number in `conditions` was computed "
                 "by the deterministic engine or copied verbatim from a binding mandate.")


class ManualBands(_Base):
    green_edge: Decimal = Field(description="The worst value still acceptable.")
    red_edge: Decimal = Field(description="The value at which it becomes unacceptable.")


class ChooseThresholdRequest(_IdNormalising):
    indicator_id: IndicatorId
    option_key: Annotated[str, Field(min_length=1, max_length=4)]
    # See ReviewRequest.reviewer - derived from the authenticated principal.
    chosen_by: Annotated[PersonName | None, Field(
        default=None,
        description="Ignored when authenticated - the API key's principal is recorded "
                    "instead. Required only when API_KEYS is unset.")] = None
    risk_id: RiskId | None = None
    record_frequency: Frequency | None = Field(
        default=None,
        description="Omit to take the indicator's own frequency from the library.")
    reason: Annotated[str | None, Field(default=None, max_length=2000)] = None
    manual: ManualBands | None = Field(
        default=None,
        description="Required when choosing the manual-entry option.")


class ThresholdResponse(_Base):
    proposal_id: str
    indicator_id: str
    name: str
    risk_id: str | None = None
    route: Route
    method_code: str
    method_source: str
    direction: Direction
    binding_source: str | None = None
    zero_tolerance: bool = False
    chosen: bool = False
    chosen_by: str | None = None
    chosen_at: dt.datetime | None = None
    chosen_reason: str | None = None
    record_frequency: str | None = None
    next_due: dt.date | None = None
    observations_used: int | None = Field(validation_alias="data_points_used", default=None)
    derivation: str | None = Field(validation_alias="calc_trace", default=None)
    validation_status: str
    validation_notes: str | None = None
    status: str
    blocked_reason: str | None = None
    conditions: list[ThresholdCondition] = Field(default_factory=list)
    message: str = ("A PROPOSAL. Nothing is active - sign-off with an effective date and "
                    "version number is a later stage.")


class CalculateRequest(_Base):
    method_code: Literal["mean_3m", "mean_sd_12m", "percentile_12m", "best_observed"]
    values: Annotated[list[float], Field(min_length=1, max_length=500)]
    direction: Direction = "lower_is_better"
    unit: Unit = "count"
    metric_label: Annotated[str, Field(default="supplied series", max_length=255)] = \
        "supplied series"


class CalculateResponse(_Base):
    method_code: str
    direction: Direction
    observations_used: int
    conditions: list[ThresholdCondition]
    derivation: str
    note: str = ("Computed from the values in the request. Nothing was stored and no "
                 "observation was created. The same input always gives this output.")


# ===================== observations + tracking (stage 6) =====================
class ObservationRequest(_IdNormalising):
    indicator_id: IndicatorId
    value: Decimal
    period_end: dt.date | None = Field(
        default=None, description="Defaults to today. Re-posting a period corrects it.")
    unit: Unit | None = Field(
        default=None, description="Defaults to the indicator's own unit.")
    source: Annotated[str | None, Field(default=None, max_length=255)] = None
    is_estimate: bool = Field(
        default=False,
        description="Estimates are stored but excluded from statistical baselines.")


class ObservationResponse(_Base):
    indicator_id: str
    period_end: dt.date
    value: Decimal
    unit: str
    band: Literal["green", "amber", "red", "UNKNOWN"]
    explanation: str
    next_due: dt.date | None = None
    observations_recorded: int
    note: str = ("Status is informational. Breach notification and escalation are not "
                 "built, and no threshold is signed off.")


class Observation(_Base):
    period_end: dt.date
    value: Decimal
    unit: str | None = None
    source: str | None = None
    is_estimate: bool = False
    band: Literal["green", "amber", "red", "UNKNOWN"] | None = None


class TrackedIndicator(_Base):
    risk_id: str | None = None
    indicator_id: str
    name: str
    proposal_id: str
    route: Route
    method_code: str
    direction: Direction
    record_frequency: str | None = None
    next_due: dt.date | None = None
    chosen_at: dt.datetime | None = None
    chosen_by: str | None = None
    conditions: list[ThresholdCondition] = Field(default_factory=list)
    latest_value: Decimal | None = None
    latest_period: dt.date | None = None
    band: Literal["green", "amber", "red", "UNKNOWN"]
    explanation: str
    observations_recorded: int
    rebase_note: str | None = None


class TrackingResponse(_Base):
    tracked: int
    counts: dict[str, int]
    indicators: list[TrackedIndicator]
    note: str = "Nothing is active or signed off. Status is informational only."


# ===================== data quality =====================
class IdTypeConflict(_Base):
    indicator_id: str
    id_segment_implies: str
    authoritative_type: str
    name: str
    departments: str | None = None
    resolution: str


class IdTypeConflictResponse(_Base):
    indicators_checked: int
    conflicts: int
    clean: int
    breakdown: dict[str, int]
    rule: str
    ids_renamed: bool = False
    items: list[IdTypeConflict]


class DuplicatePair(_Base):
    verdict: str
    similarity: float
    indicator_a: str
    name_a: str
    type_a: str | None = None
    indicator_b: str
    name_b: str
    type_b: str | None = None
    keep: str | None = None
    reason: str | None = None
    shared_terms: str | None = None


class DuplicateScanResponse(_Base):
    indicators: int
    pairs_possible: int
    pairs_nominated: int
    threshold: float
    adjudicated: bool
    verdicts: dict[str, int]
    distribution: dict[str, float] = Field(default_factory=dict)
    pairs_dropped_by_cap: int = 0
    pairs: list[DuplicatePair]
    note: str = ("Similarity is an IDF-weighted score, NOT a percentage. Recommendations "
                 "only - nothing is merged, retired or edited.")
