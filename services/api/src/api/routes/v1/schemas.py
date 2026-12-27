"""v1 response and request models. Additive only: a field may be added, never renamed, retyped or removed."""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from .common import Ts

# Same order as routes.assets.Format: typing caches equal Literals, so a different order would reorder the enum in the main contract.
ExternalSystem = Literal["maximo", "sap_pm", "fiix", "maintainx", "generic"]


class V1PlantOut(BaseModel):
    id: UUID
    name: str


class V1LineOut(BaseModel):
    id: UUID
    plant_id: UUID
    name: str


class V1AssetOut(BaseModel):
    id: UUID
    line_id: UUID
    name: str
    external_id: Optional[str] = Field(None, description="The id this machine has in your ERP/CMMS.")
    external_system: Optional[ExternalSystem] = Field(None, description="Which system `external_id` belongs to.")
    manufacturer: Optional[str] = None
    model: Optional[str] = None
    serial_number: Optional[str] = None
    category: str
    criticality: Optional[int] = None
    location: Optional[str] = None
    parent_id: Optional[UUID] = None


class V1AssetIn(BaseModel):
    line_id: UUID
    name: str = Field(min_length=1, max_length=200)
    external_id: Optional[str] = Field(None, min_length=1, max_length=200)
    external_system: ExternalSystem = "generic"
    manufacturer: Optional[str] = Field(None, max_length=200)
    model: Optional[str] = Field(None, max_length=200)
    serial_number: Optional[str] = Field(None, max_length=120)
    category: Optional[str] = None
    criticality: Optional[int] = Field(None, ge=1, le=5)
    location: Optional[str] = Field(None, max_length=200)


class V1AssetPatch(BaseModel):
    """Only the fields you send change; send null to clear an optional one."""
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    line_id: Optional[UUID] = None
    external_id: Optional[str] = Field(None, min_length=1, max_length=200)
    external_system: Optional[ExternalSystem] = None
    manufacturer: Optional[str] = Field(None, max_length=200)
    model: Optional[str] = Field(None, max_length=200)
    serial_number: Optional[str] = Field(None, max_length=120)
    category: Optional[str] = None
    criticality: Optional[int] = Field(None, ge=1, le=5)
    location: Optional[str] = Field(None, max_length=200)


class V1AssetBulkItem(V1AssetIn):
    external_id: str = Field(min_length=1, max_length=200)
    line_id: Optional[UUID] = None  # type: ignore[assignment]  # required only when the asset is new


class V1AssetBulkIn(BaseModel):
    items: list[V1AssetBulkItem] = Field(min_length=1, max_length=500)


class V1AssetBulkResult(BaseModel):
    index: int
    id: UUID
    external_id: str
    external_system: ExternalSystem
    action: Literal["created", "updated", "unchanged"]


class V1AssetBulkOut(BaseModel):
    created: int
    updated: int
    unchanged: int
    items: list[V1AssetBulkResult]


class V1StopOut(BaseModel):
    id: UUID
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    started_at: Ts
    ended_at: Ts
    duration_seconds: int
    planned: bool
    reason_code: Optional[str] = None
    reason_text: Optional[str] = None
    source: Literal["stop_log", "work_orders"] = Field(
        default="stop_log", description="The record the row comes from. Work-order rows appear only with counted=true")
    counted_seconds: Optional[float] = Field(
        default=None, description="With counted=true: this row's part of the line's downtime number for the window")


class V1OeeOut(BaseModel):
    grain: Literal["shift", "day"]
    line_id: UUID
    period_start: Ts
    period_end: Optional[Ts] = None
    shift_name: Optional[str] = None
    shift_day: Optional[date] = None
    oee: Optional[float] = Field(None, description="0-1 for shifts; as stored by the KPI library (percent) for days.")
    availability: Optional[float] = None
    performance: Optional[float] = None
    quality: Optional[float] = None
    status: Optional[str] = None


class V1WorkOrderOut(BaseModel):
    id: UUID
    machine_id: Optional[UUID] = None
    external_id: Optional[str] = None
    type: str
    status: Literal["open", "closed"]
    description: Optional[str] = None
    opened_at: Optional[Ts] = None
    closed_at: Optional[Ts] = None
    downtime_minutes: Optional[int] = None


class V1AlarmOut(BaseModel):
    id: UUID
    machine_id: UUID
    kind: Literal["raised", "acked", "cleared"]
    at: Ts
    alarm_key: str
    text: str
    severity: Optional[int] = None
    source: str


class V1HandoverOut(BaseModel):
    id: UUID
    line_id: UUID
    shift_name: str
    shift_day: date
    start_at: Ts
    end_at: Ts
    status: Literal["draft", "signed", "acknowledged"]
    signed_by_name: Optional[str] = None
    signed_at: Optional[Ts] = None
    acknowledged_at: Optional[Ts] = None
    lead_notes: Optional[str] = None


class V1KpiOut(BaseModel):
    kpi_key: str
    owner_kind: str
    owner_id: UUID
    grain: Literal["day", "week"]
    period_start: date
    value: Optional[float] = None
    status: Literal["live", "partial", "no_data"]
    coverage_pct: float


class V1WebhookIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    events: list[str] = Field(min_length=1)
    description: str = Field("", max_length=300)


class V1WebhookOut(BaseModel):
    id: UUID
    url: str
    events: list[str]
    description: str
    active: bool
    created_at: Ts


class V1WebhookCreated(BaseModel):
    webhook: V1WebhookOut
    secret: str = Field(description="Signing secret. Shown once; store it now.")


class V1WebhookPatch(BaseModel):
    active: bool


class V1DeliveryAttempt(BaseModel):
    at: str
    attempt: int
    ok: bool
    status: Optional[int] = None
    error: Optional[str] = None


class V1DeliveryOut(BaseModel):
    id: UUID
    webhook_id: UUID
    event_id: UUID
    event_type: Optional[str] = None
    status: Literal["pending", "delivered", "failed"]
    attempts: int
    next_attempt_at: Optional[Ts] = None
    last_status: Optional[int] = None
    last_error: Optional[str] = None
    created_at: Ts
    delivered_at: Optional[Ts] = None
    log: list[V1DeliveryAttempt] = []


class V1DispatchOut(BaseModel):
    events: int
    sent: int
    delivered: int
    retrying: int
    failed: int


class V1EventTypeOut(BaseModel):
    type: str
    description: str
