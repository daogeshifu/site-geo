"""Drive the unpacked marketplace client against FastAPI without external I/O."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.api.routes.tasks import task_service
from app.core.config import settings
from app.main import app
from app.services.audit import seo
from app.services.audit.catalog import catalog_for
from app.services.infra.cache import CacheService
from app.services.infra.demo_tokens import demo_token_store
from app.services.infra.task_reports import TaskReportStore
from app.services.orchestration import tasks as orchestration
from scripts.package_workbuddy import build
from test_geo_audit import discovery, evidence


@pytest.fixture
def direct(tmp_path, monkeypatch):
    with ZipFile(build("1.1.0", "test", tmp_path)) as z:
        z.extractall(tmp_path)
    scripts = tmp_path / "audit-sgeo" / "scripts"
    spec = importlib.util.spec_from_file_location("direct_cli", scripts / "run.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    monkeypatch.syspath_prepend(str(scripts))
    monkeypatch.setitem(settings.__dict__, "allow_playwright", False)
    monkeypatch.setitem(settings.__dict__, "demo_token_db_path", str(tmp_path / "token.sqlite3"))
    monkeypatch.setitem(settings.__dict__, "api_token_required", True)
    monkeypatch.setitem(settings.__dict__, "demo_access_token", "")
    token = demo_token_store.create_token("workbuddy-test", max_calls=1)["token"]
    monkeypatch.setenv("SGEO_API_BASE", "https://audit.example.test")
    monkeypatch.setenv("SGEO_API_TOKEN", token)
    monkeypatch.setattr(task_service, "asset_store", SimpleNamespace(available=False, backend="file"))
    monkeypatch.setattr(task_service, "cache_service", CacheService(str(tmp_path / "cache")))
    monkeypatch.setattr(task_service, "report_store", TaskReportStore(tmp_path / "saved"))
    monkeypatch.setattr(task_service, "tasks", {})
    source = discovery()
    sites = AsyncMock(return_value=source)
    monkeypatch.setattr(task_service.discovery_service, "discover", sites)
    pages = [evidence(), evidence(source.url + "article", kind="article")]
    pages[0].response_headers["set-cookie"] = "private-cookie"
    collect = AsyncMock(return_value=pages)
    monkeypatch.setattr(orchestration, "collect_page_evidence", collect)
    monkeypatch.setattr(seo, "collect_page_evidence", collect)
    monkeypatch.setattr(seo.SeoAuditService, "_probe_variants", AsyncMock(return_value={}))
    monkeypatch.setattr(seo, "linked_targets", AsyncMock(return_value=[]))
    monkeypatch.setattr(seo, "measure_pages", AsyncMock(return_value={}))
    monkeypatch.setattr(runner, "time", SimpleNamespace(monotonic=time.monotonic, sleep=lambda _: time.sleep(.01)))
    calls = []

    with TestClient(app) as api:
        def forward(req, timeout):
            assert urlsplit(req.full_url).netloc == "audit.example.test"
            path = urlsplit(req.full_url).path
            assert req.get_header("X-api-token") == token
            assert req.get_header("X-audit-view") == "skill-v1"
            result = api.request(req.get_method(), path, content=req.data, headers=dict(req.header_items()))
            assert result.status_code == 200, result.text[:200]
            data = result.json()["data"]
            assert "steps" not in data and "llm" not in data
            assert "private-cookie" not in result.text
            calls.append((req.get_method(), path, data))
            return io.BytesIO(result.content)

        monkeypatch.setattr(runner, "build_opener", lambda *_: SimpleNamespace(open=forward))

        def execute(*args):
            monkeypatch.setattr(sys, "argv", ["run.py", *map(str, args)])
            runner.main()

        yield SimpleNamespace(api=api, run=execute, calls=calls, token=token, sites=sites,
                              scripts=scripts, collect=collect)


@pytest.mark.parametrize("kind", ["seo", "geo", "sgeo", "all"])
def test_direct_task_and_resume(direct, kind, tmp_path, capsys):
    direct.run("--rules", "--type", kind)
    assert direct.calls[-1][1] == "/api/v1/rules" + ("" if kind == "all" else "/" + kind)
    dest = tmp_path / "first"
    direct.run("--type", kind, "--url", "https://example.com/", "--max-pages", "20", "--out", dest)
    task = direct.calls[-1][2]
    tid = task["task_id"]
    assert task["status"] == "completed"
    assert task["task_type"] == catalog_for("sgeo" if kind == "all" else kind)["task_type"]
    assert direct.collect.await_count == direct.sites.await_count == 1
    assert direct.collect.await_args.args[1] == 20
    expected = {"sgeo", "seo", "geo"} if kind == "all" else {kind}
    headers = {"X-API-Token": direct.token}
    native = direct.api.get("/api/v1/tasks/" + tid, headers=headers).json()["data"]["result"]
    assert native["audit_report"] == task["result"]["audit_report"]
    assert native["audit_report"]["score"] == native[native["audit_report"]["kind"]]["score"]
    assert native.get("companion_reports") == task["result"].get("companion_reports")
    catalog = {native["audit_report"]["kind"]: native["audit_report"], **native.get("companion_reports", {})}
    assert set(catalog) == expected
    assert len({r["snapshot_id"] for r in catalog.values()}) == 1
    task_service.tasks.clear()  # Read the frozen result after restart.
    direct.run("--task", tid, "--out", tmp_path / "resumed")
    assert sum(method == "POST" for method, *_ in direct.calls) == 1
    assert demo_token_store.list_tokens()[0]["used_calls"] == 1
    assert direct.token not in str(capsys.readouterr())
    for name in expected:
        folder = dest / name if kind == "all" else dest
        assert {p.name for p in folder.iterdir()} == {f"{name}.json", "issues.xlsx", "report.html", "radar.svg"}
        raw = (folder / f"{name}.json").read_text()
        assert "private-cookie" not in raw and direct.token not in raw
        record = json.loads(raw)
        assert record["audit_report"] == catalog[name]
        assert record["task_id"] == tid
        assert record["audit_report"]["rules_hash"] == catalog_for(name)["rules_hash"]
        assert len(record["audit_report"]["checks"]) == catalog_for(name)["rule_count"]
        assert record["audit_report"]["sampled_pages"] == 2
        for file in ("report.html", "radar.svg", f"{name}.json"):
            assert (folder / file).read_bytes() == (tmp_path / "resumed" / folder.relative_to(dest) / file).read_bytes()
        offline = tmp_path / ("offline-" + name)
        subprocess.run([sys.executable, "-B", str(direct.scripts / "run.py"), "--input", str(folder / f"{name}.json"),
                        "--out", str(offline)], check=True, cwd=tmp_path, timeout=20,
                       env={k:v for k,v in os.environ.items() if not k.startswith("SGEO_")})
        assert (offline / "report.html").read_bytes() == (folder / "report.html").read_bytes()


def test_direct_rejects_untrusted_transport_before_post(direct, monkeypatch, tmp_path):
    for base in ("http://server.example.test:8023", "https://user@host/", "https://host/api/v1", ""):
        monkeypatch.setenv("SGEO_API_BASE", base)
        with pytest.raises(ValueError, match="SGEO_API_BASE"):
            direct.run("--url", "example.com", "--out", tmp_path / "report")
    monkeypatch.setenv("SGEO_API_BASE", "https://audit.example.test")
    monkeypatch.delenv("SGEO_API_TOKEN")
    with pytest.raises(ValueError, match="TOKEN"):
        direct.run("--url", "example.com")
    assert not direct.calls and not (tmp_path / "report").exists()


def test_include_all_is_opt_in_and_has_a_separate_cache(direct):
    cache = task_service.cache_service
    def key(**params):
        return cache.build_cache_key("https://example.com/de/", "standard", **params)[0]
    assert key() != key(include_all=True)
    assert key() != cache.build_cache_key("https://example.com/de/offer/", "standard")[0]
    for bad in ({"task_type": "site_seo_audit"}, {"task_type": "site_geo_only_audit"},
                {"mode": "premium"}, {"audit_scope": "page"}):
        from app.models.task import TaskAuditRequest
        with pytest.raises(ValueError, match="include_all"):
            TaskAuditRequest(**{"url": "https://example.com/", "task_type": "site_geo_audit",
                                "include_all": True, **bad})


def test_client_rejects_swapped_batch_and_unknown_schema(direct, tmp_path):
    direct.run("--url", "example.com", "--type", "all", "--out", tmp_path / "all")
    raw = direct.calls[-1][2]
    report = raw["result"]["companion_reports"]["seo"]
    bad = tmp_path / "wrong.json"
    for key, value in [("schema_version", "2.0"), ("snapshot_id", "different")]:
        previous = report[key]
        report[key] = value
        bad.write_text(json.dumps(raw))
        with pytest.raises(ValueError):
            direct.run("--input", bad, "--out", tmp_path / "bad")
        report[key] = previous
        assert not (tmp_path / "bad").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_failed", [True, False])
async def test_premium_cannot_modify_seo_results(monkeypatch, provider_failed):
    from app.models.requests import LLMConfig
    from app.services.audit.seo_measurements import SharedAuditEvidence
    from app.services.llm.client import LLMService
    from app.services.reporting.audit_report import build_report

    provider = AsyncMock(return_value=(
        {"score": 1, "dimensions": {}, "summary": "请先处理首项问题。", "issues": []},
        LLMConfig(model="test"),
    ))
    if provider_failed:
        provider.side_effect = RuntimeError("sensitive response body")
    monkeypatch.setattr(LLMService, "generate_json", provider)
    service = seo.SeoAuditService()

    async def run(mode):
        source = discovery()
        return await service.audit(source.url, source, mode=mode, page_evidence=[evidence()],
                                   feedback_lang="zh", shared=SharedAuditEvidence(live=False))

    baseline = await run("standard")
    provider.assert_not_called()
    premium = await run("premium")
    provider.assert_awaited_once()
    assert build_report("seo", baseline.model_dump(mode="json"), "sample") == build_report(
        "seo", premium.model_dump(mode="json"), "sample"
    )
    assert premium.llm_enhanced == (not provider_failed)
    assert "sensitive response body" not in str(premium)
    assert premium.llm_insights == ({} if provider_failed else {"summary": "请先处理首项问题。"})
    assert ("请先处理首项问题。" in service.summarize(premium).summary) != provider_failed


def test_repeated_submission_reuses_the_frozen_batch_and_public_view(direct, tmp_path):
    direct.run("--type", "all", "--url", "example.com", "--out", tmp_path / "initial")
    first = direct.calls[-1][2]
    token = demo_token_store.create_token("workbuddy-another", max_calls=1)["token"]
    response = direct.api.post("/api/v1/tasks/audit",
                               headers={"X-API-Token": token, "X-Audit-View": "skill-v1"},
                               json={"url": "https://example.com", "task_type": "site_geo_audit",
                                     "max_pages": 8, "feedback_lang": "zh", "include_all": True})
    assert response.status_code == 200
    cached = response.json()["data"]
    assert cached["cached"] and cached["status"] == "completed"
    assert cached["task_id"] != first["task_id"]
    assert cached["result"] == first["result"]
    assert direct.collect.await_count == direct.sites.await_count == 1
    public = direct.api.get("/api/v1/public/reports/" + first["task_id"], headers={"X-Audit-View": "skill-v1"})
    assert public.status_code == 200
    assert public.json()["data"] == dict(first, public_report=True)
    assert "private-cookie" not in public.text


def test_refresh_requests_a_new_sample_and_does_not_replace_old_task(direct, tmp_path):
    from app.models.task import TaskAuditRequest

    # Populate the regular cache through the same service, outside the client quota.
    old = direct.api.portal.call(task_service.create_task, TaskAuditRequest(
        url="https://example.com", task_type="site_geo_audit", include_all=True,
        max_pages=8, feedback_lang="zh",
    ))
    deadline = time.monotonic() + 5
    while old.status in {"queued", "running"} and time.monotonic() < deadline:
        time.sleep(.01)
    assert old.status == "completed"
    previous = old.result["audit_report"]["snapshot_id"]
    direct.run("--url", "example.com", "--type", "all", "--refresh", "--out", tmp_path / "fresh")
    fresh = direct.calls[-1][2]
    assert not fresh["cached"] and fresh["result"]["audit_report"]["snapshot_id"] != previous
    assert direct.collect.await_count == 2 and direct.sites.await_args.kwargs["force_refresh"]
    direct.run("--task", old.task_id, "--out", tmp_path / "original")
    assert direct.calls[-1][2]["result"]["audit_report"]["snapshot_id"] == previous
