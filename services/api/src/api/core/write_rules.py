"""Who may change what, for every write route (brief 328): one reviewed table and one app-wide guard.

Every POST, PUT, PATCH and DELETE route is in exactly one of these groups:

  company   a company setting: tenant owners and admins only (``company.settings`` or another admin-only action)
  plant     plant setup: a named action of the permission matrix (``store.permissions``)
  floor     floor work: any member. Some name a matrix action every role has, so an admin's tightening still counts
  own       the caller's own record (preferences, private drafts, own comment)
  rule      keeps its own rule, named below (public token link, collector key, OEM portal, the record's own people, ...)

``enforce_write_rules`` runs on every request and applies the group's action to signed-in people. API keys and service
principals are decided by their scopes, as before. ``tests/test_write_route_permissions.py`` fails on a write route that
is not in this table, so a new route cannot ship without someone deciding. A route the table does not know is refused to
everyone but owners and admins.

To add a route: put ``METHOD /path`` in one block below, then ``python services/api/tests/test_write_route_permissions.py
--write`` (the inventory and the table in ``docs/pilot/security-overview.md`` are generated from this file).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, Request

from .audit_context import note_change
from .auth import get_authenticator
from .permissions import (DbPermissionResolver, PermissionResolver, forbidden, get_permission_resolver,
                          permission_actions)
from .request_id import tenant_id_var
from .settings import get_settings

log = logging.getLogger("api.permissions")

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
UNKNOWN_ACTION = "company.settings"

#: Why a ``rule`` route is not decided by the matrix.
RULE_TEXT = {
    "public": "public link: the token in the link (or the rate limit) is the access",
    "collector": "the on-site collector's API key and its scope",
    "oem": "the equipment builder's own portal roles",
    "staff": "Racklore staff only (the admin API scope, which no company role gets)",
    "membership": "any signed-in person; the route checks their company role",
    "chat": "Slack or Teams, checked by their request signature",
    "reads": "changes nothing: it computes or previews an answer (the API scope decides)",
    "record": "the people named on that record (owner, approver, steward); the server checks",
}

#: company
COMPANY: dict[str | None, str] = {
    "company.settings": """
PUT /settings/ai
DELETE /ai-usage/budget
PUT /ai-usage/budget
DELETE /api-keys/{key_id}
PATCH /api-keys/{key_id}
POST /api-keys
POST /tenant/export
PUT /settings/compliance
PATCH /case-studies/{study_id}
POST /case-studies/{study_id}/publish
POST /case-studies/{study_id}/send
POST /case-studies/{study_id}/withdraw
POST /plans/{plan_id}/case-studies
DELETE /chat/installs/{install_id}/channels
POST /chat/installs
POST /chat/installs/{install_id}/channels
POST /chat/installs/{install_id}/status
PUT /contribution/settings
PUT /settings/record-retention
PUT /settings/data-retention
POST /embed/tokens
POST /embed/tokens/{token_id}/revoke
DELETE /integrations/{integration_id}
POST /integrations
POST /integrations/test
POST /integrations/{integration_id}/sync
DELETE /plans/{plan_id}/it-review/link
POST /plans/{plan_id}/it-review/not-needed
POST /plans/{plan_id}/it-review/questions/{question_id}/answer
POST /plans/{plan_id}/it-review/send
DELETE /kpi-library/custom/{key}
POST /kpi-library/custom
POST /plants/{plant_id}/book/settings/{type_key}/make-general
PUT /plants/{plant_id}/book/settings/{type_key}
POST /line-hub/members/{user_id}/handover
POST /line-hub/members/{user_id}/handover/skip
PUT /line-access
PUT /moc/controls-engineers
DELETE /notifications/channels/{channel}
POST /notifications/channels/{channel}/test
POST /notifications/deliveries/{delivery_id}/retry
PUT /notifications/channels/{channel}
PUT /notifications/channels/{channel}/enabled
PUT /notifications/settings
DELETE /oem-sharing/{org_id}
PUT /oem-sharing/{org_id}
PATCH /papercuts/{papercut_id}
DELETE /partners/{connection_id}
POST /partners
POST /partners/{connection_id}/sync
POST /onboarding/change-requests/{request_id}
POST /onboarding/invites
PUT /onboarding/champions
PUT /plants/{plant_id}/onboarding-templates/{key}
DELETE /lines/{line_id}/people/{user_id}
PUT /lines/{line_id}/people/{user_id}
PUT /personas/members/{user_id}
DELETE /plants/{plant_id}/referral
POST /plans/{plan_id}/quotes
POST /quotes/{quote_id}/sign
POST /quotes/{quote_id}/status
PUT /plants/{plant_id}/referral
PATCH /reference-stories/{story_id}
POST /plans/{plan_id}/reference-story
POST /reference-stories/{story_id}/approve
POST /reference-stories/{story_id}/send-back
POST /reference-stories/{story_id}/submit
POST /reference-stories/{story_id}/withdraw
POST /references/call/status
PUT /references/call
DELETE /report-schedules/defaults/{default_id}
PUT /report-schedules/defaults
POST /trial/files-only
PUT /plants/{plant_id}/sidebar
DELETE /settings/security/sso
POST /tenant/deletion-requests
POST /tenant/deletion-requests/{request_id}/approve
POST /tenant/deletion-requests/{request_id}/cancel
POST /tenant/exports
PUT /settings/security/sso
DELETE /v1/webhooks/{webhook_id}
PATCH /v1/webhooks/{webhook_id}
POST /v1/webhooks
POST /v1/webhooks/deliveries/{delivery_id}/replay
POST /v1/webhooks/dispatch
""",
    "links.manage": """
DELETE /settings/links/{link_id}
POST /settings/links
""",
    "permissions.edit": """
DELETE /access/grants
PUT /access/grants
POST /collector-fleet/{collector_id}/config/{version}/revert
POST /collector-fleet/{collector_id}/diagnostics
PUT /collector-fleet/{collector_id}/config
PUT /collector-fleet/{collector_id}/updates
PUT /security/audit-log/retention
DELETE /org/positions/{position_id}
PATCH /org/positions/{position_id}
POST /org/import/apply
POST /org/import/preview
POST /org/positions
POST /org/positions/{position_id}/dotted-lines/add
POST /org/positions/{position_id}/dotted-lines/remove
POST /org/positions/{position_id}/move
POST /org/positions/{position_id}/move/undo
PUT /org/departments/{key}
PUT /org/positions/{position_id}/dotted-lines
PUT /org/positions/{position_id}/ownership
PUT /plants/{plant_id}/security
PUT /settings/permissions
DELETE /company/operations/{user_id}
PUT /company/operations/{user_id}
""",
}

#: plant
PLANT: dict[str | None, str] = {
    "connections.edit": """
DELETE /connections/{connection_id}/clock-correction
POST /connections
POST /connections/{connection_id}/clock-correction
POST /connections/{connection_id}/clock-correction/end
POST /connections/{connection_id}/status
PUT /connections/{connection_id}/automation
PUT /connections/{connection_id}/counters
PUT /connections/{connection_id}/map
POST /lines/{line_id}/signal-groups/read
POST /lines/{line_id}/signal-groups/approve
POST /lines/{line_id}/signal-groups/undo
""",
    "plant_settings.edit": """
POST /go-live/plants/{plant_id}/rehearsal
POST /plants/{plant_id}/loss-tree/fault-map/import
POST /plants/{plant_id}/loss-tree/go-live
POST /plants/{plant_id}/loss-tree/import
POST /plants/{plant_id}/loss-tree/start
PUT /plants/{plant_id}/loss-tree
PUT /plants/{plant_id}/loss-tree/fault-map
DELETE /pilot-results/{result_id}
PATCH /pilots/{pilot_id}
POST /lines/{line_id}/pilot
POST /pilot-results/{result_id}/confirm
POST /lines/{line_id}/kpi-check/limits
POST /lines/{line_id}/kpi-check/method
POST /lines/{line_id}/data-source/choices
POST /lines/{line_id}/data-source/choices/{choice_id}/undo
POST /pilots/{pilot_id}/baseline
DELETE /lines/{line_id}/pilot-ready/baseline-lock
POST /lines/{line_id}/pilot-ready/baseline-lock
DELETE /plans/{plan_id}/criteria/{key}/confirm
POST /plans/{plan_id}/criteria/{key}/confirm
POST /plans/{plan_id}/status
POST /plants/{plant_id}/pilot
PUT /plans/{plan_id}/criteria
POST /plants
""",
    "plant_settings.import": """
POST /assets/import
POST /assets/imports/{import_id}/normalize
POST /assets/proposals/{extraction_id}/accept
POST /lines/{line_id}/day-one
POST /machines/{machine_id}/hmi/alarm-history
POST /ingest/file
POST /jobs/ingest
POST /kpis/import
POST /machines/{machine_id}/ingest
POST /migration/projects/{project_id}/detect
POST /migration/projects/{project_id}/import
POST /migration/projects/{project_id}/resync
POST /machines/{machine_id}/process/import
POST /known-names
DELETE /table-mappings/{mapping_id}
POST /lines/{line_id}/table-import
POST /work-orders/import
""",
    "plant_settings.limits": """
POST /machines/{machine_id}/process/specs
PUT /process/parameters/{parameter_id}/baseline
PUT /process/parameters/{parameter_id}/spec
""",
    "plant_settings.lines": """
PUT /alerts/line-settings/{line_id}
POST /bulk/copy-line
POST /bulk/paste
POST /bulk/{batch_id}/undo
POST /lines/{line_id}/bulk/machines
PUT /lines/{line_id}/changeovers/settings
PUT /lines/{line_id}/changeovers/templates
DELETE /machine-aliases/{alias_id}
POST /lines/{line_id}/machine-aliases
POST /floor/tags/{tag_id}/revoke
POST /lines/{line_id}/floor/labels.pdf
POST /machines/{machine_id}/floor/tag/reissue
PATCH /machines/{machine_id}/hmi/alarm-maps/{row_id}
POST /machines/{machine_id}/hmi/alarm-maps
POST /machines/{machine_id}/hmi/alarm-maps/confirm
POST /machines/{machine_id}/hmi/sticker.pdf
POST /machines/{machine_id}/hmi/tokens
POST /machines/{machine_id}/hmi/tokens/{token_id}/revoke
PUT /machines/{machine_id}/hmi/settings
POST /lines/{line_id}/draft-layout
POST /lines/{line_id}/draft-layout/confirm
POST /lines/{line_id}/draft-layout/replaced
POST /lines/{line_id}/layout-picture
POST /lines/{line_id}/layout/background
POST /lines/{line_id}/machine-sizes/read-data-sheets
POST /lines/{line_id}/layout/versions/{version}/restore
PUT /lines/{line_id}/layout/draft
PUT /lines/{line_id}/layout/versions/{version}
PUT /lines/{line_id}/areas
POST /lines/{line_id}/named-views
DELETE /lines/{line_id}/named-views/{view_id}
POST /lines/{line_id}/layout-import/confirm
PATCH /machines/{machine_id}/setup
POST /lines/{line_id}/setup/finish
POST /lines/{line_id}/setup/import
POST /lines/{line_id}/setup/machines
POST /plants/{plant_id}/lines/setup
PUT /lines/{line_id}/setup/basics
PUT /lines/{line_id}/setup/people
PUT /lines/{line_id}/setup/stations
POST /lines/{line_id}/sim-model/build
POST /lines/{line_id}/sim-model/calibrate
PUT /lines/{line_id}/sim-model
DELETE /machines/{machine_id}/model
POST /machines/{machine_id}/model
PUT /machines/{machine_id}/model/tip
PUT /machines/{machine_id}/model/turn
PUT /machines/{machine_id}/shape
PATCH /machines/{machine_id}
POST /lines/{line_id}/machines
POST /plants/{plant_id}/map/plan
POST /plants/{plant_id}/lines
PUT /lines/{line_id}/shift-calendar
PATCH /skill-people/{person_id}
POST /lines/{line_id}/people
PUT /lines/{line_id}/skills/levels
PATCH /v1/assets/{asset_id}
POST /v1/assets
POST /v1/assets/bulk
PATCH /lines/{line_id}/layout/versions/{version}
POST /lines/{line_id}/layout/versions/{version}/review-request
""",
    "plant_settings.publish_layout": """
POST /lines/{line_id}/layout/review/{review_id}/send-back
POST /lines/{line_id}/layout/versions/{version}/publish
""",
    "plant_settings.maintenance": """
POST /lines/{line_id}/bulk/pm-tasks
POST /bulletin-alerts/{match_id}/decision
POST /bulletins
POST /bulletins/import
POST /bulletins/match
POST /cad/parts
POST /cad/parts/{part_id}/approve
POST /cad/parts/{part_id}/build
PUT /cad/parts/{part_id}
DELETE /failure-codes/{entry_id}
POST /fmeas/{fmea_id}/release
POST /fmeas/{fmea_id}/revisions
POST /fmeas/{fmea_id}/suggestions/{pfmea_item_id}/accept
POST /library/revisions/{revision_id}/release
POST /lines/{line_id}/does
POST /lines/{line_id}/fmeas
POST /lines/{line_id}/fmeas/import
PUT /does/{study_id}/results
PUT /fmeas/{fmea_id}
PUT /machines/{machine_id}/loto/template
DELETE /machine-record/documents/{document_id}
DELETE /machine-record/fault-codes/{fault_code_id}
PATCH /machines/{machine_id}/record
POST /machines/{machine_id}/record/copy
POST /machines/{machine_id}/record/documents
POST /machines/{machine_id}/record/fault-codes
POST /machines/{machine_id}/manuals
POST /machines/{machine_id}/manuals/{document_id}/read-scan
POST /machines/{machine_id}/plc-versions
POST /machines/{machine_id}/plc-versions/sync
DELETE /pfmea/{item_id}
PATCH /pm/tasks/{task_id}
POST /lines/{line_id}/pfmea
POST /lines/{line_id}/pfmea/propose
POST /lines/{line_id}/pm/analyse
POST /lines/{line_id}/pm/tasks
POST /lines/{line_id}/pm/tasks/from-cmms
POST /lines/{line_id}/pm/tasks/import
POST /pfmea/{item_id}/status
POST /pm/recommendations/{rec_id}/decision
POST /pm/tasks/{task_id}/retire
POST /pm/tasks/{task_id}/review
PUT /pfmea/{item_id}
PUT /rounds/{section_id}/schedule
POST /sops/{sop_id}/status
POST /machines/{machine_id}/fault-codes/extract
POST /machines/{machine_id}/fault-codes/manuals
POST /machines/{machine_id}/usage-plans
POST /usage-plans/{plan_id}/retire
PUT /plants/{plant_id}/usage-settings
""",
    "plant_settings.spares": """
POST /sourcing/decisions/{decision_id}/status
POST /sourcing/quotes/{quote_id}/confirm
POST /sourcing/quotes/{quote_id}/withdraw
POST /sourcing/rfqs
POST /sourcing/rfqs/{rfq_id}/cancel
POST /sourcing/rfqs/{rfq_id}/decisions
POST /sourcing/rfqs/{rfq_id}/quotes
POST /sourcing/rfqs/{rfq_id}/recipients
POST /sourcing/rfqs/{rfq_id}/sent
POST /sourcing/suppliers
PUT /sourcing/suppliers/{supplier_id}
DELETE /machine-parts/{part_id}
PATCH /machine-parts/{part_id}
POST /machines/{machine_id}/parts
POST /machines/{machine_id}/parts/import
POST /plants/{plant_id}/spares/stock/import
PUT /plants/{plant_id}/spares/stock
POST /storeroom/import
POST /plants/{plant_id}/storerooms
PUT /storerooms/{storeroom_id}/items
""",
    "projects.edit": """
POST /lines/{line_id}/changeovers/projects
POST /department-work/{ticket_id}/project
POST /sim-runs/{run_id}/apply-to-proposal
POST /lines/{line_id}/try-change/keep
POST /migration/projects
PUT /migration/projects/{project_id}/cutover
PUT /migration/projects/{project_id}/phase
PUT /migration/templates/{source}/{entity}
POST /me/onboarding/launch
DELETE /project-items/{item_id}
DELETE /project-views/{view_id}
POST /project-items/{item_id}/move
POST /projects/{project_id}/items
POST /projects/{project_id}/items/tickets
POST /projects/{project_id}/views
PUT /project-items/{item_id}
PUT /project-views/{view_id}
PUT /projects/{project_id}/board
POST /projects/{project_id}/weekly-update/post
PUT /projects/{project_id}/weekly-update
DELETE /project-milestones/{milestone_id}
DELETE /projects/{project_id}
DELETE /projects/{project_id}/links/{link_id}
POST /lines/{line_id}/projects
POST /projects/{project_id}/links
POST /projects/{project_id}/milestones
POST /projects/{project_id}/result-check
POST /projects/{project_id}/status
PUT /project-milestones/{milestone_id}
PUT /projects/{project_id}
POST /lines/{line_id}/proposals/generate
POST /proposals/{proposal_id}/status
POST /proposals/{proposal_id}/work-order
PUT /proposals/{proposal_id}/inputs
DELETE /lines/{line_id}/roadmap/packages/{key}/estimate
DELETE /roadmap-scenarios/{scenario_id}
POST /lines/{line_id}/roadmap/scenarios
POST /roadmap-scenarios/{scenario_id}/decision
PUT /lines/{line_id}/roadmap/packages/{key}/estimate
PUT /roadmap-scenarios/{scenario_id}
""",
    "routing.edit": """
DELETE /access-links/{link_id}
DELETE /teams/{team_id}
POST /plants/{plant_id}/access-links
POST /plants/{plant_id}/teams
PUT /plants/{plant_id}/routing/owners
PUT /plants/{plant_id}/routing/rules
PUT /plants/{plant_id}/routing/settings
PUT /plants/{plant_id}/teams/{team_id}
""",
}

#: floor
FLOOR: dict[str | None, str] = {
    None: """
POST /connections/{connection_id}/machine-tests
POST /machine-tests/{machine_test_id}/stop
POST /machine-tests/{machine_test_id}/taps
POST /alerts/scan
POST /alerts/mutes
POST /alerts/mutes/{mute_id}/end
POST /me/alerts/{alert_id}/resolve
POST /me/alerts/{alert_id}/ack
POST /changeovers/sync
POST /failure-codes
POST /failure-codes/{entry_id}/confirm
POST /derived-stops/confirm
POST /tickets/{ticket_id}/fault-fix/skip
PUT /tickets/{ticket_id}/fault-fix
POST /floor/logs/{log_id}/stock-decision
POST /floor/photos
POST /floor/sync
PUT /handover-carry/{kind}/{handover_id}
POST /repairs/{repair_id}/close
PUT /repairs/{source_kind}/{source_id}
PATCH /handovers/{handover_id}
POST /handovers/{handover_id}/acknowledge
POST /handovers/{handover_id}/sign
POST /lines/{line_id}/handovers
POST /machines/{machine_id}/live-watch
POST /machines/{machine_id}/on-it
POST /machines/{machine_id}/on-it/release
POST /machines/{machine_id}/fix
POST /machines/{machine_id}/ask
PUT /machines/{machine_id}/part-places
DELETE /machines/{machine_id}/part-places
PATCH /incident-actions/{action_id}
POST /incident-actions/{action_id}/work-order
POST /incidents
POST /incidents/{incident_id}/actions
POST /incidents/{incident_id}/events
POST /incidents/{incident_id}/photos
POST /incidents/{incident_id}/status
POST /incidents/{incident_id}/summary/generate
PUT /incidents/{incident_id}/summary
POST /input-checks/decisions
POST /incidents/{incident_id}/job-summary/draft
POST /job-summaries/{summary_id}/confirm
POST /jobs/nameplate
POST /kpi-library/refresh
PATCH /library/items/{item_id}
POST /knowledge/suggestions/{suggestion_id}/decision
POST /library/items/{item_id}/revisions
POST /lines/{line_id}/library
POST /machines/{machine_id}/knowledge/{section}/restore
PUT /machines/{machine_id}/knowledge/{section}
POST /book/acks/{ack_id}/ack
POST /book/changes/{change_id}/decisions
POST /line-main/{item_id}/suggest
POST /lines/{line_id}/simulate
POST /lines/{line_id}/try-change
POST /loto/{record_id}/release
POST /loto/{record_id}/verify
POST /machines/{machine_id}/loto
POST /machines/{machine_id}/manual-parts/{extraction_id}/confirm
POST /machines/{machine_id}/manual-parts/{extraction_id}/reject
POST /machines/{machine_id}/manuals/{document_id}/parts
POST /machines/{machine_id}/manuals/{document_id}/fault-codes
PATCH /moc/{moc_id}
POST /lines/{line_id}/moc
POST /moc/{moc_id}/implemented
POST /moc/{moc_id}/links
POST /moc/{moc_id}/submit
POST /moc/{moc_id}/verify
POST /partner-links/{link_id}/confirm
POST /partner-links/{link_id}/reject
POST /pilots/{pilot_id}/results
POST /lines/{line_id}/kpi-check/notes
POST /lines/{line_id}/kpi-check/theirs
POST /plans/{plan_id}/criteria/{key}/evidence
PATCH /plc-versions/{version_id}
POST /plc-changes/{change_id}/attach
POST /incidents/{incident_id}/reports
POST /problem-reports/{report_id}/check
POST /problem-reports/{report_id}/status
POST /problem-reports/{report_id}/suggest-causes
PUT /problem-reports/{report_id}
POST /review/{extraction_id}/confirm
POST /review/{extraction_id}/reject
POST /machines/{machine_id}/risk/refresh
POST /rounds/sync
POST /rounds/trends/link
POST /plants/{plant_id}/routing/escalate
POST /ticket-signoffs/{signoff_id}/release
POST /tickets/{ticket_id}/hand-back
POST /tickets/{ticket_id}/take
PATCH /meeting-actions/{action_id}
PATCH /shift-reports/{report_id}
POST /lines/{line_id}/meeting-actions
POST /lines/{line_id}/shift-reports
POST /shift-reports/{report_id}/acknowledge
POST /shift-reports/{report_id}/rebuild
POST /shift-reports/{report_id}/sign
POST /machines/{machine_id}/sop-candidates/draft
POST /incidents/{incident_id}/sops
POST /lines/{line_id}/sops
POST /problem-reports/{report_id}/sops
POST /sops/{sop_id}/signoffs
PUT /sops/{sop_id}
POST /spares/reservations/{reservation_id}/release
POST /spares/stock/{stock_id}/reserve
POST /work-orders/{work_order_ref}/spares/close
POST /stop-reasons/merge
POST /stop-reasons/sync
POST /stops/{stop_id}/split
POST /lines/{line_id}/suggestions/run
POST /suggestions/{suggestion_id}/accept
POST /suggestions/{suggestion_id}/reject
POST /plants/{plant_id}/ticket-batches
POST /plants/{plant_id}/ticket-batches/preview
POST /ticket-batches/{batch_id}/undo
PATCH /tickets/{ticket_id}
POST /tickets/{ticket_id}/status
POST /machines/{machine_id}/fault-codes/proposals/{extraction_id}/confirm
POST /machines/{machine_id}/fault-codes/proposals/{extraction_id}/reject
POST /machines/{machine_id}/usage-meters/{kind}/readings
POST /usage-plans/{plan_id}/ticket
POST /lines/{line_id}/voice
POST /machines/{machine_id}/walkdowns
POST /walkdowns/{walkdown_id}/finish
POST /walkdowns/{walkdown_id}/observations
PATCH /review-meetings/{meeting_id}/items/{item_id}
POST /review-meetings
POST /review-meetings/{meeting_id}/carried/{action_id}
POST /review-meetings/{meeting_id}/close
POST /review-meetings/{meeting_id}/items
POST /review-meetings/{meeting_id}/start
POST /review-meetings/{meeting_id}/summary/send
PUT /review-meetings/{meeting_id}/attendance
PUT /review-meetings/{meeting_id}/order
PUT /work-orders/{work_order_id}/match
""",
    "line_book.edit_general": """
PATCH /book/pages/{page_id}
POST /book/pages/{page_id}/archive
POST /book/pages/{page_id}/sections
POST /book/sections/{section_id}/revert
POST /plants/{plant_id}/book/pages
PUT /book/sections/{section_id}
""",
    "line_book.propose_change": """
PATCH /book/changes/{change_id}
POST /book/changes/{change_id}/comments
POST /book/changes/{change_id}/submit
POST /book/changes/{change_id}/withdraw
POST /book/sections/{section_id}/changes
""",
    "projects.post_status": """
POST /projects/{project_id}/status-posts
POST /projects/{project_id}/updates
""",
    "tickets.assign": """
POST /tickets/{ticket_id}/hand-off
POST /tickets/{ticket_id}/reassign
POST /tickets/{ticket_id}/route
PUT /tickets/{ticket_id}/assignees
PUT /tickets/{ticket_id}/owner
""",
    "tickets.comment": """
POST /department-work/{ticket_id}/decisions
POST /department-work/{ticket_id}/ppap-status
DELETE /ticket-attachments/{attachment_id}
POST /tickets/{ticket_id}/files
DELETE /tickets/{ticket_id}/links/{link_id}
POST /tickets/{ticket_id}/attachments
POST /tickets/{ticket_id}/comments
POST /tickets/{ticket_id}/links
""",
    "tickets.create": """
POST /plants/{plant_id}/department-work
POST /plants/{plant_id}/department-work/escalate
PUT /stops/{stop_id}/cause
POST /plants/{plant_id}/tickets/samples
POST /plants/{plant_id}/tickets
POST /review-meetings/{meeting_id}/actions
""",
}

#: own
OWN: dict[str | None, str] = {
    None: """
PUT /lines/{line_id}/alert-rules
POST /access/requests
POST /telemetry/web
POST /alerts/read
POST /alerts/read-all
PUT /alerts/preferences
DELETE /me/push-subscriptions
POST /me/push-subscriptions
POST /answers/{answer_id}/feedback
PUT /contribution/people/{person_id}/note
POST /security/sign-in-events
PUT /me/floor-settings
POST /lines/{line_id}/views
DELETE /lines/{line_id}/views/{view_id}
DELETE /focus
PUT /focus
PATCH /workspace/items/{item_id}
POST /change-requests/{cr_id}/close
POST /change-requests/{cr_id}/resubmit
POST /line-main/{item_id}/branch
POST /lines/{line_id}/change-requests
POST /workspace/items
POST /workspace/notes/import
POST /workspace/projects
PUT /lines/{line_id}/stewards/{user_id}/away
PUT /workspace/items/{item_id}/sharing
PUT /my-lines/weekly-summary
POST /my-team/one-on-one/{person_id}/met
PUT /my-team/one-on-one/{person_id}/notes
PUT /my-team/shared-notes/{leader_id}
PUT /my-team/weekly-note
DELETE /me/notifications
POST /me/inbox/{delivery_id}/read
PUT /me/inbox/state
PUT /me/notification-modes
PUT /me/notifications
POST /me/papercuts/seen
POST /papercuts
POST /me/onboarding/action/confirm
POST /me/onboarding/change-requests
POST /me/onboarding/confirm
POST /me/onboarding/numbers/seen
POST /me/onboarding/skip
DELETE /me/profile
PUT /me/lines
PUT /me/profile
POST /report-schedules/sends/{send_id}/retry
POST /report-schedules/subscriptions/{subscription_id}
PUT /report-schedules/subscriptions
DELETE /me/sidebar
PUT /me/sidebar
DELETE /ticket-views/{view_id}
POST /plants/{plant_id}/ticket-views
DELETE /ticket-comments/{comment_id}
PATCH /ticket-comments/{comment_id}
POST /ticket-notices/read
PUT /tickets/{ticket_id}/following
""",
}

#: rule (keyed by RULE_TEXT)
OWN_RULE: dict[str | None, str] = {
    "chat": """
POST /chat/slack/events
POST /chat/teams/messages
""",
    "collector": """
POST /collector/fleet/checkin
POST /collector/fleet/diagnostics/{request_id}
POST /collector/events
POST /collector/samples
POST /connections/{connection_id}/collector/browse
POST /connections/{connection_id}/collector/gaps
POST /connections/{connection_id}/collector/health
POST /connections/{connection_id}/collector/signals
POST /collector/heartbeat
""",
    "membership": """
DELETE /tenants/{tenant_id}/invites/{invite_id}
PATCH /tenants/{tenant_id}/members/{user_id}
DELETE /tenants/{tenant_id}/members/{user_id}
POST /invites/{token}/accept
POST /tenants
POST /tenants/{tenant_id}/invites
""",
    "oem": """
POST /oem/invites/redeem
POST /oem/orgs/{org_id}/field-stats/refresh
POST /oem/orgs/{org_id}/invites
POST /oem/orgs/{org_id}/products
POST /oem/orgs/{org_id}/publications
POST /oem/publications/{publication_id}/publish
POST /oem/publications/{publication_id}/versions
POST /oem/publications/{publication_id}/withdraw
""",
    "public": """
POST /public/case-study-approvals/{token}/approve
POST /public/case-study-approvals/{token}/request-changes
POST /public/it-review/{token}/decision
POST /public/it-review/{token}/questions
POST /public/unsubscribe
POST /public/report-schedules/link
POST /public/roi
POST /public/roi/pdf
POST /public/guest/{token}/comments
POST /public/sandbox
POST /public/sandbox/ask
""",
    "reads": """
POST /known-names/check
POST /answers/check
POST /assets/preview
POST /parts/availability
POST /cad/check
POST /cad/suggest
POST /copilot/ask
POST /derived-stops/find
POST /fault-history/explain
POST /machines/{machine_id}/fault-trace/explain
POST /machines/{machine_id}/fault-trace/watch
POST /lines/{line_id}/input-checks
POST /kpi-library/custom/preview
POST /kpis/preview
POST /lines/{line_id}/layout-import/preview
POST /machines/{machine_id}/knowledge/suggest
POST /lines/{line_id}/ask
POST /plants/{plant_id}/loss-tree/changes/preview
POST /match
POST /migration/plan
POST /migration/projects/{project_id}/dry-run
POST /nameplate
POST /plants/{plant_id}/map/preview
POST /plc-changes/{change_id}/summary
POST /lines/{line_id}/pm/audit/summary
POST /machines/{machine_id}/pm/manual-suggestions
POST /process/parameters/{parameter_id}/explain
POST /payback/calculate
POST /machines/{machine_id}/retrofit/pack
POST /machines/{machine_id}/retrofit/pack/pdf
POST /risk/devices
POST /roadmap-scenarios/{scenario_id}/summary
POST /selection/match
POST /selection/requirement
POST /sourcing/on-order
POST /sourcing/rfqs/{rfq_id}/quotes/extract
POST /lines/{line_id}/table-import/preview
POST /machines/{machine_id}/troubleshoot
POST /verdict
POST /lines/{line_id}/what-changed/phrase
POST /work-orders/preview
POST /imports/recheck/{kind}/{import_id}
""",
    "record": """
POST /goal-periods
POST /goal-periods/{period_id}/close
POST /goal-periods/{period_id}/copy
POST /goals
POST /goals/{goal_id}/checkins
POST /goals/{goal_id}/respond
POST /goals/{goal_id}/split
PUT /goal-settings
PUT /goals/{goal_id}
POST /change-requests/{cr_id}/reviews
POST /lines/{line_id}/hub/adopt-suggestions
PUT /lines/{line_id}/stewards
DELETE /line-members/{member_id}
PATCH /line-members/{member_id}
POST /lines/{line_id}/members
POST /loss-tree/changes/{change_id}/decisions
POST /loss-tree/changes/{change_id}/submit
POST /loss-tree/changes/{change_id}/withdraw
POST /plants/{plant_id}/loss-tree/changes
POST /moc/{moc_id}/decisions
""",
    "staff": """
POST /admin/health/synthetic
POST /collector-fleet/releases
POST /collector-fleet/releases/{version}/halt
POST /collector-fleet/releases/{version}/pause
POST /collector-fleet/releases/{version}/resume
PUT /collector-fleet/releases/{version}/file/{part}
POST /collector-fleet/releases/{version}/promote
PUT /collector-fleet/{collector_id}/ring
DELETE /admin/lois/{loi_id}/link
POST /admin/lois
POST /admin/lois/{loi_id}/declined
POST /admin/lois/{loi_id}/expired
POST /admin/lois/{loi_id}/link
POST /admin/lois/{loi_id}/send
POST /admin/lois/{loi_id}/signed
PUT /admin/lois/{loi_id}
PUT /admin/lois/{loi_id}/notes
POST /oem/orgs
DELETE /admin/pipeline/prospects/{prospect_id}
DELETE /admin/pipeline/prospects/{prospect_id}/not-now
POST /admin/pipeline/import
POST /admin/pipeline/prospects
POST /admin/pipeline/prospects/{prospect_id}/draft
POST /admin/pipeline/prospects/{prospect_id}/not-now
POST /admin/pipeline/prospects/{prospect_id}/stage
PUT /admin/pipeline/prospects/{prospect_id}
PUT /admin/pipeline/prospects/{prospect_id}/links
""",
}


@dataclass(frozen=True)
class Rule:
    group: str                          # company | plant | floor | own | rule
    action: Optional[str] = None        # the matrix (or admin-only) action enforced for people
    why: Optional[str] = None           # for group "rule": a key of RULE_TEXT


def _build() -> dict[str, Rule]:
    out: dict[str, Rule] = {}
    for group, table in (("company", COMPANY), ("plant", PLANT), ("floor", FLOOR), ("own", OWN), ("rule", OWN_RULE)):
        for key, block in table.items():
            for route in filter(None, (line.strip() for line in block.splitlines())):
                if route in out:
                    raise ValueError(f"route listed twice in write_rules: {route}")
                out[route] = Rule(group, why=key) if group == "rule" else Rule(group, action=key)
    return out


RULES: dict[str, Rule] = _build()


def enforce_write_rules(request: Request, resolver: PermissionResolver = Depends(get_permission_resolver)) -> None:
    """App-wide. Reads, and writes with no action to check, return at once: no authentication, no database."""
    route = request.scope.get("route")
    path = getattr(route, "path", "")
    if request.method not in WRITE_METHODS or not path:
        return
    rule = RULES.get(f"{request.method} {path}")
    action = rule.action if rule else UNKNOWN_ACTION
    if action is None or permission_actions(getattr(route, "dependant", None)):   # the route checks for itself
        return
    if isinstance(resolver, DbPermissionResolver) and not get_settings().DATABASE_URL:
        return                                             # no database: there is no role to read
    authn = request.app.dependency_overrides.get(get_authenticator, get_authenticator)()
    principal = authn.authenticate(request)                # 401 as the route itself would
    if principal.kind == "service" or resolver.allowed(principal, action):
        return
    log.info("permission refused", extra={"permission": action, "tenant_id_checked": principal.tenant_id})
    request.state.principal = principal                    # the audit row of a refusal says who
    tenant_id_var.set(principal.tenant_id)
    note_change(request, permission=action, refused=True)
    raise forbidden(action)


__all__ = ["COMPANY", "FLOOR", "OWN", "OWN_RULE", "PLANT", "RULES", "RULE_TEXT", "Rule", "UNKNOWN_ACTION",
           "WRITE_METHODS", "enforce_write_rules"]
