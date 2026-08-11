"""Health and project status."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.dependencies import get_health_service, get_status_service
from api.schemas import HealthResponse, StatusResponse
from api.services.catalogue import HealthService, StatusService

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse,
            summary="Is every collaborator reachable?")
def health(service: Annotated[HealthService, Depends(get_health_service)]) -> dict:
    """Never raises - a health endpoint that 500s tells you nothing about what is wrong.

    `status` is ok / degraded / unavailable; each check reports its own detail.
    """
    return service.check()


@router.get("/status", response_model=StatusResponse,
            summary="Stage and task progress from the project tracker")
def status(service: Annotated[StatusService, Depends(get_status_service)],
           include_tasks: Annotated[bool, Query(
               description="Include every task, not just per-stage counts.")] = False,
           ) -> dict:
    return service.read(include_tasks=include_tasks)
