"""REST API over the indicator and threshold agent.

    python -m uvicorn api:app --reload --port 8000

`app` is exported here so `uvicorn api:app` resolves without a module path. Layout:

    settings.py      one typed, fail-fast settings object (composes core.config)
    schemas.py       Pydantic models at every input/output boundary
    errors.py        domain exceptions -> HTTP codes, with non-leaky messages
    dependencies.py  the composition root; collaborators wired once
    services/        stateful services with injected providers
    routers/         thin HTTP surfaces; no business logic
"""
from api.app import app, create_app

__all__ = ["app", "create_app"]
