"""Offline SGEO replay uses the frozen projection, even after a scoring upgrade."""
import asyncio
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from bs4 import BeautifulSoup
import pytest

from app.services.audit.sgeo import SgeoAuditService
from app.services.reporting.audit_report import build_report


@pytest.fixture
def frozen(monkeypatch):
    scripts = Path(__file__).resolve().parents[1] / "skills/audit-sgeo/scripts"
    monkeypatch.syspath_prepend(str(scripts))
    import report
    from demo import example

    discovery, pages = example()
    audit = asyncio.run(SgeoAuditService().audit(
        discovery.url, discovery, page_evidence=pages, run_live_probes=False, feedback_lang="zh",
    ))
    s = audit.model_dump(mode="json")
    record = dict(sgeo=s, audit_report=build_report("sgeo", s, "batch-1"),
                  url=discovery.url, country="US", target_locale="en",
                  cached=False, completed_at="2026-05-01T00:00:00Z")
    monkeypatch.setattr(report, "legacy_catalog", lambda: pytest.fail("read local CSV for server task"))
    return record, report.generate


def test_server_rules_and_priorities_survive_upgrade(frozen, tmp_path):
    record, generate = frozen
    s, report = record["sgeo"], record["audit_report"]
    # Simulate a later scoring version and a different order/weight, including
    # a new ID with no local formatter, without consulting a live server.
    report["scoring_version"] = s["scoring_version"] = "onsite-sgeo-next"
    report["score"] = s["score"] = 41.23
    report["dimensions"].reverse()
    report["dimensions"][0]["label"] = "新版 <script>信任</script>"
    for d in report["dimensions"]:
        if d["key"] in ("access", "discovery"):
            d["weight"] = 0.195 if d["key"] == "access" else 0.155
            for part in [s, *s["pages"]]:
                part["dimensions"][d["key"]]["weight"] = d["weight"]
    report["issues"].reverse()
    first = report["issues"][0]
    first.update(priority="P1", recommendation="{=1+1}")
    record = json.loads(json.dumps(record).replace("SGEO-002", "SGEO-401"))
    output = tmp_path / "new"
    generate(record, output)

    doc = BeautifulSoup((output / "report.html").read_text(), "html.parser")
    assert "onsite-sgeo-next" in doc.text and "41.23" in doc.select_one(".stats").text and "batch-1" in doc.text
    assert "19.5%" in doc.select_one("#dim-access").text
    assert doc.select_one("#check-SGEO-401")
    assert doc.select_one(".cards b").text == report["dimensions"][0]["label"]
    assert len(doc.select("script")) == 1
    assert "{=1+1}" in doc.select_one("#rows tr").text
    assert doc.select_one("#rows tr")["data-priority"] == "P1"
    assert [r.text for r in doc.select("#rows tr code")] == [r["id"] for r in record["audit_report"]["issues"]]
    svg = ET.parse(output / "radar.svg")
    assert not svg.findall(".//{*}script")
    assert report["dimensions"][0]["label"] in svg.findtext("{*}desc")
    with ZipFile(output / "issues.xlsx") as book:
        overview = book.read("xl/worksheets/sheet1.xml").decode()
        assert "onsite-sgeo-next" in overview and "0.195" in overview and "batch-1" in overview
        table = ET.fromstring(book.read("xl/worksheets/sheet2.xml"))
        assert table.find(".//{*}f") is None
        assert first["id"] in "".join(table.findall(".//{*}row")[2].itertext())


def test_changed_dimension_keys_use_generic_renderer(frozen, tmp_path):
    record, generate = frozen
    record = json.loads(json.dumps(record).replace('"access"', '"crawl"'))
    output = tmp_path / "changed"
    generate(record, output)
    assert json.loads((output / "sgeo.json").read_text()) == record
    assert "batch-1" in (output / "report.html").read_text()
    assert len(ET.parse(output / "radar.svg").findall(".//{*}circle")) == 6


@pytest.mark.parametrize("bad", ["score", "dimension", "rule", "issue", "url"])
def test_reject_mismatched_task_projection(frozen, tmp_path, bad):
    record, generate = frozen
    report = record["audit_report"]
    if bad == "score":
        report["score"] += 1
    elif bad == "dimension":
        report["dimensions"][0]["weight"] = 0.4
    elif bad == "rule":
        report["checks"][0]["id"] = '"><script>'
    elif bad == "issue":
        report["issues"].pop()
    else:
        report["issues"][0]["urls"] = ["https://unrelated.example/"]
    with pytest.raises(ValueError):
        generate(record, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()
