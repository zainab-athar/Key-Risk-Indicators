"""Health and project status."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.dependencies import get_health_service, get_status_service
from api.schemas import HealthResponse, StatusResponse
from api.security import current_principal
from api.services.catalogue import HealthService, StatusService

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse,
            summary="Is every collaborator reachable?")
def health(service: Annotated[HealthService, Depends(get_health_service)]) -> dict:
    """Never raises - a health endpoint that 500s tells you nothing about what is wrong.

    THE ONLY UNAUTHENTICATED ROUTE, deliberately: a load balancer or container probe has no
    key to present, and a readiness check that returns 401 is useless. It exposes no risk,
    indicator or decision data - only reachability, row counts and the configured model. One
    of its checks is `authentication`, which reports `ok: false` while the API is running
    open, so this route is also how an operator discovers that before exposing the service.
    """
    return service.check()


@router.get("/status", response_model=StatusResponse,
            dependencies=[Depends(current_principal)],
            summary="Stage and task progress from the project tracker")
def status(service: Annotated[StatusService, Depends(get_status_service)],
           include_tasks: Annotated[bool, Query(
               description="Include every task, not just per-stage counts.")] = False,
           ) -> dict:
    return service.read(include_tasks=include_tasks)
