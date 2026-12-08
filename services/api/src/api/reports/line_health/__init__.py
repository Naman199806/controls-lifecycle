"""Line health report and pilot report (brief 107): gather from the store, decide with
``rules.line_health``, render PDF / XLSX with deterministic bytes. No LLM anywhere in here."""
from .gather import Gathered, LineContext, LineTooLarge, day_bounds, gather_line, line_context, orders_in, provided
from .model import RESULT_LABELS, KpiRow, PilotReport, ResultRow, build_pilot_report, health_filename
from .render import render_health_pdf, render_health_xlsx, render_pilot_pdf

__all__ = [
    "RESULT_LABELS", "Gathered", "KpiRow", "LineContext", "LineTooLarge", "PilotReport", "ResultRow",
    "build_pilot_report", "day_bounds", "gather_line", "health_filename", "line_context", "orders_in", "provided",
    "render_health_pdf", "render_health_xlsx", "render_pilot_pdf",
]
