"""/health (liveness) and /ready (pluggable dependency checks)."""
from __future__ import annotations

import inspect
from typing import Awaitable, Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

Check = Callable[[], "bool | Awaitable[bool]"]

router = APIRouter(tags=["health"])


class ReadinessChecks:
    def __init__(self) -> None:
        self._checks: dict[str, Check] = {}

    def register(self, name: str, check: Check) -> None:
        self._checks[name] = check

    async def run(self) -> dict[str, bool]:
        results: dict[str, bool] = {}
        for name, check in self._checks.items():
            try:
                out = check()
                if inspect.isawaitable(out):
                    out = await out
                results[name] = bool(out)
            except Exception:
                results[name] = False
        return results


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request):
    checks: ReadinessChecks = request.app.state.readiness
    results = await checks.run()
    failing = sorted(n for n, ok in results.items() if not ok)
    if failing:
        return JSONResponse(status_code=503, content={"status": "unavailable", "failing": failing})
    return {"status": "ready", "checks": sorted(results)}
