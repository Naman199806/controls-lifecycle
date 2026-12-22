"""Make one invented plant's files, one of every kind Racklore reads (brief: from-zero test, Dec 2026).

    python scripts/sample_plant/make_files.py OUT_DIR

"Sample Juice Co., Line 3" is invented: no real plant, company or person. Every file is written from code with a
fixed seed, so the same run gives the same bytes, and ``truth.json`` records what each file holds (counts, totals,
catalog numbers) so a test can check what Racklore read against what was written.

Kinds: Rockwell L5X, Siemens TIA AML, Mitsubishi GX Works3 CSV, FANUC TP program + alarm history, ABB RAPID module,
MES production and downtime CSVs, CMMS asset and work-order exports, storeroom CSV, process-data CSV (wide),
WinCC alarm map + FactoryTalk alarm log, PM task list, a machine manual PDF with a fault-code table, a STEP model
of the filler, a DXF floor plan of the line.

The DXF needs ``ezdxf`` (installed with the parser package); every other file is standard library only.
"""
from __future__ import annotations

import csv
import io
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

import plant_plan
from model_step import sample_machine_step

SEED = 3
START = datetime(2026, 11, 2, 6, 0)          # Monday; 28 days of history
DAYS = 28
SHIFTS = [("A", 6, 14), ("B", 14, 22), ("C", 22, 30)]
LINE = "Juice line 3"
MACHINES = {"filler": "Filler", "capper": "Capper", "labeler": "Labeler", "palletizer": "Palletizer robot",
            "casepacker": "Case packer robot"}
IDEAL_CYCLE_S = 0.5                           # 120 bottles a minute at the filler
DOWN_REASONS = [("JAM", "Bottle jam at infeed star wheel", "filler", 8, 25),
                ("CAP-FEED", "Cap chute empty", "capper", 5, 15),
                ("LBL-SPLICE", "Label reel splice", "labeler", 4, 10),
                ("SRVO-062", "Robot servo battery alarm", "palletizer", 20, 60),
                ("AIR-LOW", "Low air pressure", "filler", 10, 30)]
PLANNED = [("CIP", "Clean in place", "filler", 45)]


def _csv(rows: list[list], delimiter: str = ",") -> str:
    buf = io.StringIO()
    csv.writer(buf, delimiter=delimiter, lineterminator="\r\n").writerows(rows)
    return buf.getvalue()


def make(out: Path) -> dict:
    rnd = random.Random(SEED)
    out.mkdir(parents=True, exist_ok=True)
    truth: dict = {"plant": "Sample Juice Co.", "line": LINE, "machines": list(MACHINES.values()), "files": {}}

    def put(name: str, text_or_bytes, **facts) -> None:
        p = out / name
        (p.write_bytes if isinstance(text_or_bytes, bytes) else lambda t: p.write_text(t, encoding="utf-8", newline=""))(text_or_bytes)
        truth["files"][name] = facts

    # ---- 1. Rockwell Studio 5000 L5X (filler controller) ---------------------------------------------------------
    mods = [("Local", "1756-L83E", "Local", "0"), ("ENET_2", "1756-EN2T/D", "Local", "2"),
            ("DI_3", "1756-IB16/A", "Local", "3"), ("DO_4", "1756-OB16E/A", "Local", "4"),
            ("AI_5", "1756-IF8/A", "Local", "5"), ("VFD_Infeed", "25B-D010N104", "ENET_2", "192.168.3.21")]
    tags = [("Filler_Running", "BOOL"), ("Filler_Faulted", "BOOL"), ("Good_Count", "DINT"), ("Reject_Count", "DINT"),
            ("Infeed_Speed_BPM", "REAL"), ("Product_Temp_C", "REAL")]
    m_xml = "\n".join(
        f'      <Module Name="{n}" CatalogNumber="{c}" Vendor="1" Major="1" Minor="1" ParentModule="{p}" ParentModPortId="1" '
        f'Inhibited="false" MajorFault="false"><EKey State="CompatibleModule"/><Ports><Port Id="1" Address="{a}" '
        f'Type="{"Ethernet" if "." in a else "ICP"}" Upstream="true"/></Ports></Module>' for n, c, p, a in mods)
    t_xml = "\n".join(f'      <Tag Name="{n}" TagType="Base" DataType="{t}" ExternalAccess="Read/Write"/>' for n, t in tags)
    put("L3_Filler.L5X", f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<!-- Invented plant (Sample Juice Co.), written by scripts/sample_plant/make_files.py. Not a customer file. -->
<RSLogix5000Content SchemaRevision="1.0" SoftwareRevision="33.01" TargetName="L3_Filler" TargetType="Controller" ContainsContext="false" ExportDate="Mon Nov 30 09:00:00 2026">
  <Controller Use="Target" Name="L3_Filler" ProcessorType="1756-L83E" MajorRev="33" MinorRev="11">
    <Modules>
{m_xml}
    </Modules>
    <Tags>
{t_xml}
    </Tags>
    <Programs>
      <Program Name="MainProgram" MainRoutineName="MainRoutine">
        <Routines>
          <Routine Name="MainRoutine" Type="RLL"><RLLContent>
            <Rung Number="0" Type="N"><Text><![CDATA[XIC(Filler_Running)XIO(Filler_Faulted)OTE(Infeed_Enable);]]></Text></Rung>
            <Rung Number="1" Type="N"><Text><![CDATA[XIC(Bottle_PE)ONS(PE_OS)ADD(Good_Count,1,Good_Count);]]></Text></Rung>
          </RLLContent></Routine>
        </Routines>
      </Program>
    </Programs>
  </Controller>
</RSLogix5000Content>
''', kind="rockwell_l5x", catalog_numbers=sorted(c for _, c, _, _ in mods), tags=[n for n, _ in tags])

    # ---- 2. Siemens TIA Portal AML (labeler) ---------------------------------------------------------------------
    s7 = [("PLC_Labeler", "6ES7 513-1AM03-0AB0", "CPU 1513-1 PN", 1), ("DI 16x24VDC BA_1", "6ES7 521-1BH10-0AA0", "DI 16x24VDC BA", 2),
          ("DQ 16x24VDC/0.5A BA_1", "6ES7 522-1BH10-0AA0", "DQ 16x24VDC/0.5A BA", 3), ("AI 4xU/I/RTD/TC ST_1", "6ES7 531-7QD00-0AB0", "AI 4xU/I/RTD/TC ST", 4)]
    items = "\n".join(f'''          <InternalElement Name="{n}" ID="m-{i:04d}">
            <Attribute Name="OrderNumber" AttributeDataType="xs:string"><Value>{o}</Value></Attribute>
            <Attribute Name="FirmwareVersion" AttributeDataType="xs:string"><Value>V3.0</Value></Attribute>
            <Attribute Name="PositionNumber" AttributeDataType="xs:int"><Value>{pos}</Value></Attribute>
            <Attribute Name="TypeName"><Value>{t}</Value></Attribute>
            <RoleRequirements RefBaseRoleClassPath="AutomationProjectConfigurationRoleClassLib/DeviceItem" />
          </InternalElement>''' for i, (n, o, t, pos) in enumerate(s7, start=101))
    put("L3_Labeler.aml", f'''<?xml version="1.0" encoding="utf-8"?>
<!-- Invented plant (Sample Juice Co.), written by scripts/sample_plant/make_files.py. Not a customer file. -->
<CAEXFile FileName="L3_Labeler.aml" SchemaVersion="2.15" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <AdditionalInformation AutomationMLVersion="2.0" />
  <AdditionalInformation><WriterHeader><WriterName>TIA Portal</WriterName><WriterVersion>V19</WriterVersion></WriterHeader></AdditionalInformation>
  <InstanceHierarchy Name="Juice_Line3">
    <InternalElement Name="Juice_Line3" ID="p-0001">
      <Attribute Name="Type"><Value>Project</Value></Attribute>
      <InternalElement Name="S7-1500 station_1" ID="d-0100">
        <RoleRequirements RefBaseRoleClassPath="AutomationProjectConfigurationRoleClassLib/Device" />
        <InternalElement Name="Rack_0" ID="r-0100">
          <Attribute Name="TypeName"><Value>Rail</Value></Attribute>
          <RoleRequirements RefBaseRoleClassPath="AutomationProjectConfigurationRoleClassLib/Rack" />
{items}
        </InternalElement>
      </InternalElement>
    </InternalElement>
  </InstanceHierarchy>
</CAEXFile>
''', kind="siemens_aml", order_numbers=[o for _, o, _, _ in s7])

    # ---- 3. Mitsubishi GX Works3 module configuration (capper) ---------------------------------------------------
    gx = [["GX Works3 Module Configuration (invented plant, Sample Juice Co.)"], ["Project: L3_CAPPER", "", "", "", ""],
          ["", "", "", "", ""], ["Slot", "Module Type", "Model Name", "Points", "Start XY"], ["CPU", "CPU", "R08CPU", "", ""],
          ["0", "Input", "RX42C4", "64", "X0000"], ["1", "Output", "RY42NT2P", "64", "Y0040"],
          ["2", "Intelligent", "RJ71EN71", "32", "X0080"], ["3", "Intelligent", "RD62P2", "32", "X00A0"]]
    put("L3_Capper_modules.csv", _csv(gx), kind="mitsubishi_gx", models=["R08CPU", "RX42C4", "RY42NT2P", "RJ71EN71", "RD62P2"])

    # ---- 4. FANUC robot: TP program (ASCII) + alarm history ------------------------------------------------------
    put("PALLET_L3.LS", """/PROG  PALLET_L3
/ATTR
OWNER		= MNEDITOR;
COMMENT		= "Line 3 pallet";
PROG_SIZE	= 812;
FILE_NAME	= ;
VERSION		= 0;
LINE_COUNT	= 6;
DEFAULT_GROUP	= 1,*,*,*,*;
/APPL
/MN
   1:  UFRAME_NUM=1 ;
   2:  UTOOL_NUM=2 ;
   3:J P[1:Home] 100% FINE    ;
   4:  WAIT DI[101:Case at pick]=ON    ;
   5:L P[2:Pick] 1500mm/sec CNT50    ;
   6:  DO[105:Gripper close]=ON ;
/POS
/END
""", kind="fanuc_tp", program="PALLET_L3")
    alarms = [["Date/Time", "Code", "Severity", "Message"]]
    codes = [("SRVO-062", "SERVO", "BZAL alarm (Group:1 Axis:3)"), ("MOTN-017", "STOP", "Limit error (G:1^2 A:1 Hex)"),
             ("SRVO-050", "SERVO", "Collision Detect alarm (G:1 A:2)"), ("INTP-105", "WARN", "Run request failed")]
    t = START
    n_alarms = 0
    while t < START + timedelta(days=DAYS):
        t += timedelta(minutes=rnd.randint(300, 1400))
        c = rnd.choice(codes)
        alarms.append([t.strftime("%Y-%m-%d %H:%M:%S"), *c])
        n_alarms += 1
    put("PALLET_L3_alarm_history.csv", _csv(alarms), kind="robot_alarm_csv", rows=n_alarms)

    # ---- 5. ABB RAPID module (case packer) ------------------------------------------------------------------------
    put("CasePack_L3.mod", """MODULE CasePack_L3
    ! Invented plant (Sample Juice Co.). Not a customer file.
    CONST robtarget pHome:=[[600,0,800],[0,0,1,0],[0,0,0,0],[9E9,9E9,9E9,9E9,9E9,9E9]];
    PERS tooldata tGripper:=[TRUE,[[0,0,150],[1,0,0,0]],[3,[0,0,60],[1,0,0,0],0,0,0]];
    PROC main()
        MoveJ pHome, v1000, fine, tGripper;
        WaitDI diCaseReady, 1;
        SetDO doVacuumOn, 1;
    ENDPROC
ENDMODULE
""", kind="abb_rapid", module="CasePack_L3")

    # ---- 6/7. MES production (per shift) and downtime ------------------------------------------------------------
    prod = [["Date", "Shift", "Line", "Shift Start", "Shift End", "Good", "Scrap", "Ideal Cycle Time (s)"]]
    down = [["Start Time", "End Time", "Machine", "Line", "Reason Code", "Reason", "Category"]]
    good_total = scrap_total = 0
    stops = 0
    down_min = 0
    for d in range(DAYS):
        day = START + timedelta(days=d)
        for sh, h0, h1 in SHIFTS:
            s0 = day.replace(hour=0) + timedelta(hours=h0)
            avail = 480
            for _ in range(rnd.randint(1, 4)):
                code, text, m, lo, hi = rnd.choice(DOWN_REASONS)
                a = s0 + timedelta(minutes=rnd.randint(10, 400))
                dur = rnd.randint(lo, hi)
                down.append([a.strftime("%Y-%m-%d %H:%M"), (a + timedelta(minutes=dur)).strftime("%Y-%m-%d %H:%M"),
                             MACHINES[m], LINE, code, text, "Unplanned"])
                stops += 1
                down_min += dur
                avail -= dur
            good = int(max(avail, 0) * 60 / IDEAL_CYCLE_S * rnd.uniform(0.78, 0.9))
            scrap = int(good * rnd.uniform(0.005, 0.02))
            good_total += good
            scrap_total += scrap
            e = s0 + timedelta(hours=8)
            prod.append([day.strftime("%Y-%m-%d"), sh, LINE, f"{h0 % 24:02d}:00", f"{h1 % 24:02d}:00", good, scrap, IDEAL_CYCLE_S])
        if d % 7 == 6:                                                                          # weekly CIP
            a = day.replace(hour=5, minute=0)
            down.append([a.strftime("%Y-%m-%d %H:%M"), (a + timedelta(minutes=45)).strftime("%Y-%m-%d %H:%M"),
                         MACHINES["filler"], LINE, "CIP", "Clean in place", "Planned"])
    put("MES_L3_production_Nov2026.csv", _csv(prod), kind="mes_production", rows=len(prod) - 1, good=good_total, scrap=scrap_total)
    put("MES_L3_downtime_Nov2026.csv", _csv(down), kind="mes_downtime", rows=len(down) - 1, unplanned_stops=stops,
        unplanned_minutes=down_min)

    # ---- 8. CMMS asset register (Maximo-style) --------------------------------------------------------------------
    assets = [["ASSETNUM", "DESCRIPTION", "MANUFACTURER", "MODEL", "LOCATION", "PRIORITY"],
              ["JL3-FIL-01", "Rotary filler 40 valve", "Krones", "Modulfill VFS", "LINE3", "1"],
              ["JL3-FIL-PLC", "Filler PLC ControlLogix L83E", "Allen-Bradley", "1756-L83E", "LINE3", "1"],
              ["JL3-CAP-01", "Capper 12 head", "Zalkin", "CA12", "LINE3", "1"],
              ["JL3-CAP-PLC", "Capper PLC iQ-R", "Mitsubishi Electric", "R08CPU", "LINE3", "2"],
              ["JL3-LBL-01", "Wraparound labeler", "Krones", "Contiroll", "LINE3", "2"],
              ["JL3-LBL-PLC", "Labeler PLC S7-1500", "Siemens", "6ES7 513-1AM03-0AB0", "LINE3", "2"],
              ["JL3-PAL-ROB", "Palletizer robot M-410iC", "FANUC", "M-410iC/185", "LINE3", "1"],
              ["JL3-CPK-ROB", "Case packer robot IRB 460", "ABB", "IRB 460", "LINE3", "2"],
              ["JL3-VFD-INF", "Infeed conveyor VFD", "Allen-Bradley", "25B-D010N104", "LINE3", "3"]]
    put("maximo_assets_LINE3.csv", _csv(assets), kind="cmms_assets", rows=len(assets) - 1)

    # ---- 9. CMMS work orders (Maximo-style) ----------------------------------------------------------------------
    wo = [["WONUM", "REPORTDATE", "ACTFINISH", "ASSETNUM", "WORKTYPE", "FAILURECODE", "DESCRIPTION", "DOWNTIME"]]
    for i in range(24):
        d = START + timedelta(days=rnd.randint(0, DAYS - 1), hours=rnd.randint(6, 20))
        code, text, m, lo, hi = rnd.choice(DOWN_REASONS)
        asset = {"filler": "JL3-FIL-01", "capper": "JL3-CAP-01", "labeler": "JL3-LBL-01",
                 "palletizer": "JL3-PAL-ROB"}[m]
        dur = rnd.randint(lo, hi)
        wo.append([f"WO-{31000 + i}", d.strftime("%m/%d/%Y %H:%M"), (d + timedelta(minutes=dur)).strftime("%m/%d/%Y %H:%M"),
                   asset, "CM", code, text, f"{dur / 60:.2f}"])
    for i in range(4):
        d = START + timedelta(days=7 * i + 6, hours=5)
        wo.append([f"WO-{31100 + i}", d.strftime("%m/%d/%Y %H:%M"), (d + timedelta(hours=1)).strftime("%m/%d/%Y %H:%M"),
                   "JL3-FIL-01", "PM", "", "Weekly filler valve inspection", "0"])
    put("maximo_workorders_LINE3.csv", _csv(wo), kind="cmms_workorders", rows=len(wo) - 1)

    # ---- 10. Storeroom -------------------------------------------------------------------------------------------
    store = [["Part Number", "Description", "Mfr", "On Hand", "Bin", "Min", "Unit Cost"],
             ["1756-IB16/A", "16pt 24VDC input", "Allen-Bradley", "1", "C-02-01", "1", "$412.00"],
             ["1756-EN2T/D", "EtherNet/IP bridge", "Allen-Bradley", "0", "C-02-02", "1", "1,890.00"],
             ["6ES7 521-1BH10-0AA0", "DI 16x24VDC BA", "Siemens", "2", "C-03-01", "1", "185.00"],
             ["RX42C4", "64pt DC input", "Mitsubishi Electric", "1", "C-04-01", "1", "320.00"],
             ["A06B-6114-K504", "Servo amp battery kit", "FANUC", "3", "R-01-01", "2", "95.00"],
             ["25B-D010N104", "PowerFlex 525 4kW", "Allen-Bradley", "1", "D-01-01", "1", "980.00"]]
    put("storeroom_LINE3.csv", _csv(store), kind="storeroom", rows=len(store) - 1)

    # ---- 11. Process data (wide), filler, one sample a minute for 3 days ----------------------------------------
    proc = [["Timestamp", "Product Temp [degC]", "Fill Pressure [bar]", "Infeed Speed [bpm]"]]
    for i in range(3 * 24 * 60):
        t = START + timedelta(minutes=i)
        proc.append([t.strftime("%Y-%m-%d %H:%M:%S"), f"{4 + rnd.gauss(0, 0.4):.2f}", f"{2.1 + rnd.gauss(0, 0.05):.3f}",
                     f"{120 + rnd.gauss(0, 3):.1f}"])
    put("filler_process_L3.csv", _csv(proc), kind="process_wide", rows=len(proc) - 1, parameters=3,
        samples=3 * (len(proc) - 1))

    # ---- 12. HMI: WinCC alarm map + FactoryTalk alarm log (labeler) ---------------------------------------------
    amap = [["ID", "Name", "Alarm text [en-US]", "Class", "Trigger tag", "Trigger bit", "Acknowledgement tag"],
            ["1", "Alarm_Splice", "Label reel splice", "Errors", "DB_Alarms.Word1", "0", ""],
            ["2", "Alarm_Glue", "Glue temperature low", "Errors", "DB_Alarms.Word1", "1", ""],
            ["3", "Alarm_Door", "Guard door open", "Warnings", "DB_Alarms.Word1", "2", ""],
            ["4", "Alarm_Air", "Low air pressure", "Errors", "DB_Alarms.Word1", "3", ""]]
    put("labeler_wincc_alarms.csv", _csv(amap), kind="hmi_alarm_map", rows=len(amap) - 1)
    log = [["Date", "Time", "Msg Number", "Message", "Transition"]]
    n_events = 0
    t = START
    while t < START + timedelta(days=7):
        t += timedelta(minutes=rnd.randint(60, 400))
        num, msg = rnd.choice([(1, "Label reel splice"), (2, "Glue temperature low"), (4, "Low air pressure")])
        for tr, off in (("In", 0), ("Ack", 1), ("Out", rnd.randint(3, 15))):
            tt = t + timedelta(minutes=off)
            log.append([tt.strftime("%m/%d/%Y"), tt.strftime("%H:%M:%S"), str(num), msg, tr])
        n_events += 1
    put("labeler_alarm_log.csv", _csv(log), kind="hmi_alarm_log", alarms=n_events, rows=len(log) - 1)

    # ---- 13. PM task list --------------------------------------------------------------------------------------
    pm = [["machine", "title", "kind", "interval_days", "interval_hours", "failure_mode", "fault_codes", "task_id", "last_done"],
          ["Filler", "Inspect filling valves", "inspect", "7", "", "Valve leak", "", "PM-3001", "2026-11-23"],
          ["Capper", "Replace capping chucks", "replace", "90", "", "Loose caps", "CAP-FEED", "PM-3002", "2026-10-01"],
          ["Labeler", "Clean glue roller", "clean", "1", "", "Label skew", "LBL-SPLICE", "PM-3003", "2026-11-29"],
          ["Palletizer robot", "Replace servo batteries", "replace", "365", "", "Lost mastering", "SRVO-062", "PM-3004", "2025-12-15"]]
    put("pm_tasks_LINE3.csv", _csv(pm), kind="pm_tasks", rows=len(pm) - 1)

    # ---- 14. Machine manual PDF with a fault-code table ----------------------------------------------------------
    manual = ("Sample Juice Co. filler, operator manual (invented)\n\nFault codes\n\n"
              "Code  Description  Remedy\n"
              "F101  Bottle jam at infeed star wheel  Clear jam, check guide rails\n"
              "F102  Low air pressure  Check compressor and regulator, min 6 bar\n"
              "F103  Product temperature high  Check chiller, product must be under 6 degC\n"
              "F104  Valve not closing  Replace valve seal kit\n")
    put("filler_manual.pdf", _pdf(manual), kind="manual_pdf", fault_codes=["F101", "F102", "F103", "F104"])

    # ---- 15. Machine 3D model (STEP) for the filler (brief 314) --------------------------------------------------
    put("SAMPLE_filler.step", sample_machine_step(), kind="machine_model", machine="Filler")

    # ---- 16. Floor plan of the line (DXF, briefs 308 and 315) ----------------------------------------------------
    truth["files"].update(_floor_plan(out))
    # ---- 15. the whole plant's floor plan (CAD), for the plant map ------------------------------------------------
    put(plant_plan.FILE_NAME, plant_plan.write(out).read_bytes(), kind="plant_plan",
        lines=[name for name, *_ in plant_plan.LINES])

    (out / "truth.json").write_text(json.dumps(truth, indent=1), encoding="utf-8")
    return truth


def _floor_plan(out: Path) -> dict:
    """The SAMPLE floor plan the CAD import reads, with fixed DXF metadata so a rerun gives the same bytes."""
    import ezdxf
    from parser.cad_plan import write_sample_floor_plan

    before = ezdxf.options.write_fixed_meta_data_for_testing
    ezdxf.options.write_fixed_meta_data_for_testing = True
    try:
        plan = write_sample_floor_plan(out)
    finally:
        ezdxf.options.write_fixed_meta_data_for_testing = before
    return {plan["file"]: {"kind": "floor_plan", "machines": plan["machines"], "conveyors": plan["conveyors"]}}


def _pdf(text: str) -> bytes:
    """A small, valid one-page PDF with the text (Helvetica), no dependencies."""
    lines = text.split("\n")
    body = "BT /F1 10 Tf 50 780 Td 14 TL " + " ".join(
        "(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for ln in lines) + " ET"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            b"<< /Length %d >>\nstream\n" % len(body) + body.encode("latin-1") + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return bytes(out)


if __name__ == "__main__":
    t = make(Path(sys.argv[1] if len(sys.argv) > 1 else "sample_plant_files"))
    for name, facts in t["files"].items():
        print(f"{name:40s} {facts['kind']}")
