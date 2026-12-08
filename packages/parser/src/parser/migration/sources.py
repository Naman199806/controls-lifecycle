"""The sources a plant migrates from, and how each one's export looks (field-mapping templates).

Every source card says what we take, how (file export, read-only API, read-only SQL, folder), and what
we never do: write back. Header words are compared as keys (lower case, letters and digits only), so
"Work Order ID" and "WORK_ORDER_ID" are the same column. Export layouts vary by version and by how the
site configured its system: the docs page of each source says "typical; verify on your version".
"""
from __future__ import annotations

from parser.assets.formats import GENERIC_FIELDS as ASSET_FIELDS
from parser.mes.formats import DOWNTIME_FIELDS, PRODUCTION_FIELDS
from parser.workorders.formats import GENERIC_FIELDS as WORK_ORDER_FIELDS

from .model import EntitySpec, Source, SourceProfile

ENTITIES: dict[str, EntitySpec] = {e.key: e for e in (
    EntitySpec("assets", "Assets (equipment master)", tuple(ASSET_FIELDS),
               (("external_id",), ("description", "manufacturer", "model"))),
    EntitySpec("work_orders", "Work orders (history)", tuple(WORK_ORDER_FIELDS),
               (("external_id",), ("opened_at",), ("asset_ref", "part_ref"))),
    EntitySpec("downtime", "Downtime events (MES)", tuple(DOWNTIME_FIELDS),
               (("start",), ("end", "duration_minutes"), ("machine_ref", "line_ref"))),
    EntitySpec("production", "Production counts (MES)", tuple(PRODUCTION_FIELDS),
               (("date", "start"), ("good", "total"), ("machine_ref", "line_ref"),
                ("ideal_cycle_seconds", "ideal_rate_per_hour"))),
    EntitySpec("process", "Process data (historian)", ("timestamp", "tag", "value", "unit"),
               (("timestamp",),), importable=False),
)}
IMPORTABLE: tuple[str, ...] = tuple(k for k, e in ENTITIES.items() if e.importable)

NEVER = "We never write back to {label}: no work orders, no asset edits, no status changes."
NEVER_PLANT = "We never write to {label} or to a PLC: copies of exports only."

# Generic header words per field, used after the source's own words (keys, priority order).
WORK_ORDER_SYNONYMS: dict[str, tuple[str, ...]] = {
    "external_id": ("workorderid", "workorder", "workordernumber", "wonumber", "wono", "wonum", "woid",
                    "ordernumber", "orderno", "id", "number"),
    "opened_at": ("createdat", "created", "createdon", "datecreated", "requestdate", "reportdate", "opened",
                  "openedat", "startdate", "date"),
    "closed_at": ("completedat", "completed", "completeddate", "completedate", "datecompleted", "closedat",
                  "closed", "finishdate", "enddate"),
    "asset_ref": ("asset", "assetid", "assetname", "equipment", "equipmentid", "machine", "assetnum"),
    "part_ref": ("part", "partnumber", "partno", "material", "item", "itemnum"),
    "description": ("title", "description", "summary", "problem", "workdescription"),
    "failure_code": ("failurecode", "problemcode", "causecode", "faultcode"),
    "downtime_minutes": ("downtimemin", "downtimeminutes", "downtimemins"),
    "downtime_hours": ("downtimehours", "downtimeh", "downtime"),
    "type": ("worktype", "type", "category", "maintenancetype", "priority"),
}
PROCESS_SYNONYMS: dict[str, tuple[str, ...]] = {
    "timestamp": ("timestamp", "time", "ts", "datetime", "date", "timeutc", "timestamputc"),
    "tag": ("tag", "tagname", "point", "pointname", "parameter", "name", "signal"),
    "value": ("value", "val", "reading", "pv"),
    "unit": ("unit", "units", "uom", "engunits"),
}


def _cmms(key: str, label: str, *, assets: SourceProfile | None = None,
          work_orders: SourceProfile | None = None, api_sync: str | None = None, sql: bool = False) -> Source:
    methods: tuple = ("file_export",) + (("read_only_api",) if api_sync else ()) + (("read_only_sql",) if sql else ())
    how = "CSV or Excel export from its reports" + (", or its read-only API with a scheduled re-sync" if api_sync
                                                     else "; repeat the export (or a watched folder) to stay current")
    return Source(key=key, label=label, group="cmms", entities=("assets", "work_orders"), methods=methods,
                  takes="Asset register (ids, names, makers, models, serials, locations) and work-order history.",
                  how=how, never=NEVER.format(label=label), doc=f"docs/migration/{key}.md",
                  profiles={"assets": assets or SourceProfile(), "work_orders": work_orders or SourceProfile()},
                  api_sync=api_sync)


def _mes(key: str, label: str, downtime: dict[str, tuple[str, ...]], production: dict[str, tuple[str, ...]],
         *, sql: bool = False) -> Source:
    methods: tuple = ("file_export",) + (("read_only_sql",) if sql else ())
    return Source(key=key, label=label, group="mes", entities=("downtime", "production"), methods=methods,
                  takes="Downtime events (start, end, machine, reason) and production counts per shift.",
                  how="Scheduled CSV report into a watched folder" + (", or allow-listed SELECT queries on its "
                                                                      "database" if sql else ""),
                  never=NEVER_PLANT.format(label=label), doc=f"docs/migration/{key}.md",
                  profiles={"downtime": SourceProfile(columns=downtime),
                            "production": SourceProfile(columns=production)})


def _historian(key: str, label: str, columns: dict[str, tuple[str, ...]]) -> Source:
    return Source(key=key, label=label, group="historian", entities=("process",), methods=("file_export",),
                  takes="Process values per tag over time (temperatures, pressures, speeds) for drift checks.",
                  how="Export a time range per machine to CSV (long: tag, time, value; or wide: one column per tag)",
                  never=NEVER_PLANT.format(label=label), doc=f"docs/migration/{key}.md",
                  profiles={"process": SourceProfile(columns=columns)}, handoff="/machines")


_SOURCES: tuple[Source, ...] = (
    _cmms("maximo", "IBM Maximo", assets=SourceProfile("maximo"), work_orders=SourceProfile("maximo")),
    _cmms("sap_pm", "SAP PM", assets=SourceProfile("sap_pm"), work_orders=SourceProfile("sap_pm")),
    _cmms("fiix", "Fiix", assets=SourceProfile("fiix"), work_orders=SourceProfile("fiix"), api_sync="fiix"),
    _cmms("maintainx", "MaintainX", api_sync="maintainx",
          assets=SourceProfile(columns={"external_id": ("assetid", "id"), "description": ("name", "assetname"),
                                        "location": ("location",), "parent": ("parentasset",)}),
          work_orders=SourceProfile(columns={"external_id": ("workorderid", "id"), "description": ("title",),
                                             "opened_at": ("createdat",), "closed_at": ("completedat",),
                                             "asset_ref": ("asset",), "type": ("categories", "category")})),
    _cmms("upkeep", "UpKeep",
          assets=SourceProfile(columns={"external_id": ("assetid", "id"), "description": ("assetname", "name"),
                                        "manufacturer": ("make", "manufacturer"), "serial": ("serial", "serialnumber"),
                                        "location": ("location",), "category": ("category",)}),
          work_orders=SourceProfile(columns={"external_id": ("workorderid", "workordernumber", "id"),
                                             "opened_at": ("createddate", "datecreated"),
                                             "closed_at": ("completeddate", "datecompleted"),
                                             "asset_ref": ("asset", "assetname")})),
    _cmms("limble", "Limble CMMS",
          assets=SourceProfile(columns={"external_id": ("assetid",), "description": ("assetname",),
                                        "location": ("location",)}),
          work_orders=SourceProfile(columns={"external_id": ("taskid",), "description": ("taskname",),
                                             "opened_at": ("createddate",), "closed_at": ("completeddate",),
                                             "asset_ref": ("assetname", "asset")})),
    _cmms("emaint", "eMaint",
          assets=SourceProfile(columns={"external_id": ("assetid", "assetno"), "description": ("description",)}),
          work_orders=SourceProfile(columns={"external_id": ("wonumber", "wono"), "opened_at": ("requestdate",),
                                             "closed_at": ("completedate",), "asset_ref": ("assetid", "assetno"),
                                             "type": ("worktype",)})),
    _cmms("infor_eam", "Infor EAM", sql=True,
          assets=SourceProfile(columns={"external_id": ("equipment", "equipmentcode"),
                                        "location": ("department", "location"), "category": ("class",),
                                        "parent": ("parentequipment",)}),
          work_orders=SourceProfile(columns={"external_id": ("workorder",), "opened_at": ("datereported",),
                                             "closed_at": ("datecompleted",), "asset_ref": ("equipment",),
                                             "type": ("type",)})),
    Source(key="spreadsheet", label="Spreadsheets and Access", group="spreadsheet",
           entities=("assets", "work_orders", "downtime", "production"), methods=("file_export",),
           takes="Whatever the sheet holds: asset lists, breakdown logs, shift counts.",
           how="Upload the .xlsx or .csv (Access: export the table to Excel first); map the columns once",
           never="We never write to or edit your sheets or databases: we read a copy.", doc="docs/migration/spreadsheet.md"),
    Source(key="sql_database", label="SQL database (behind Power BI)", group="sql",
           entities=("assets", "work_orders", "downtime", "production"), methods=("read_only_sql",),
           takes="The tables your Power BI reports already read: assets, work orders, downtime, counts.",
           how="The on-site collector runs allow-listed SELECT queries with a read-only login and uploads CSV",
           never="We never write: no INSERT, UPDATE, DELETE or DDL; SELECT only, allow-listed, read-only login.",
           doc="docs/migration/sql-database.md"),
    _mes("ignition", "Ignition (Inductive Automation)",
         {"machine_ref": ("equipment", "equipmentpath"), "reason_text": ("reason", "statename")},
         {"machine_ref": ("equipment",), "good": ("goodcount", "infeedcount")}, sql=True),
    _mes("factorytalk", "FactoryTalk (Rockwell Automation)",
         {"machine_ref": ("equipment", "asset"), "reason_text": ("reason", "eventreason")},
         {"good": ("goodcount", "goodparts"), "scrap": ("scrapcount", "wastecount")}),
    _mes("aveva", "AVEVA / Wonderware MES",
         {"machine_ref": ("equipment", "entity"), "reason_code": ("faultcode", "reasoncode"),
          "reason_text": ("description", "reasondescription")},
         {"machine_ref": ("entity", "equipment"), "good": ("goodqty", "good")}, sql=True),
    _mes("plex", "Plex (Rockwell Automation)",
         {"machine_ref": ("workcenter",)},
         {"machine_ref": ("workcenter",), "date": ("productiondate",), "shift_minutes": ("plannedminutes",)}),
    _mes("mes_generic", "Other MES (generic export)", {}, {}),
    _historian("pi", "AVEVA PI (OSIsoft PI)", {"tag": ("tag", "pointname"), "timestamp": ("timestamp",)}),
    _historian("canary", "Canary Historian", {"tag": ("tagname",), "timestamp": ("time", "timestamp")}),
    _historian("historian_csv", "Other historian (CSV)", {}),
    Source(key="plc_projects", label="PLC, robot and HMI projects", group="projects", entities=("devices",),
           methods=("file_export", "folder"),
           takes="Hardware lists and logic from L5X, AML, GX Works CSV, robot backups and HMI alarm lists.",
           how="Export from the engineering tool (or a backup folder) and upload; parsed on our side",
           never="We never connect to or write to a PLC, robot or HMI: exported copies only.",
           doc="docs/migration/plc-projects.md", handoff="/add-data"),
    Source(key="manuals", label="Manuals folder", group="manuals", entities=("documents",), methods=("folder",),
           takes="PDF manuals and spare-part lists, linked to the machines they describe.",
           how="Point the collector at the folder (or upload); parts tables are read and proposed for review",
           never="We never write to, move or delete files in your folder: we read copies.",
           doc="docs/migration/manuals.md", handoff="/add-data"),
)
SOURCES: dict[str, Source] = {s.key: s for s in _SOURCES}


def source_catalog() -> list[dict]:
    """Every source card, in display order, as plain JSON."""
    return [s.to_dict() for s in _SOURCES]


__all__ = ["ENTITIES", "IMPORTABLE", "PROCESS_SYNONYMS", "SOURCES", "WORK_ORDER_SYNONYMS", "source_catalog"]
