from copy import deepcopy
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core.config import settings
from app.services.audit import seo, sgeo
from app.services.audit.geo import GeoAuditService
from app.services.audit.seo_measurements import GoogleRenderService, SharedAuditEvidence
from test_geo_audit import HTML, check, discovery, evidence


@pytest.fixture(autouse=True)
def no_external_requests(monkeypatch):
    async def unexpected(*args, **kwargs):
        pytest.fail("Unexpected network or browser probe")

    monkeypatch.setitem(settings.__dict__, "allow_playwright", True)
    monkeypatch.setitem(settings.__dict__, "seo_psi_enabled", True)
    monkeypatch.setattr(httpx.AsyncClient, "send", unexpected)
    monkeypatch.setattr(GoogleRenderService, "test", unexpected)
    monkeypatch.setattr(GoogleRenderService, "capture", unexpected)
    monkeypatch.setattr(GeoAuditService, "_probe_ai_crawlers", unexpected)
    monkeypatch.setattr(GeoAuditService, "_probe_host_variants", unexpected)
    monkeypatch.setattr(seo.SeoAuditService, "_probe_variants", unexpected)
    for module in (seo, sgeo):
        monkeypatch.setattr(module, "collect_page_evidence", unexpected)
        monkeypatch.setattr(module, "linked_targets", unexpected)


async def run_batch(source, items, shared):
    kwargs = {"page_evidence": items, "shared": shared}
    combined = await sgeo.SgeoAuditService().audit(source.url, source, **kwargs)
    search = await seo.SeoAuditService().audit(source.url, source, **kwargs)
    return combined, search


@pytest.mark.asyncio
async def test_offline_batch_keeps_captured_content_and_unmeasured_probes_unknown():
    source = discovery()
    source.key_pages.about = source.url + "about"
    source.key_pages.service = source.url + "unavailable"
    shared = SharedAuditEvidence(live=False)
    items = [evidence(), evidence(source.key_pages.about, kind="about", rendered_html=HTML)]
    combined, search = await run_batch(source, items, shared)
    assert shared.geo is not None
    assert check(shared.geo.pages[0], "GEO-011").status == "unknown"
    assert check(shared.geo.pages[1], "GEO-011").status == "pass"
    assert check(combined.pages[0], "SGEO-011").status == "unknown"
    assert [p.url for p in search.sampled_pages] == [p.url for p in shared.geo.pages]
    assert shared.targets == []
    assert shared.measurements[source.key_pages.about]["rendered"] == HTML
    assert not source.page_profiles and source.key_pages.service
    rules = {r["key"]: r for group in search.rule_scores.values() for r in group}
    assert rules["experience"]["evidence"][0]["component_score"] >= 30
    assert rules["cwv_mobile"]["status"] == "unknown"
    assert rules["transport"]["status"] == "incomplete"
    assert all(c.status == "unknown" for c in search.coverage_checks if c.id in {"CHK-004", "CHK-005"})


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_representative", [False, True])
async def test_shared_measurements_and_empty_target_result_are_reused(monkeypatch, missing_representative):
    source = discovery()
    items = [evidence()]
    if missing_representative:
        items[0].html = "<html><head><title>404 Not Found</title></head></html>"
        items.append(evidence(source.url + "replacement", rendered_html=HTML))
    measured_urls = []

    async def measurements(pages, resolved, *, live, reuse_render_notes=False):
        assert live and resolved is source
        assert reuse_render_notes == bool(measured_urls)
        measured_urls.append([p.url for p in pages])
        return {p.url: {
            "mobile": (1 if p is items[-1] else 0, {}),
            "desktop": (None, {"reason": "unavailable"}),
            "render_note": "measurement_unavailable",
        } for p in pages}

    monkeypatch.setattr(GeoAuditService, "_probe_ai_crawlers", AsyncMock())
    monkeypatch.setattr(GeoAuditService, "_probe_host_variants", AsyncMock(return_value={}))
    monkeypatch.setattr(GoogleRenderService, "capture", AsyncMock(return_value={}))
    variants = AsyncMock(return_value={"http_to_https": {"value": 1.0}})
    monkeypatch.setattr(seo.SeoAuditService, "_probe_variants", variants)
    targets = AsyncMock(return_value=[])
    monkeypatch.setattr(sgeo, "linked_targets", targets)
    monkeypatch.setattr(sgeo, "measure_pages", measurements)
    monkeypatch.setattr(seo, "measure_pages", measurements)
    shared = SharedAuditEvidence(live=True)
    combined, search = await run_batch(source, items, shared)
    assert measured_urls == [[items[-1].url]]
    variants.assert_awaited_once_with(source.final_url)
    targets.assert_awaited_once()
    assert shared.targets == []
    assert shared.geo.scoring_version != combined.scoring_version
    assert check(shared.geo.pages[0], "GEO-011").status == "unknown"
    assert check(combined.pages[0], "SGEO-011").status == "unknown"
    metrics = {r["key"]: r for r in search.rule_scores["performance"]}
    assert metrics["cwv_mobile"]["measured"] == 1
    assert metrics["cwv_mobile"]["status"] == "pass"
    assert metrics["cwv_desktop"]["status"] == "unknown"


@pytest.mark.asyncio
@pytest.mark.parametrize("live", [False, True])
async def test_single_and_shared_scores_match_on_frozen_samples(monkeypatch, live):
    source = discovery()
    source.key_pages.about = source.url + "about"
    source.key_pages.article = source.url + "not-sampled"
    items = [
        evidence(html="<title>404 Page not found</title>"),
        evidence(source.url + "replacement"),
        evidence(source.key_pages.about, kind="about"),
    ]
    renders = []

    async def capture(self, url, **options):
        renders.append(url)
        # A redirect to another internal page must remain unknown in all reports.
        final_url = source.url if url == source.key_pages.about else url
        return {
            "request": {"status_code": 200, "final_url": final_url},
            "rendered_html": {"html": HTML},
            "mobile_usability": {"body_font_px": 12, "horizontal_overflow": True},
        }

    if live:
        monkeypatch.setitem(settings.__dict__, "seo_psi_enabled", False)
        monkeypatch.setitem(settings.__dict__, "pagespeed_api_key", "")
        monkeypatch.setattr(GoogleRenderService, "capture", capture)
        monkeypatch.setattr(GeoAuditService, "_probe_ai_crawlers", AsyncMock())
        monkeypatch.setattr(GeoAuditService, "_probe_host_variants", AsyncMock(return_value={}))
        monkeypatch.setattr(seo.SeoAuditService, "_probe_variants", AsyncMock(return_value={}))
        for module in (seo, sgeo):
            monkeypatch.setattr(module, "linked_targets", AsyncMock(return_value=[]))

    shared = SharedAuditEvidence(live=live)
    combined, search = await run_batch(source, deepcopy(items), shared)
    assert sorted(renders) == (sorted(p.url for p in items) if live else [])
    for service, batch in [(seo.SeoAuditService(), search), (GeoAuditService(), shared.geo),
                           (sgeo.SgeoAuditService(), combined)]:
        single = await service.audit(source.url, source, page_evidence=deepcopy(items), run_live_probes=live)
        assert single.score == batch.score
        assert single.score_range == batch.score_range
        assert single.dimensions == batch.dimensions
        if isinstance(service, seo.SeoAuditService):
            assert single.rule_scores == batch.rule_scores
            assert single.evidence_coverage == batch.evidence_coverage
            assert single.coverage_checks == batch.coverage_checks
        else:
            assert single.coverage == batch.coverage
            assert single.pages == batch.pages
    assert check(shared.geo.pages[-1], "GEO-011").status == "unknown"
    assert check(combined.pages[-1], "SGEO-011").status == "unknown"


@pytest.mark.asyncio
async def test_failed_geo_render_is_preserved_on_replacement_representative(monkeypatch):
    monkeypatch.setitem(settings.__dict__, "seo_psi_enabled", False)
    monkeypatch.setitem(settings.__dict__, "pagespeed_api_key", "")
    monkeypatch.setattr(seo.SeoAuditService, "_probe_variants", AsyncMock(return_value={}))
    source = discovery()
    item = evidence(render_note="Captured browser timeout")
    shared = SharedAuditEvidence(live=True, targets=[])
    await seo.SeoAuditService().audit(source.url, source, page_evidence=[item], shared=shared)
    assert shared.measurements[item.url] == {"render_note": item.render_note}


@pytest.mark.asyncio
@pytest.mark.parametrize("service", [seo.SeoAuditService, sgeo.SgeoAuditService])
async def test_shared_audit_requires_explicit_snapshot(service):
    source = discovery()
    with pytest.raises(ValueError, match="discovery and page_evidence"):
        await service().audit(source.url, source, shared=SharedAuditEvidence())
