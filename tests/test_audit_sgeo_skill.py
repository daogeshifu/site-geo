"""Exercise the project skill against the actual SGEO engine, without a live site."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from bs4 import BeautifulSoup
import pytest

from app.services.audit.sgeo import DIMENSIONS, RULES, SgeoAuditService
from test_geo_audit import discovery

SKILL = Path(__file__).resolve().parents[1] / "skills" / "audit-sgeo"
SCRIPT = SKILL / "scripts" / "run.py"


def run_cli(folder, *args, success=True):
    result = subprocess.run([sys.executable, "-B", str(SCRIPT), *args, "--out", str(folder)],
                            cwd=folder.parent, capture_output=True, text=True, timeout=30)
    assert (result.returncode == 0) == success, result.stderr
    return result.stderr


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    dest = tmp_path_factory.mktemp("skill") / "sample"
    run_cli(dest, "--demo")
    return dest


def test_skill_outputs_match_engine_and_each_other(demo):
    rec = json.loads((demo / "sgeo.json").read_text())
    s = rec["sgeo"]
    assert rec["demo"] and s["status"] == "blocked" and s["provisional"]
    assert s["scoring_version"] == SgeoAuditService.SCORING_VERSION
    doc = BeautifulSoup((demo / "report.html").read_text(), "html.parser")
    assert len(doc.select(".overview tbody tr")) == len(DIMENSIONS) == 6
    assert doc.select_one("#rows tr.P0, #rows tr .P0").text == "P0"
    assert "SGEO-008" in doc.select_one("#rows tr").text
    assert "SGEO-011" not in doc.select_one("#rows").text
    assert "SGEO-011" in doc.select_one("details.panel").text
    assert len(doc.select("#rows tr")) == len(s["issues"])
    assert f'{s["score"]:.2f}' in doc.select_one(".stats").text
    svg = ET.parse(demo / "radar.svg")
    assert len(svg.findall(".//{*}circle")) == 6
    values = [s["dimensions"][key]["score"] for key in DIMENSIONS]
    assert all(f"{v:.2f}" in "".join(svg.getroot().itertext()) for v in values)
    with ZipFile(demo / "issues.xlsx") as book:
        chart = ET.fromstring(book.read("xl/charts/chart1.xml"))
        assert [float(v.text) for v in chart.findall(".//{*}numCache/{*}pt/{*}v")] == values
        for index, size in ((2, len(s["issues"])), (3, s["coverage"]["unknown_checks"]),
                            (4, len(s["pages"]) * len(RULES)), (5, len(RULES)), (6, 6)):
            xml = ET.fromstring(book.read(f"xl/worksheets/sheet{index}.xml"))
            assert len(xml.findall(".//{*}row")) == size + 2
            assert xml.find(".//{*}autoFilter") is not None


def test_replay_accepts_api_envelope_and_preserves_original(demo, tmp_path):
    rec = json.loads((demo / "sgeo.json").read_text())
    src = tmp_path / "task.json"
    dest = tmp_path / "out"
    src.write_text(json.dumps({"success": True, "data": {"result": {"sgeo": rec["sgeo"]},
                      "status": "completed", "url": rec["url"], "llm": {"api_key": "omit-me"}}}))
    run_cli(dest, "--input", str(src))
    assert json.loads((dest / "sgeo.json").read_text())["sgeo"] == rec["sgeo"]
    assert "omit-me" not in (dest / "sgeo.json").read_text()
    assert "非空" in run_cli(dest, "--input", str(src), success=False)
    run_cli(tmp_path / "again", "--input", str(demo / "sgeo.json"))
    for filename in ("radar.svg", "report.html", "sgeo.json"):
        assert (tmp_path / "again" / filename).read_bytes() == (demo / filename).read_bytes()


@pytest.mark.parametrize("bad", ["version", "points", "weight", "score", "page", "blockers"])
def test_invalid_results_never_publish(demo, tmp_path, bad):
    s = json.loads((demo / "sgeo.json").read_text())["sgeo"]
    if bad == "version":
        s["scoring_version"] = "onsite-sgeo-v2"
    elif bad == "points":
        s["dimensions"]["trust"]["checks"][0]["max_points"] += 1
    elif bad == "weight":
        s["dimensions"]["access"]["weight"] = 0.3
    elif bad == "score":
        s["score"] += 0.02
    elif bad == "page":
        s["pages"].pop()
    else:
        s["blockers"] = []
    src = tmp_path / "invalid.json"
    src.write_text(json.dumps(s))
    run_cli(tmp_path / "out", "--input", str(src), success=False)
    assert not (tmp_path / "out").exists()


def test_missing_evidence_is_not_zero_or_a_finding(tmp_path):
    s = asyncio.run(SgeoAuditService().audit("https://example.com/", discovery(), page_evidence=[]))
    src = tmp_path / "empty.json"
    src.write_text(s.model_dump_json())
    dest = tmp_path / "empty"
    run_cli(dest, "--input", str(src))
    doc = BeautifulSoup((dest / "report.html").read_text(), "html.parser")
    assert not doc.select("#rows tr, svg circle")
    assert "暂无可评分证据" in doc.select_one(".stats").text
    assert "xl/charts/chart1.xml" not in ZipFile(dest / "issues.xlsx").namelist()


def test_import_escapes_untrusted_text(demo, tmp_path):
    rec = json.loads((demo / "sgeo.json").read_text())
    rec["url"] = '<script>alert("label")</script>'
    rec["sgeo"]["pages"][0]["url"] = "=1+1"
    src = tmp_path / "text.json"
    src.write_text(json.dumps(rec))
    dest = tmp_path / "text"
    run_cli(dest, "--input", str(src))
    doc = BeautifulSoup((dest / "report.html").read_text(), "html.parser")
    assert len(doc.select("script")) == 1 and rec["url"] in doc.h1.text
    with ZipFile(dest / "issues.xlsx") as book:
        assert b"<f>" not in book.read("xl/worksheets/sheet4.xml")


def test_task_mode_calls_sgeo_with_market_and_polls(monkeypatch):
    import importlib.util
    import io

    spec = importlib.util.spec_from_file_location("sgeo_runner", SCRIPT)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    requests = []

    def request(req, timeout):
        requests.append(req)
        status = "running" if req.data else "completed"
        return io.BytesIO(json.dumps({"success": True, "data": {"task_id": "demo", "status": status}}).encode())

    monkeypatch.setattr(runner, "build_opener", lambda *a: SimpleNamespace(open=request))
    monkeypatch.setattr(runner.time, "sleep", lambda n: None)
    monkeypatch.delenv("SGEO_API_TOKEN", raising=False)
    args = SimpleNamespace(task=None, url="https://example.com/de/", country="DE", locale="de", max_pages=10)
    assert runner.api_task(args, "https://service.example.com")["status"] == "completed"
    body = json.loads(requests[0].data)
    assert body["task_type"] == "site_geo_audit" and body["full_audit"]
    assert body["target_locale"] == "de" and body["country"] == "DE"
    assert requests[1].full_url.endswith("/api/v1/tasks/demo")
    args.task = "demo"
    runner.api_task(args, "https://service.example.com")
    assert requests[2].full_url.endswith("/api/v1/public/reports/demo")


def test_offline_share_report_demo_sections_and_evidence(demo):
    record = json.loads((demo / "sgeo.json").read_text())
    sgeo = record["sgeo"]
    doc = BeautifulSoup((demo / "report.html").read_text(), "html.parser")
    assert [tag.text for tag in doc.select("#report-issues th")] == [
        "检查事项", "优先级", "发现的问题", "SEO / GEO 影响", "修复建议"]
    assert not doc.select("script[src], link[rel=stylesheet], iframe, img[src]")
    assert "模拟示例" in doc.select_one(".head").text
    assert "AI 增强版" not in doc.text
    assert len(doc.select(".chips a")) == len(doc.select(".cards article")) == 6
    assert len(doc.select(".radar circle")) == 6
    assert len(doc.select(".matrix tbody tr")) == 31
    assert len(doc.select("#report-pages .page")) == len(sgeo["pages"])
    assert len(doc.select("#inventory tr")) == len(sgeo["pages"])
    assert len(doc.select(".page-metric")) == 6 * len(sgeo["pages"])
    assert "SGEO-011" not in doc.select_one("#rows").text
    assert doc.select_one("#check-SGEO-011 .tag").text == "待核验"
    assert all(doc.find(id=a["href"][1:]) for a in doc.select('a[href^="#"]'))
    assert ".issues thead" in doc.style.string and "@media print" in doc.style.string


def test_workbench_export_and_replay_keep_only_safe_context(demo, tmp_path):
    record = json.loads((demo / "sgeo.json").read_text())
    discovery = {
        "sitemap": {"discovered_urls": ["https://example.com/", "https://example.com/docs/new",
                                         "https://example.com/docs/new#one", "javascript:alert(2)",
                                         "https://user:secret@example.com/"]},
        "homepage": {"internal_links": [{"url": "https://example.com/docs/new"}]},
        "fetch": {"headers": {"Set-Cookie": "private-header"}},
    }
    summary = {"scoring_version": record["sgeo"]["scoring_version"], "llm_enhanced": True,
               "summary": "安全展示 <script>alert(1)</script>", "api_key": "private-secret"}
    raw = {"task": {"url": record["url"], "status": "completed",
                    "result": {"sgeo": record["sgeo"], "discovery": discovery, "summary": summary}}}
    source = tmp_path / "task.json"
    source.write_text(json.dumps(raw))
    first, second = tmp_path / "report", tmp_path / "replay"
    run_cli(first, "--input", str(source))
    doc = BeautifulSoup((first / "report.html").read_text(), "html.parser")
    assert len(doc.select("#inventory tr")) == len(record["sgeo"]["pages"]) + 1
    assert len(doc.select('#inventory tr[data-kind="pending"]')) == 1
    assert "AI 增强解读" in doc.text and summary["summary"] in doc.text
    assert len(doc.select("script")) == 1
    for file in ("sgeo.json", "report.html"):
        raw_text = (first / file).read_text()
        assert not any(k in raw_text for k in ("private-header", "private-secret", "user:secret", "javascript:"))
    run_cli(second, "--input", str(first / "sgeo.json"))
    assert (first / "report.html").read_bytes() == (second / "report.html").read_bytes()
    summary["scoring_version"] = "onsite-sgeo-v1"
    source.write_text(json.dumps(raw))
    run_cli(tmp_path / "old", "--input", str(source))
    assert "安全展示" not in (tmp_path / "old/report.html").read_text()
