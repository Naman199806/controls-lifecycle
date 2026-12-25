"""The MSI source and the build files (brief 277). WiX itself only runs in CI on Windows, so these tests read the source:
outbound-only, least privilege, clean uninstall, no secrets, and the files the build needs all exist."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

PKG = Path(__file__).resolve().parents[1] / "packaging"
ROOT = Path(__file__).resolve().parents[3]
NS = {"w": "http://wixtoolset.org/schemas/v4/wxs"}


@pytest.fixture(scope="module")
def wxs():
    return ET.parse(PKG / "collector.wxs").getroot()


def custom_actions(wxs):
    return {c.get("Id"): c for c in wxs.iter("{%s}CustomAction" % NS["w"])}


def test_msi_is_per_machine_with_upgrade_and_a_stable_upgrade_code(wxs):
    pkg = wxs.find("w:Package", NS)
    assert pkg.get("Scope") == "perMachine"
    assert re.fullmatch(r"[0-9A-F-]{36}", pkg.get("UpgradeCode"))
    assert wxs.find(".//w:MajorUpgrade", NS) is not None


def test_outbound_only_no_firewall_rule_no_listener(wxs):
    text = (PKG / "collector.wxs").read_text(encoding="utf-8")
    assert "Firewall" not in text.replace("no firewall exception", "")      # no FirewallException element or netsh rule
    assert "netsh" not in text and "listen" not in text.lower().replace("no listening port", "")
    for cmd in (c.get("ExeCommand") for c in custom_actions(wxs).values()):
        assert "advfirewall" not in cmd


def test_the_exe_registers_the_service_so_the_account_is_not_chosen_here(wxs):
    ca = custom_actions(wxs)
    assert "service install" in ca["ServiceInstall"].get("ExeCommand")
    assert ca["ServiceInstall"].get("Return") == "check"
    text = (PKG / "collector.wxs").read_text(encoding="utf-8")
    for bad in ("LocalSystem", "ObjectName", "Password", "NetworkService"):
        assert bad not in text
    # The service account is the virtual one, set in one place in service.py.
    svc = (Path(__file__).resolve().parents[1] / "src" / "collector" / "service.py").read_text(encoding="utf-8")
    assert 'SERVICE_ACCOUNT = rf"NT SERVICE\\{SERVICE_NAME}"' in svc


def test_every_custom_action_is_deferred_and_scheduled(wxs):
    ca = custom_actions(wxs)
    sequenced = {c.get("Action") for c in wxs.iter("{%s}Custom" % NS["w"])}
    assert set(ca) == sequenced
    assert all(c.get("Execute") == "deferred" and c.get("Impersonate") == "no" for c in ca.values())


def test_uninstall_removes_service_task_and_binaries_but_keeps_data_unless_purged(wxs):
    seq = {c.get("Action"): c.get("Condition") for c in wxs.iter("{%s}Custom" % NS["w"])}
    for a in ("ServiceRemove", "UpdateTaskDelete"):
        assert 'REMOVE~="ALL"' in seq[a] and "NOT UPGRADINGPRODUCTCODE" in seq[a]       # not on upgrade
    assert 'PURGE="1"' in seq["PurgeData"]
    data = next(c for c in wxs.iter("{%s}Component" % NS["w"]) if c.get("Id") == "DataFolder")
    assert data.get("Permanent") == "yes"
    assert [f for f in wxs.iter("{%s}RemoveFile" % NS["w"]) if f.get("Name") == "collector.exe.bak"]
    assert wxs.find(".//w:ServiceControl", NS).get("Stop") == "both"
    # Config, key and queue are never package files.
    sources = [f.get("Source") for f in wxs.iter("{%s}File" % NS["w"])]
    assert not [s for s in sources if re.search(r"\.(toml|dpapi|sqlite3)$", s) and "example" not in s]


def test_auto_update_is_a_daily_system_task_that_can_be_switched_off(wxs):
    create = custom_actions(wxs)["UpdateTaskCreate"].get("ExeCommand")
    assert "/SC DAILY" in create and "collector-updater.exe" in create
    seq = {c.get("Action"): c.get("Condition") for c in wxs.iter("{%s}Custom" % NS["w"])}
    assert "AUTOUPDATE" in seq["UpdateTaskCreate"]


def test_no_certificate_or_key_material_in_the_packaging_folder_or_gitignore_allows_it():
    bad = [p.name for p in PKG.iterdir() if p.suffix.lower() in {".pfx", ".p12", ".pem", ".key", ".snk", ".cer"}]
    assert not bad
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "*.pfx" in ignore


def test_build_files_exist_and_the_workflow_builds_the_msi():
    for name in ("collector.spec", "updater.spec", "collector.wxs", "collector.example.toml"):
        assert (PKG / name).exists(), name
    wf = (ROOT / ".github" / "workflows" / "collector-installer.yml").read_text(encoding="utf-8")
    assert "wix build" in wf and "collector.wxs" in wf and "updater.spec" in wf


def test_example_config_has_no_listener_and_no_key():
    raw = tomllib.loads((PKG / "collector.example.toml").read_text(encoding="utf-8"))
    assert not [k for k in raw if re.search(r"listen|bind|port|api_key$", k)]
    assert raw["api_url"].startswith("https://")


def test_the_msi_ships_the_release_public_keys_next_to_the_updater(wxs):
    sources = [f.get("Source") for f in wxs.iter("{%s}File" % NS["w"])]
    assert "packaging\\release-key.pub" in sources
    assert "release-key.pub" in (PKG / "installer.iss").read_text(encoding="utf-8")


def test_an_update_cut_by_power_loss_is_recovered_at_boot(wxs):
    ca = custom_actions(wxs)
    create = ca["RecoveryTaskCreate"].get("ExeCommand")
    assert "/SC ONSTART" in create and "--recover" in create
    assert "/Delete" in ca["RecoveryTaskDelete"].get("ExeCommand")


def test_the_purge_runs_while_its_working_folder_still_exists(wxs):
    """It starts in the program folder, which RemoveFiles deletes: later than that, Windows cannot run it (1721)."""
    custom = {c.get("Action"): c for c in wxs.iter("{%s}Custom" % NS["w"])}
    assert custom_actions(wxs)["PurgeData"].get("Directory") == "INSTALLFOLDER"
    assert custom["PurgeData"].get("After") == "ServiceRemove"          # after the service stopped writing there
    assert custom["ServiceRemove"].get("Before") == "RemoveFiles"


# ---- brief 337: installed on a real Windows PC, every week ---------------------------------------
def test_uninstall_removes_what_an_update_added_to_the_program_folder(wxs):
    """The updater keeps downloads and its state there; none of it is a package file, so the MSI would leave it."""
    action = custom_actions(wxs)["RemoveUpdaterFiles"].get("ExeCommand")
    for folder in ("updates", "update-state", "versions"):
        assert f'rmdir /s /q "[INSTALLFOLDER]{folder}"' in action
    seq = {c.get("Action"): c for c in wxs.iter("{%s}Custom" % NS["w"])}
    cond = seq["RemoveUpdaterFiles"].get("Condition")
    assert 'REMOVE~="ALL"' in cond and "NOT UPGRADINGPRODUCTCODE" in cond     # an upgrade keeps them
    assert seq["RemoveUpdaterFiles"].get("After") == "ServiceRemove"


def test_purge_also_removes_the_empty_company_folder(wxs):
    assert 'rmdir "[DataCompanyDir]."' in custom_actions(wxs)["PurgeData"].get("ExeCommand")


def test_the_installer_workflow_runs_weekly_and_on_packaging_changes_and_reports_failures():
    wf = (ROOT / ".github" / "workflows" / "collector-installer.yml").read_text(encoding="utf-8")
    assert re.search(r"schedule:\s*\n\s*- cron: \"[\d ]+\* \* [0-6]\"", wf)
    for path in ("services/collector/packaging/**", "services/collector/pyproject.toml",
                 ".github/workflows/collector-installer.yml"):
        assert wf.count(f'"{path}"') == 2, path                       # pull requests and main
    assert "tests/perf/nightly_issue.py" in wf
    assert "rig.py lifecycle" in wf and "rig.py soak" in wf
    assert not re.search(r"-----BEGIN|secrets\.", wf)                 # keys are made at run time
