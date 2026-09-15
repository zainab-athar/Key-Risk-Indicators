"""The indicator catalogue and its data-quality reports."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query

from api.dependencies import (get_data_quality_service, get_duplicate_service,
                              get_indicator_service)
from api.schemas import (DuplicateScanResponse, IdTypeConflictResponse, IndicatorDetail,
                         IndicatorSummary)
from api.security import Principal, current_principal, model_call_guard
from api.services.catalogue import (DataQualityService, DuplicateService,
                                    IndicatorService)

# See api/routers/workflow.py - authentication is declared at the router.
router = APIRouter(tags=["indicators"], dependencies=[Depends(current_principal)])


@router.get("/indicators", response_model=list[IndicatorSummary],
            summary="List the indicator library")
def list_indicators(
    service: Annotated[IndicatorService, Depends(get_indicator_service)],
    indicator_type: Annotated[Literal["KRI", "KCI", "RAI"] | None,
                              Query(description="Filter by the AUTHORITATIVE type "
                                                "column, not the id.")] = None,
    department: Annotated[str | None, Query(max_length=120)] = None,
    search: Annotated[str | None, Query(max_length=120,
                                        description="Substring of id or name.")] = None,
) -> list[dict]:
    return service.list_indicators(indicator_type=indicator_type,
                                   department=department, search=search)


@router.get("/indicators/{indicator_id}", response_model=IndicatorDetail,
            summary="One indicator in full, including its parsed threshold rules")
def get_indicator(
    service: Annotated[IndicatorService, Depends(get_indicator_service)],
    indicator_id: Annotated[str, Path(min_length=3, max_length=30,
                                      examples=["IAM-KRI-001"])],
) -> dict:
    return service.get_indicator(indicator_id.strip().upper())


@router.get("/data-quality/id-type-conflicts", response_model=IdTypeConflictResponse,
            tags=["data quality"],
            summary="Indicators whose id contradicts their authoritative type")
def id_type_conflicts(
    service: Annotated[DataQualityService, Depends(get_data_quality_service)],
) -> dict:
    """The id's middle segment is a serial namespace, not a type declaration.

    No ids have been renamed: they are referenced by risk_indicator_map, indicator_control,
    threshold_rule and circulated documents, so renaming is a planned cascading change.
    """
    return service.id_type_conflicts()


@router.get("/duplicates", response_model=DuplicateScanResponse, tags=["data quality"],
            summary="Duplicate verdicts already on file (no model calls)")
def stored_duplicates(
    service: Annotated[DuplicateService, Depends(get_duplicate_service)],
) -> dict:
    return service.stored_verdicts()


@router.post("/duplicates/scan", response_model=DuplicateScanResponse,
             tags=["data quality"],
             summary="Scan the library for near-duplicate indicators")
def scan_duplicates(
    service: Annotated[DuplicateService, Depends(get_duplicate_service)],
    threshold: Annotated[float | None, Query(
        ge=0.0, le=1.0,
        description="IDF-weighted similarity bar, NOT a percentage. Library median is "
                    "~0.05 and the highest pair ~0.38, so 0.25 is a high score.")] = None,
    adjudicate: Annotated[bool, Query(
        description="True sends nominated pairs to the model for a verdict (costs calls). "
                    "False returns wording-only nominations and writes them to a separate "
                    "file so real verdicts are not overwritten.")] = True,
    _limit: Annotated[Principal, Depends(model_call_guard("duplicate_scan"))] = None,
) -> dict:
    """Two stages: score every pair locally, then have the model judge only the nominees.

    Wording alone pairs unrelated indicators; sending all 3,160 pairs to a model is slow
    and expensive. Nothing is merged, retired or edited by this call.

    This is the heaviest route in the API - roughly a dozen model calls per scan - so it is
    rate limited per principal (`API_MODEL_CALLS_PER_WINDOW`).
    """
    return service.scan(threshold=threshold, use_llm=adjudicate)
