"""Guard the directory ZIP boundary and exercise a clean, offline Codex user."""
import json
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
import yaml

from scripts.package_codex import build, MARKET
from app.services.audit.catalog import catalog_for


@pytest.fixture
def installed(tmp_path):
    plugin, client, market = build(tmp_path)
    with ZipFile(plugin) as archive:
        archive.extractall(tmp_path / "clean")
    return tmp_path / "clean", plugin, client, market


def test_codex_plugin_submission_and_local_install_match(installed, tmp_path):
    root, plugin, client, market = installed
    manifest = json.loads((root / ".codex-plugin/plugin.json").read_text())
    assert manifest["version"] == "1.1.0" and manifest["requires_local_executor"]
    assert manifest["skills"] == "./skills/" and "mcpServers" not in manifest
    info = manifest["interface"]
    assert 0 < len(info["displayName"]) <= 30 and 0 < len(info["shortDescription"]) <= 30
    assert len(set(info["defaultPrompt"])) == 3 and all(0 < len(v) <= 128 for v in info["defaultPrompt"])
    for image in ("logo", "composerIcon"):
        svg = ET.parse(root / info[image]).getroot()
        assert int(svg.attrib["width"]) == int(svg.attrib["height"]) >= 48
    for key in ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL"):
        assert info[key].startswith("https://www.idtcpack.com/")
    meta = yaml.safe_load((root / "skills/dtcpack-audit/SKILL.md").read_text().split("---\n")[1])
    assert meta["name"] == "dtcpack-audit" and meta["description"]
    listing = json.loads((market / ".agents/plugins/marketplace.json").read_text())
    assert listing["name"] == MARKET and listing["plugins"][0]["name"] == manifest["name"]
    local = market / listing["plugins"][0]["source"]["path"]
    with ZipFile(plugin) as archive:
        assert archive.testzip() is None
        for name in archive.namelist():
            assert not name.endswith(("run.py", ".env", ".pyc", ".zip", ".mcp.json", "hooks.json"))
            data = archive.read(name)
            assert data == (local / name).read_bytes()
            assert all(term not in data for term in (b"101.33.118.104", b"SGEO_API_TOKEN", b"/Users/", b"X-API-Token"))
    with ZipFile(client) as archive:
        assert archive.testzip() is None
        assert "dtcpack-client/bin/dtcpack-audit" in archive.namelist()
        assert "dtcpack-client/scripts/run.py" in archive.namelist()
    assert build(tmp_path / "again")[0].read_bytes() == plugin.read_bytes()


def execute(root, *args, stdlib=False, error=False):
    command = [sys.executable, "-BS" if stdlib else "-B",
               str(root / "skills/dtcpack-audit/scripts/audit_reports.py"), *args]
    result = subprocess.run(command, cwd=root.parent, timeout=12, text=True, capture_output=True)
    assert (result.returncode != 0) == error, result.stderr
    return result.stderr if error else result.stdout


def test_codex_default_example_and_replay(installed, tmp_path):
    root = installed[0]
    summary = json.loads(execute(root, "--example", "--summary", stdlib=True))
    assert len({r["snapshot_id"] for r in summary.values()}) == 1
    assert set(summary) == {"seo", "geo", "sgeo"}
    folder = tmp_path / "reports"
    execute(root, "--example", "--type", "all", "--out", folder)
    for name, details in summary.items():
        assert details["demo"] and details["sampled_pages"] == 3
        assert details["rules_hash"] == catalog_for(name)["rules_hash"]
        item = folder / name
        assert {p.name for p in item.iterdir()} == {"report.html", "radar.svg", "issues.xlsx", f"{name}.json"}
        assert "模拟示例" in (item / "report.html").read_text()
        ET.parse(item / "radar.svg")
        with ZipFile(item / "issues.xlsx") as xlsx:
            assert xlsx.testzip() is None
        replay = json.loads(execute(root, "--input", item / f"{name}.json", "--summary", stdlib=True))
        assert replay == {name: details}
    assert "非空" in execute(root, "--example", "--out", folder, error=True)


def test_codex_no_mixed_batches_or_incomplete_tasks(installed, tmp_path):
    root = installed[0]
    data = json.loads((root / "skills/dtcpack-audit/references/example.json").read_text())
    data["result"]["companion_reports"]["seo"]["snapshot_id"] = "different"
    path = tmp_path / "mismatch.json"
    path.write_text(json.dumps(data))
    assert "批次" in execute(root, "--input", path, "--summary", error=True)
    path.write_text('{"status":"running"}')
    assert "已完成" in execute(root, "--input", path, "--summary", error=True)
