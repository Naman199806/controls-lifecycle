"""App entry point: create the app, install platform plumbing, include routers. No logic here.

Uploaded bytes are held in memory only, never written to disk.
"""
from __future__ import annotations

from fastapi import Depends, FastAPI

from .core import install
from .core.auth import require
from .core.inline_jobs import install_inline_jobs
from .core.telemetry import install_telemetry, metrics_router
from .deps import MAX_BYTES  # noqa: F401  (re-exported for tests/clients)
from .routes.api_keys import router as api_keys_router
from .routes.ingest import router as ingest_router
from .routes.machine_ingest import router as machine_ingest_router
from .routes.machines import router as machines_router
from .routes.migration import router as migration_router
from .routes.plants import router as plants_router
from .routes.review import router as review_router
from .routes.risk import router as risk_router
from .routes.storerooms_v3 import router as storerooms_v3_router
from .routes.tenants import router as tenants_router
from .routes.jobs import register_readiness
from .routes.jobs import router as jobs_router
from .routes.copilot import router as copilot_router
from .routes.match import router as match_router
from .routes.nameplate import router as nameplate_router
from .routes.storeroom import router as storeroom_router
from .routes.verdict import router as verdict_router
from .routes.reports import router as reports_router
from .routes.walkdowns import router as walkdowns_router
from .routes.work_orders import router as work_orders_router
from .routes.alerts import router as alerts_router
from .routes.spares import router as spares_router
from .routes.assets import router as assets_router
from .routes.manuals import router as manuals_router
from .routes.troubleshoot import router as troubleshoot_router
from .routes.kpis import router as kpis_router
from .routes.process import router as process_router
from .routes.selection import router as selection_router
from .routes.proposals import router as proposals_router
from .routes.integrations import router as integrations_router
from .routes.public_lookup import router as public_lookup_router
from .routes.collector_ingest import router as collector_ingest_router
from .routes.retrofit import router as retrofit_router
from .routes.live import router as live_router
from .routes.line_assistant import router as line_assistant_router
from .routes.cad import router as cad_router
from .routes.incidents import router as incidents_router
from .routes.problem_reports import router as problem_reports_router
from .routes.availability import router as availability_router
from .routes.fault_trace import router as fault_trace_router
from .routes.fault_history import router as fault_history_router
from .routes.handover import router as handover_router
from .routes.hmi import router as hmi_router
from .routes.shifts import router as shifts_router
from .routes.pm import router as pm_router
from .routes.sops import router as sops_router
from .routes.voice import router as voice_router
from .routes.plc_versions import router as plc_versions_router
from .routes.sourcing import router as sourcing_router
from .routes.roadmaps import router as roadmaps_router
from .routes.oem import router as oem_router
from .routes.audit import router as audit_router
from .routes.loto import router as loto_router
from .routes.line_sim import router as line_sim_router
from .routes.personas import router as personas_router
from .routes.library import router as library_router
from .routes.pilot import router as pilot_router
from .routes.bulletins import router as bulletins_router
from .routes.notifications import public_router as notifications_public_router, router as notifications_router
from .routes.floor import router as floor_router
from .routes.tenant_admin import router as tenant_admin_router
from .routes.connections import router as connections_router
from .routes.partners import router as partners_router
from .routes.plans import router as plans_router
from .routes.it_review import router as it_review_router
from .routes.embed import router as embed_router
from .routes.chat import router as chat_router
from .routes.day_one import router as day_one_router
from .routes.references import router as references_router
from .routes.answer_feedback import router as answer_feedback_router
from .routes.line_hub import router as line_hub_router
from .routes.sandbox import router as sandbox_router
from .routes.cockpit import router as cockpit_router
from .routes.ai_usage import router as ai_usage_router
from .routes.moc import router as moc_router
from .routes.projects import router as projects_router
from .routes.readiness import router as readiness_router
from .routes.line_members import router as line_members_router
from .routes.alerts_rules import router as alerts_rules_router
from .routes.alerts_quality import router as alerts_quality_router
from .routes.case_studies import router as case_studies_router
from .routes.loi import router as loi_router
from .routes.roi import router as roi_router
from .routes.doctor import router as doctor_router
from .routes.focus import router as focus_router
from .routes.pipeline import router as pipeline_router
from .routes.table_import import router as table_import_router
from .routes.go_live import router as go_live_router
from .routes.rounds import router as rounds_router
from .routes.stop_reasons import router as stop_reasons_router
from .routes.weekly_review import router as weekly_review_router
from .routes.search_index import router as search_index_router
from .routes.rollup import router as rollup_router
from .routes.pilot_week import router as pilot_week_router
from .routes.pilot_ready import router as pilot_ready_router
from .routes.adoption import router as adoption_router
from .routes.derived_stops import router as derived_stops_router
from .routes.changeovers import router as changeovers_router
from .routes.back_up_time import router as back_up_time_router
from .routes.input_checks import router as input_checks_router
from .routes.what_changed import router as what_changed_router
from .routes.suggestions import router as suggestions_router
from .routes.job_notes import router as job_notes_router
from .routes.sop_from_fix import router as sop_from_fix_router
from .routes.kpi_check import router as kpi_check_router
from .routes.tickets import router as tickets_router
from .routes.ticket_files import public_router as ticket_files_public_router, router as ticket_files_router
from .routes.routing import public_router as routing_public_router, router as routing_router
from .routes.line_setup import router as line_setup_router
from .routes.spares_book import router as spares_book_router
from .routes.machine_record import router as machine_record_router
from .routes.project_board import router as project_board_router
from .routes.project_health import router as project_health_router
from .routes.line_book import router as line_book_router
from .routes.data_quality import router as data_quality_router
from .routes.loss_tree import router as loss_tree_router
from .routes.permissions import router as permissions_router
from .routes.sidebar import router as sidebar_router
from .routes.usage_meters import router as usage_meters_router
from .routes.data_retention import router as data_retention_router
from .routes.org import router as org_router
from .routes.kpi_library import router as kpi_library_router
from .routes.department_work import router as department_work_router
from .routes.goals import router as goals_router
from .routes.my_team import router as my_team_router
from .routes.my_lines import router as my_lines_router
from .routes.plant_hub import router as plant_hub_router
from .routes.contribution import router as contribution_router
from .routes.person_onboarding import router as person_onboarding_router
from .routes.access import enforce_access, router as access_router
from .routes.me import router as me_router
from .routes.ticket_views import router as ticket_views_router
from .routes.bulk import router as bulk_router
from .routes.papercuts import router as papercuts_router
from .routes.admin_health import router as admin_health_router
from .routes.report_schedules import public_router as report_schedules_public_router, router as report_schedules_router
from .routes.v1 import router as v1_router  # brief 296: the stable, documented /v1 API
from .core.security import install_security
from .core.security_routes import router as security_router


def create_app() -> FastAPI:
    # Brief 230: one check on every read of a department's, another person's or an admin-only record (routes/access.py).
    app = FastAPI(title="Controls Lifecycle API", version="0.2.0", dependencies=[Depends(enforce_access)])
    install(app)
    install_security(app)  # brief 295: security headers + per-credential write limits
    # Metrics are not public: scrape with an API key that has metrics:read (or admin).
    install_telemetry(app, include_metrics_route=False)
    app.include_router(metrics_router, dependencies=[Depends(require("metrics:read"))])
    app.include_router(ingest_router)
    app.include_router(public_lookup_router)  # public, unauthenticated: GET /public/parts/lookup (rate limited)
    for r in (
        storeroom_router, match_router, nameplate_router, copilot_router, verdict_router, jobs_router,
        api_keys_router, plants_router, machines_router, storerooms_v3_router, machine_ingest_router,
        migration_router, risk_router, review_router, tenants_router,
        reports_router, walkdowns_router, work_orders_router, alerts_router, spares_router,
        assets_router, manuals_router, troubleshoot_router, kpis_router, process_router,
        selection_router, proposals_router, integrations_router,
        collector_ingest_router, retrofit_router, live_router, line_assistant_router, cad_router,
        incidents_router, problem_reports_router, availability_router, fault_trace_router, hmi_router,
        shifts_router, pm_router, sops_router, voice_router, plc_versions_router, sourcing_router,
        roadmaps_router, oem_router, audit_router, loto_router, line_sim_router,
        personas_router, library_router, pilot_router, bulletins_router, notifications_router, notifications_public_router, floor_router,
        tenant_admin_router, connections_router, partners_router, plans_router,
        it_review_router, embed_router, chat_router, day_one_router, references_router, answer_feedback_router,
        line_hub_router, sandbox_router, cockpit_router, ai_usage_router, moc_router, projects_router, project_health_router,
        readiness_router, line_members_router, alerts_rules_router, alerts_quality_router,
        case_studies_router, loi_router, roi_router, doctor_router, focus_router, pipeline_router,
        table_import_router, pilot_week_router, adoption_router, derived_stops_router,
        back_up_time_router, input_checks_router, what_changed_router,
        suggestions_router, job_notes_router, sop_from_fix_router, kpi_check_router,
        tickets_router, line_setup_router, spares_book_router, machine_record_router, project_board_router, routing_router, routing_public_router, ticket_files_router, ticket_files_public_router, go_live_router, line_book_router,
        data_quality_router, loss_tree_router, stop_reasons_router, permissions_router, weekly_review_router, changeovers_router, search_index_router, rollup_router, rounds_router, sidebar_router, usage_meters_router, data_retention_router, org_router, kpi_library_router, department_work_router, goals_router, my_team_router, contribution_router, person_onboarding_router, access_router, me_router, my_lines_router, plant_hub_router, ticket_views_router, bulk_router, handover_router,
        pilot_ready_router, fault_history_router, papercuts_router, report_schedules_router, report_schedules_public_router,
        admin_health_router, security_router, v1_router,
    ):
        app.include_router(r)
    register_readiness(app)
    install_inline_jobs(app)  # JOBS_MODE=inline (free staging): jobs run in-process, no Redis
    return app


app = create_app()
