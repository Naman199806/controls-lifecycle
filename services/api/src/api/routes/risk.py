"""POST /risk/devices: deterministic risk score per device plus a machine roll-up.

A planning signal only (lifecycle + spares exposure); it never says a part is safe to install.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from rules.risk import score_device, score_machine

from ..deps import require
from ..schemas.risk import RiskDevicesRequest, RiskDevicesResponse

router = APIRouter(dependencies=[Depends(require("rules:read"))])


@router.post("/risk/devices", response_model=RiskDevicesResponse)
def risk_devices(body: RiskDevicesRequest) -> RiskDevicesResponse:
    scores = []
    try:
        for item in body.items:
            device = item.device.to_device()
            match = item.match.to_match(device) if item.match else None
            scores.append(score_device(
                device, item.lifecycle_status, match, item.criticality, item.downtime_cost_per_hour,
                firmware_age_years=item.firmware_age_years))
        machine = score_machine(scores)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return RiskDevicesResponse(scores=scores, machine=machine)
