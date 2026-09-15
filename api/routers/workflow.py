"""The pipeline: search -> review -> thresholds -> observations -> tracking."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, status

from api.dependencies import (get_review_service, get_search_service,
                              get_threshold_service, get_tracking_service)
from api.schemas import (AcceptedIndicator, CalculateRequest, CalculateResponse,
                         ChooseThresholdRequest, DecisionRecord, Observation,
                         ObservationRequest, ObservationResponse, ReviewRequest,
                         ReviewResponse, SearchRequest, SearchResponse,
                         ThresholdOptionsResponse, ThresholdResponse, TrackingResponse)
from api.security import (Principal, attribute, current_principal, model_call_guard)
from api.services.review import ReviewService
from api.services.search import SearchService
from api.services.thresholds import ThresholdService
from api.services.tracking import TrackingService

# Every route in this router requires a principal (or runs open, if API_KEYS is unset -
# see api/security.py). Declared at the ROUTER so a route cannot be added without it by
# accident; routes that need the principal's NAME also take it as a parameter.
router = APIRouter(dependencies=[Depends(current_principal)])


# ===================== stage 2 =====================
@router.post("/search", response_model=SearchResponse, tags=["1. search"],
             summary="Rank the library against a risk")
def search(
    service: Annotated[SearchService, Depends(get_search_service)],
    payload: Annotated[SearchRequest, Body()],
    _limit: Annotated[Principal, Depends(model_call_guard("search"))],
) -> dict:
    """Accepts plain-English risk text or an existing Risk ID.

    Results come back in two bands. A candidate is RECOMMENDED only if it clears the
    absolute score floor AND sits within the relative drop of the top score; the rest are
    held back with the reason stated. When nothing clears the bar the agent abstains
    (`no_good_match`) rather than stretching an unrelated indicator.

    Keep `search_id` - POST /api/reviews needs it so the recorded decision carries the
    exact scores and wording the model produced.
    """
    return service.search(payload.risk, payload.top_k)


# ===================== stage 3 =====================
@router.post("/reviews", response_model=ReviewResponse, tags=["2. review"],
             status_code=status.HTTP_201_CREATED,
             summary="Record a reviewer's accept / reject / defer decisions")
def create_review(
    service: Annotated[ReviewService, Depends(get_review_service)],
    payload: Annotated[ReviewRequest, Body()],
    principal: Annotated[Principal, Depends(current_principal)],
) -> dict:
    """Every decision stores a snapshot of what the model said, taken from the cached
    shortlist rather than the request body - a caller cannot submit a flattering score.

    The recorded `reviewer` is the AUTHENTICATED PRINCIPAL, not the body field: an audit
    trail whose signatures are self-asserted proves nothing. `reviewer` in the body is only
    read when the API is running without `API_KEYS`, and is then marked unverified.

    Accepting a HELD-BACK candidate overrides the quality bar and requires `note`.
    """
    reviewer = attribute(principal, payload.reviewer, "reviewer")
    return service.record(payload.search_id, reviewer, payload.decisions)


@router.get("/reviews/decisions", response_model=list[DecisionRecord], tags=["2. review"],
            summary="Every decision, including rejections")
def decision_log(
    service: Annotated[ReviewService, Depends(get_review_service)],
    limit: Annotated[int | None, Query(ge=1, le=1000)] = None,
) -> list[dict]:
    """Rejections are the useful half - they are where the model was confident and a human
    disagreed."""
    return service.decision_log(limit=limit)


@router.get("/reviews/accepted", response_model=list[AcceptedIndicator], tags=["2. review"],
            summary="Accepted indicators, queued for threshold design")
def accepted(
    service: Annotated[ReviewService, Depends(get_review_service)],
    risk_id: Annotated[str | None, Query(max_length=30)] = None,
) -> list[dict]:
    return service.accepted(risk_id=risk_id.strip().upper() if risk_id else None)


# ===================== stage 4 =====================
@router.get("/thresholds/options/{indicator_id}", response_model=ThresholdOptionsResponse,
            tags=["3. thresholds"],
            summary="Every threshold option for one indicator, with computed numbers")
def threshold_options(
    service: Annotated[ThresholdService, Depends(get_threshold_service)],
    indicator_id: Annotated[str, Path(min_length=3, max_length=30,
                                      examples=["IAM-KRI-001"])],
) -> dict:
    """Four routes, tried in this order - and the order is the control:

    1. **binding** - the figure is already set by regulation, Board appetite, policy or an
       SLA, so the parsed conditions are adopted verbatim and the model is never asked.
    2. **zero tolerance** - a confirmed fraud, breach or regulatory breach is Red on the
       first event and is never averaged.
    3. **statistical** - only then is the model asked, and only for a METHOD from a closed
       catalogue. It cannot return a number.
    4. **manual entry** - always available; the only route when no history exists yet.

    Every value in `conditions` was computed by the deterministic engine or copied from a
    mandate.
    """
    return service.options(indicator_id.strip().upper())


@router.post("/thresholds", response_model=ThresholdResponse, tags=["3. thresholds"],
             status_code=status.HTTP_201_CREATED,
             summary="Choose a threshold for an indicator")
def choose_threshold(
    service: Annotated[ThresholdService, Depends(get_threshold_service)],
    payload: Annotated[ChooseThresholdRequest, Body()],
    principal: Annotated[Principal, Depends(current_principal)],
) -> dict:
    """`reason` is required when choosing a non-recommended option or entering one by hand.

    `chosen_by` is the AUTHENTICATED PRINCIPAL - a threshold is a governance commitment, so
    who set it must not be self-asserted. The body field is only read when running without
    `API_KEYS`, and is then marked unverified.

    A choice that fails validation is still recorded, with `status: blocked` and the
    reason - so the same indicator is not silently retried and re-blocked with no trail.
    Choosing supersedes any earlier chosen threshold for that indicator; the old row stays
    on the record.
    """
    return service.choose(payload.model_copy(update={
        "chosen_by": attribute(principal, payload.chosen_by, "chosen_by")}))


@router.get("/thresholds", response_model=list[ThresholdResponse], tags=["3. thresholds"],
            summary="Thresholds chosen so far")
def list_thresholds(
    service: Annotated[ThresholdService, Depends(get_threshold_service)],
    indicator_id: Annotated[str | None, Query(max_length=30)] = None,
    include_alternatives: Annotated[bool, Query(
        description="Also return options that were derived but not chosen, and blocked "
                    "proposals.")] = False,
) -> list[dict]:
    return service.list_thresholds(
        chosen_only=not include_alternatives,
        indicator_id=indicator_id.strip().upper() if indicator_id else None)


@router.post("/thresholds/calculate", response_model=CalculateResponse,
             tags=["3. thresholds"],
             summary="Run the deterministic calculator on a supplied series")
def calculate(
    service: Annotated[ThresholdService, Depends(get_threshold_service)],
    payload: Annotated[CalculateRequest, Body()],
) -> dict:
    """Proves the arithmetic. No model call, nothing stored, no observation created - the
    same input always produces the same output, and `derivation` shows every step."""
    return service.calculate(payload.method_code, payload.values, payload.direction,
                             payload.unit, payload.metric_label)


# ===================== stage 6 =====================
@router.post("/observations", response_model=ObservationResponse, tags=["4. tracking"],
             status_code=status.HTTP_201_CREATED,
             summary="Record a measured value for one period")
def record_observation(
    service: Annotated[TrackingService, Depends(get_tracking_service)],
    payload: Annotated[ObservationRequest, Body()],
) -> dict:
    """Values are supplied by the caller - nothing is fetched or estimated.

    Keyed on (indicator_id, period_end), so re-posting a period CORRECTS it rather than
    adding a duplicate that would distort every later baseline. Requires a chosen threshold,
    otherwise the value has nothing to be evaluated against.
    """
    return service.record(payload.indicator_id, payload.value, payload.period_end,
                          payload.unit, payload.source, payload.is_estimate)


@router.get("/observations/{indicator_id}", response_model=list[Observation],
            tags=["4. tracking"], summary="Recorded history for one indicator")
def observation_history(
    service: Annotated[TrackingService, Depends(get_tracking_service)],
    indicator_id: Annotated[str, Path(min_length=3, max_length=30)],
    limit: Annotated[int, Query(ge=1, le=200)] = 24,
) -> list[dict]:
    return service.history(indicator_id.strip().upper(), limit=limit)


@router.get("/tracking", response_model=TrackingResponse, tags=["4. tracking"],
            summary="The tracking table: risk / indicator / threshold / value / status")
def tracking(
    service: Annotated[TrackingService, Depends(get_tracking_service)],
) -> dict:
    """Sorted worst-first. Status is informational: breach notification and escalation are
    not built, and no threshold is signed off."""
    return service.tracking_table()
