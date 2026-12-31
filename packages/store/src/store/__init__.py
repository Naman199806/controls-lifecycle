"""Tenant-scoped persistence over Supabase Postgres with row-level security."""
from . import (
    api_keys, catalog, devices, documents, extractions, lines, llm_call_log, machines, plants, storeroom,
    tenants, walkdowns, work_orders, alerts, risk_scores, assets, manual_parts,
    fault_codes, kpis, process_params, proposals, integrations,
    live, cad_parts, incidents, problem_reports, availability,
    live_watch, alarm_maps, search_index,
    shifts, pm_plans, sops, plc_versions, sourcing, roadmaps, oem, audit, line_models,
    personas, library, migrations_plan,
    pilot, bulletins, notifications, machine_tags, tenant_admin,
    connections, partner_links, plans,
    it_review, embed_tokens, failure_codes, references, answer_feedback, case_studies, loi, focus, pipeline, table_mappings, known_names, manual_scans, adoption, input_checks, suggestions, job_notes, tickets, line_setup, spares_book, machine_record, project_board, routing,
    line_hub, projects, readiness, ai_usage, moc, cockpit, line_members, sandbox, permissions, line_book, line_book_rules, rounds, rounds_rules, data_quality, loss_tree, loss_tree_rules, weekly_review, sidebar_prefs, usage_meters, org, kpi_values, department_work, not_read,
    ticket_views, timeseries, tenant_export, tenant_delete, parts_not_read,
    collector_fleet, machine_models, machine_shapes, plant_map, ai_switch, draft_layout,
    machine_sizes, manual_passages, manual_words, catch_up, source_clock, collector_pc, machine_tests, source_identity,
)
from .errors import StoreError, StoreInvalidCursor, StoreInvalidTransition, StoreNotFound
from .models import (
    Evidence, EvidenceIn, Extraction, Line, Machine, Plant, StoredDevice, Storeroom,
    StoredStoreroomItem,
)
from .pagination import Page
from .session import (
    ServiceSession, TenantSession, claims_json, make_engine, service_session, tenant_session,
)

__all__ = [
    "department_work", "ticket_views", "timeseries", "tenant_export", "tenant_delete", "collector_fleet", "machine_models", "machine_shapes", "plant_map", "ai_switch", "draft_layout", "machine_sizes", "manual_passages", "manual_words", "catch_up", "source_clock", "collector_pc", "machine_tests", "source_identity", "parts_not_read",
    "api_keys", "catalog", "devices", "documents", "extractions", "lines", "llm_call_log", "machines",
    "plants", "storeroom", "tenants", "walkdowns", "work_orders", "alerts", "risk_scores", "assets", "manual_parts",
    "fault_codes", "kpis", "process_params", "proposals", "integrations",
    "live", "cad_parts", "incidents", "problem_reports", "availability",
    "live_watch", "alarm_maps", "search_index",
    "shifts", "pm_plans", "sops", "plc_versions", "sourcing", "roadmaps", "oem", "audit", "line_models",
    "personas", "library", "migrations_plan",
    "pilot", "bulletins", "notifications", "machine_tags", "tenant_admin",
    "connections", "not_read", "partner_links", "plans",
    "it_review", "known_names", "manual_scans", "embed_tokens", "failure_codes", "references", "answer_feedback", "line_book", "line_book_rules", "rounds", "rounds_rules", "data_quality", "loss_tree", "loss_tree_rules", "weekly_review", "sidebar_prefs", "usage_meters", "org", "kpi_values",
    "StoreError", "StoreInvalidCursor", "StoreInvalidTransition", "StoreNotFound",
    "Evidence", "EvidenceIn", "Extraction", "Line", "Machine", "Plant", "StoredDevice",
    "Storeroom", "StoredStoreroomItem", "Page",
    "ServiceSession", "TenantSession", "claims_json", "make_engine", "service_session",
    "tenant_session",
]
