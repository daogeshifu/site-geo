"""Validate server-side site audit data in all standalone export formats."""
import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from bs4 import BeautifulSoup
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/audit-sgeo/scripts/site_report.py"
spec = spec_from_file_location("site_report", SCRIPT)
module = module_from_spec(spec)
spec.loader.exec_module(module)
generate = module.generate


def record(kind):
    return {"url": "https://example.org/de/", "country": "DE", "target_locale": "de", "task_id": "task_37",
            "completed_at": "2026-12-01", "audit_report": {
                "kind": kind, "scoring_version": f"{kind}-v57", "score": 62.98, "score_range": [58, 78],
                "evidence_coverage": 0.801, "status": "good", "provisional": True, "sampled_pages": 1,
                "dimensions": [{"key": str(index), "label": f"维度 {index}", "weight": 1 / 6, "score": value}
                               for index, value in enumerate([87, 0, 98, 67, 89, 90.2])],
                "issues": [{"id": "C3", "label": "标题", "priority": "P2", "evidence": "缺少标题",
                            "recommendation": "补充标题", "acceptance_criteria": "有标题",
                            "urls": ["https://example.org/de/"]}, {"priority": "P0", "id": "C2"}],
                "checks": [{"id": "C3", "dimension": "5", "label": "标题", "status": "fail",
                            "max_points": 4, "evidence": "未找到", "recommendation": "补充标题"}],
                "pages": [{"url": "https://example.org/de/", "title": None, "page_type": "home",
                           "status_code": 200, "score": None}],
                "advisories": [{"label": "关键词", "status": "needs_input", "evidence": "请提供关键词"}],
            }}


@pytest.mark.parametrize("kind", ["seo", "geo"])
def test_audit_export_matches_server_without_reranking(tmp_path, kind):
    rec = record(kind)
    rec["audit_report"].update(snapshot_id="snapshot4", rules_hash="checksum", schema_version="1.0")
    if kind == "seo":
        rec["audit_report"]["issues"][0].update(owner_team="搜索团队", description="请整改")
        rec["audit_report"]["checks"][0].update(earned_points=0, measured_points=3.75)
    dest = tmp_path / "new"
    generate(rec, dest)
    assert json.loads((dest / f"{kind}.json").read_text()) == rec
    doc = BeautifulSoup((dest / "report.html").read_text(), "html.parser")
    assert "62.98" in doc.select_one(".stats").text and "80.1%" in doc.select_one(".stats").text
    assert rec["audit_report"]["scoring_version"] in doc.text and rec["task_id"] in doc.text
    assert "snapshot4" in doc.text and "checksum" in doc.text
    if kind == "seo":
        assert "请整改" in doc.select_one("#issues tbody").text and "搜索团队" in doc.text
        assert "已获分" in doc.select_one("#checks thead").text and "3.75" in doc.select_one("#checks tbody").text
    assert [td.text for td in doc.select("#issues tbody tr td:first-child")] == ["P2", "P0"]
    assert rec["url"] == doc.select_one("#issues a[target]")["href"]
    assert "维度 5" in doc.select_one("#checks tbody").text
    assert "请提供关键词" in doc.select_one("#advisories tbody").text
    assert "0.00" in doc.select_one(".overview").text
    assert doc.select_one("#pages tbody td:last-child").text == "—"
    assert len(ET.parse(dest / "radar.svg").findall(".//{*}circle")) == 6
    with ZipFile(dest / "issues.xlsx") as book:
        data = ET.fromstring(book.read("xl/charts/chart1.xml"))
        assert [float(v.text) for v in data.findall(".//{*}numCache/{*}pt/{*}v")] == [
            dim["score"] for dim in rec["audit_report"]["dimensions"]]
        issues = ET.fromstring(book.read("xl/worksheets/sheet2.xml"))
        assert issues.find(".//{*}autoFilter") is not None
        assert [issues.find(f'.//{{*}}c[@r="A{n}"]//{{*}}t').text for n in [3, 4]] == ["P2", "P0"]
    with pytest.raises(ValueError, match="非空"):
        generate(rec, dest)


def test_partial_and_untrusted_values(tmp_path):
    rec = record("seo")
    rec["url"] = "{=7+8}"
    report = rec["audit_report"]
    report.update(score=None, score_range=None, evidence_coverage=None, status="blocked", advisories=None)
    report["issues"][0].update(urls=["javascript:alert(5)"], evidence="=SUM(3,4)")
    report["dimensions"][0].update(label="</text><script>alert(4)</script>", score=None)
    report["pages"][0].update(title="<img onload=alert(1)>", url="data:text/html,bad")
    generate(rec, tmp_path)
    doc = BeautifulSoup((tmp_path / "report.html").read_text(), "html.parser")
    assert not doc.select("script,img,a[target]") and "暂无分数" in doc.text
    assert len(ET.parse(tmp_path / "radar.svg").findall(".//{*}circle")) == 5
    with ZipFile(tmp_path / "issues.xlsx") as book:
        assert "xl/charts/chart1.xml" not in book.namelist()
        for i in range(1, 6):
            xml = ET.fromstring(book.read(f"xl/worksheets/sheet{i}.xml"))
            assert not xml.findall(".//{*}f")


@pytest.mark.parametrize("field,value", [
    ("kind", "../elsewhere"), ("score", 200), ("score", float("nan")),
    ("sampled_pages", "{=7+9}"), ("evidence_coverage", 130),
])
def test_invalid_exports_fail_before_write(tmp_path, field, value):
    rec = record("geo")
    rec["audit_report"][field] = value
    with pytest.raises(ValueError):
        generate(rec, tmp_path / "new")
    assert not list(tmp_path.iterdir())
