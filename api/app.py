"""FastAPI application factory.

    python -m uvicorn api:app --reload --port 8000

Interactive docs at /docs, schema at /openapi.json. The API is a transport over the same
stage modules the CLI uses - no ranking, banding, threshold or validation logic is
reimplemented here, so the two interfaces cannot drift apart.
"""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from api.dependencies import get_settings
from api.errors import (ApiError, api_error_handler, llm_error_handler,
                        unhandled_error_handler)
from api.routers import indicators, system, workflow
from core.llm import LLMError

_DESCRIPTION = """
An assistant for a bank's Security & Technology Risk Management team.

**AI recommends. Rules calculate. Data proves. Humans approve.**

The model ranks indicators from a fixed library and names a calculation method. It cannot
invent an indicator, produce a threshold number, or activate anything. Every id it returns
is checked against the database and dropped if it does not exist, and the facts shown to a
caller are re-read from the database rather than taken from the model's reply.

### The pipeline
1. `POST /api/search` - rank the library against a risk. Two bands, or an honest abstention.
2. `POST /api/reviews` - record a human's accept / reject / defer per candidate.
3. `GET /api/thresholds/options/{id}` then `POST /api/thresholds` - see every option with
   computed numbers, choose one, set a recording frequency.
4. `POST /api/observations` and `GET /api/tracking` - record values, see the status table.

Nothing produced here is signed off or active.
"""


def create_app() -> FastAPI:
    settings = get_settings()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )

    app = FastAPI(
        title=settings.title,
        version=settings.version,
        description=_DESCRIPTION,
        root_path=settings.root_path,
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url="/redoc" if settings.enable_docs else None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    # ApiError subclasses map to their own status; anything else becomes a 500 whose
    # detail is logged, never returned
    app.add_exception_handler(ApiError, api_error_handler)

    # A model provider that is down, unpaid or rejecting our key is NOT an internal error -
    # it is an upstream dependency being unavailable, and the caller can act on that (wait
    # and retry, or tell someone the key needs attention). Unmapped, an expired credential
    # surfaced as an opaque 500 "An unexpected error occurred", which sends whoever is
    # debugging it into the application instead of to the provider account.
    app.add_exception_handler(LLMError, llm_error_handler)

    app.add_exception_handler(Exception, unhandled_error_handler)

    app.include_router(system.router, prefix="/api")
    app.include_router(indicators.router, prefix="/api")
    app.include_router(workflow.router, prefix="/api")

    @app.get("/", include_in_schema=False)
    def _root() -> RedirectResponse:
        return RedirectResponse(url="/docs" if settings.enable_docs else "/api/health")

    return app


app = create_app()
