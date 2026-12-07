from typing import Optional

from pydantic import BaseModel


class NameplateOut(BaseModel):
    manufacturer: Optional[str] = None
    catalog_number: Optional[str] = None
    catalog_number_normalized: Optional[str] = None
    series: Optional[str] = None
    product_type: Optional[str] = None
    serial_number: Optional[str] = None
    firmware: Optional[str] = None
    voltage: Optional[str] = None
    current: Optional[str] = None
    frequency: Optional[str] = None
    date_code: Optional[str] = None
    confidence: dict[str, float] = {}
    overall_confidence: Optional[float] = None
    unreadable_fields: list[str] = []
    notes: list[str] = []
