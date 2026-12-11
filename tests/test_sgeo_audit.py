import asyncio
import copy
from datetime import datetime, timezone

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.main import app
from app.models.sgeo import SGEO_SCORING_VERSION
from app.models.task import AuditTask
from app.services.audit.geo import GeoAuditService
from app.services.audit.sgeo import DIMENSIONS, RULES, SgeoAuditService
from app.services.infra.audit_evidence import PageEvidence
from app.services.infra.cache import CacheService
from app.services.orchestration.tasks import TaskService
from app.services.reporting.geo_report import render_geo_report
from test_geo_audit import discovery, evidence, HTML


@pytest.fixture(autouse=True)
def disable_browser_measurements(monkeypatch):
    monkeypatch.setitem(settings.__dict__, "allow_playwright", False)


def audit(items=None, source=None, target_keywords=None):
    return asyncio.run(SgeoAuditService().audit("https://example.com/", source or discovery(),
        page_evidence=items if items is not None else [evidence()], feedback_lang="zh",
        target_keywords=target_keywords))


def checks(result):
    return {c.id: c for d in result.dimensions.values() for c in d.checks}


def page_checks(result, index=0):
    return {c.id: c for d in result.pages[index].dimensions.values() for c in d.checks}


def test_sgeo_rubric_has_thirty_one_uniquely_owned_checks_and_one_hundred_points():
    assert len(RULES) == len({row[0] for row in RULES}) == 31
    assert sum(row[2] for row in RULES) == 100
    assert sum(row[0] for row in DIMENSIONS.values()) == 100
    for key, (weight, *_rest) in DIMENSIONS.items():
        assert sum(row[2] for row in RULES if row[1] == key) == weight
    result = audit()
    assert result.scoring_version == SGEO_SCORING_VERSION == "onsite-sgeo-v3"
    assert len(result.dimensions) == 6
    expected_ids = {f"SGEO-{i:03}" for i in range(1, 33) if i != 4}
    assert set(checks(result)) == expected_ids
    assert sum(d.weight for d in result.dimensions.values()) == pytest.approx(1)
    assert len(result.advisories) == 6


def test_sgeo_reweights_observations_without_using_any_geo_score_or_dimension_total():
    geo = asyncio.run(GeoAuditService().audit("https://example.com/", discovery(), page_evidence=[evidence()]))
    service = SgeoAuditService()
    expected = service.build(geo)
    geo.score = 0
    geo.score_range = [0, 0]
    for dimension in geo.dimensions.values():
        dimension.score, dimension.earned_points = 0, 0
    for page in geo.pages:
        page.score = 0
        for dimension in page.dimensions.values():
            dimension.score, dimension.earned_points = 0, 0
    actual = service.build(geo)
    assert actual.score == expected.score
    assert actual.score_range == expected.score_range
    assert actual.dimensions == expected.dimensions
    assert actual.score != 0


def test_metadata_and_mobile_evidence_change_the_same_unified_score():
    baseline = audit()
    improved_html = HTML.replace('</head>', '<meta name="description" content="A clear widget setup guide"><meta name="viewport" content="width=device-width, initial-scale=1"></head>')
    improved = audit([evidence(html=improved_html)])
    assert improved.score > baseline.score
    assert page_checks(baseline)["SGEO-021"].value == pytest.approx(2 / 3)
    assert page_checks(improved)["SGEO-021"].status == "pass"
    assert page_checks(baseline)["SGEO-027"].status == "fail"
    assert page_checks(improved)["SGEO-027"].status == "pass"
    assert page_checks(improved)["SGEO-027"].evidence["actual_mobile_layout_measured"] is False
    assert all(c.impact and c.recommendation and c.acceptance_criteria for c in checks(improved).values())
    assert improved.pages[0].title == 'Example widget guide'
    assert improved.pages[0].meta_description == 'A clear widget setup guide'
    assert improved.pages[0].h1_count == 1
    assert improved.pages[0].noindex_detected is False


def test_failed_fetches_remain_in_sample_and_are_not_treated_as_passing_content():
    failed = PageEvidence(url="https://example.com/docs/widget", final_url="https://example.com/docs/widget",
        page_type="documentation", error="timeout")
    result = audit([evidence(), failed])
    assert len(result.pages) == 2
    assert result.status == result.readiness_status == "blocked"
    assert result.coverage["blocked_pages"] == 1
    assert page_checks(result, 1)["SGEO-001"].status == "fail"
    for key in ("SGEO-021", "SGEO-027", "SGEO-028", "SGEO-029", "SGEO-030", "SGEO-031", "SGEO-032"):
        assert page_checks(result, 1)[key].status == "unknown"
    assert result.coverage["evidence_coverage"] < 1
    assert result.score_range[0] <= result.score <= result.score_range[1]


def test_a_blocker_is_reported_even_when_the_measured_score_is_high():
    source = discovery()
    source.robots.raw_text = "User-agent: OAI-SearchBot\nDisallow: /\n"
    result = asyncio.run(SgeoAuditService().audit(source.url, source, page_evidence=[evidence()]))
    assert result.score > 50
    assert result.readiness_status == "blocked"
    assert result.blockers[0]["check_id"] == "SGEO-002"
    assert checks(result)["SGEO-002"].blocker


def test_unknown_and_inapplicable_checks_are_distinct_and_do_not_invent_findings():
    result = audit()
    assert page_checks(result)["SGEO-020"].status == "na"
    assert page_checks(result)["SGEO-029"].status == "na"
    assert page_checks(result)["SGEO-030"].status == "na"
    assert page_checks(result)["SGEO-031"].status == "na"
    assert page_checks(result)["SGEO-032"].status == "na"
    assert page_checks(result)["SGEO-011"].status == "unknown"
    assert checks(result)["SGEO-011"].label not in result.issues
    assert result.provisional is True
    assert audit([]).score is None
    assert audit([]).score_range == [0, 100]


def test_payload_uses_utf8_bytes_and_truncation_preserves_unknown_state():
    html = HTML + '<!--' + '中' * 90000 + '-->'
    result = audit([evidence(html=html)])
    measured = page_checks(result)["SGEO-028"]
    assert measured.evidence["html_bytes"] == len(html.encode('utf-8'))
    assert measured.status == "partial"
    truncated = audit([evidence(html=html, source_truncated=True)])
    assert page_checks(truncated)["SGEO-028"].status == "unknown"
    assert page_checks(truncated)["SGEO-029"].status == "unknown"
    assert page_checks(truncated)["SGEO-030"].status == "unknown"
    assert page_checks(truncated)["SGEO-031"].status == "unknown"
    assert page_checks(truncated)["SGEO-032"].status == "unknown"


@pytest.mark.parametrize("attributes,expected", [
    ('src="/hero-widget.png" width="800" height="450" fetchpriority="high"', "pass"),
    ('src="/hero-widget.png" fetchpriority="high"', "partial"),
    ('src="/IMG_1234.png" width="800" height="450" fetchpriority="high"', "partial"),
    ('src="/hero.png" width="800" height="450" fetchpriority="high" loading="lazy"', "fail"),
    ('src="/hero.png" width="800" height="450" fetchpriority="HIGH" loading="LAZY"', "fail"),
    ('data-src="/hidden.png"', "fail"),
])
def test_image_policy_checks_dimensions_filenames_and_hero_lazy_without_forcing_hero_lazy(attributes, expected):
    result = audit([evidence(html=HTML.replace('</main>', f'<img {attributes} alt="Widget"></main>'))])
    assert page_checks(result)["SGEO-029"].status == expected


@pytest.mark.parametrize("tags,expected", [
    ('<link rel="alternate" hreflang="en" href="https://example.com/"><link rel="alternate" hreflang="x-default" href="https://example.com/">', 'pass'),
    ('<link rel="alternate" hreflang="en-GB" href="/en/">', 'partial'),
    ('<link rel="alternate" hreflang="not a language" href="/en/">', 'fail'),
    ('<link rel="alternate" hreflang="en">', 'fail'),
])
def test_alternate_links_check_declared_language_and_url_without_claiming_reciprocity(tags, expected):
    result = audit([evidence(html=HTML.replace('</head>', f'{tags}</head>'))])
    check = page_checks(result)["SGEO-030"]
    assert check.status == expected
    assert check.evidence["reciprocal_links_verified"] is False


def test_sgeo_v2_multilingual_missing_hreflang_and_payload_signal_ratio():
    de_missing = audit([evidence("https://example.com/de/widget")])
    assert page_checks(de_missing)["SGEO-030"].status == "fail"
    bloated = audit([evidence(html=HTML + "<!--" + ("x" * 600_000) + "-->")])
    assert page_checks(bloated)["SGEO-028"].value < 0.5
    assert page_checks(bloated)["SGEO-028"].evidence["text_to_html_ratio"] is not None


def test_duplicate_metadata_is_one_shared_check_and_redirect_aliases_are_not_duplicates():
    geo = asyncio.run(GeoAuditService().audit("https://example.com/", discovery(), page_evidence=[
        evidence(), evidence("https://example.com/docs/widget", kind="documentation")]))
    signals = {p.url: {"title": "Same title", "meta_description": "Same description", "lang": "en"} for p in geo.pages}
    result = SgeoAuditService().build(geo, signals=signals)
    assert page_checks(result)["SGEO-021"].value == pytest.approx(1 / 3)
    assert page_checks(result)["SGEO-021"].evidence["duplicate_title"] is True
    geo.pages[1].final_url = geo.pages[0].final_url
    aliases = SgeoAuditService().build(geo, signals=signals)
    assert page_checks(aliases)["SGEO-021"].status == "pass"


def test_more_pages_of_one_type_do_not_overweight_that_type():
    base = asyncio.run(GeoAuditService().audit("https://example.com/", discovery(), page_evidence=[
        evidence(), evidence("https://example.com/docs/widget", kind="documentation", response_time_ms=5000)]))
    service = SgeoAuditService()
    before = service.build(base)
    for i in range(3):
        base.pages.append(base.pages[1].model_copy(deep=True, update={"url": f"https://example.com/docs/copy-{i}"}))
    after = service.build(base)
    assert after.score == before.score
    assert after.score_range == before.score_range


def test_legacy_upgrade_and_export_preserve_saved_scores_and_leave_new_measurements_unknown():
    geo = asyncio.run(GeoAuditService().audit("https://example.com/", discovery(), page_evidence=[evidence()]))
    payload = {"url": discovery().url, "geo": geo.model_dump(mode="json"), "seo": {"overall_score": 99}}
    original = copy.deepcopy(payload)
    upgraded = SgeoAuditService().upgrade_legacy_payload(payload, feedback_lang="zh")
    assert payload == original
    assert upgraded["sgeo"]["score"] != 99
    assert upgraded["seo"]["overall_score"] == 99
    assert upgraded["summary"]["sgeo_score"] == upgraded["sgeo"]["score"]
    for dimension in upgraded["sgeo"]["dimensions"].values():
        for check in dimension["checks"]:
            if check["id"] in {"SGEO-021", "SGEO-027", "SGEO-028", "SGEO-029", "SGEO-030", "SGEO-031", "SGEO-032"}:
                assert check["status"] == "unknown"
    markdown = render_geo_report(payload)
    assert "Complete SGEO checklist" in markdown
    assert "SGEO-030" in markdown
    assert "SGEO-031" in markdown
    assert "SGEO-032" in markdown
    assert "Advisory and observation checks" in markdown
    assert "# SEO" not in markdown and "GEO score:" not in markdown.replace("SGEO score:", "")
    assert payload == original


def test_task_reads_upgrade_legacy_reports_without_mutating_the_stored_task():
    geo = asyncio.run(GeoAuditService().audit("https://example.com/", discovery(), page_evidence=[evidence()]))
    service = TaskService()
    now = datetime.now(timezone.utc)
    task = AuditTask(task_id="old", task_type="site_geo_audit", url="https://example.com/", normalized_url="https://example.com/",
        domain="example.com", cache_key="old", created_at=now, updated_at=now, status="completed",
        result={"geo": geo.model_dump(), "seo": {"overall_score": 99}})
    service.tasks["old"] = task
    view = asyncio.run(service.get_task("old"))
    assert "sgeo" in view.result
    assert "sgeo" not in service.tasks["old"].result


def test_page_inventory_keeps_sgeo_metadata_without_overlaying_historical_seo_sources():
    from app.services.reporting.site_pages import task_site_pages
    from types import SimpleNamespace
    result = audit()
    payload = {"sgeo": result.model_dump(mode="json"), "discovery": discovery().model_dump(mode="json"),
        "seo": {"sampled_pages": [{"url": "https://example.com/", "title": "Old SEO title"}]}}
    inventory = task_site_pages(SimpleNamespace(result=payload, steps={}, url="https://example.com/"))
    homepage = next(page for page in inventory if page["url"] == 'https://example.com/')
    assert homepage['title'] == 'Example widget guide'
    assert homepage['h1_count'] == 1
    assert homepage['discovery_source'] == 'sgeo_sample'


def test_a_legacy_viewport_presence_flag_does_not_verify_its_device_width_value():
    geo = asyncio.run(GeoAuditService().audit("https://example.com/", discovery(), page_evidence=[evidence()]))
    result = SgeoAuditService().build(geo, signals={'https://example.com/': {'viewport_present': True}})
    check = page_checks(result)['SGEO-027']
    assert check.status == 'unknown'
    assert check.evidence['viewport_present'] is True


def test_sgeo_version_only_invalidates_sgeo_cache_keys(monkeypatch, tmp_path):
    from app.services.infra import cache as module
    cache = CacheService(cache_dir=str(tmp_path))
    kinds = ("site_geo_audit", "site_geo_only_audit", "site_seo_audit")
    before = {kind: cache.build_cache_key("https://example.com/", "standard", task_type=kind)[0] for kind in kinds}
    monkeypatch.setattr(module, "SGEO_SCORING_VERSION", "next-sgeo-version")
    after = {kind: cache.build_cache_key("https://example.com/", "standard", task_type=kind)[0] for kind in kinds}
    assert before["site_geo_audit"] != after["site_geo_audit"]
    assert before["site_geo_only_audit"] == after["site_geo_only_audit"]
    assert before["site_seo_audit"] == after["site_seo_audit"]


def test_scoring_documentation_matches_live_sgeo_rule_registry():
    docs = BeautifulSoup(TestClient(app).get('/api-doc').text, 'html.parser')
    assert {node['data-sgeo-check']: int(node['data-points']) for node in docs.select('[data-sgeo-check]')} == {r[0]: r[2] for r in RULES}
    for key, (weight, zh, _) in DIMENSIONS.items():
        card = docs.select_one(f'[data-sgeo-dimension="{key}"]')
        assert card.select_one('h3').text == zh
        assert int(card['data-weight']) == weight
    expected_order = ["access", "discovery", "extraction", "semantics", "answers", "trust"]
    assert list(DIMENSIONS) == expected_order
    assert [node['data-sgeo-dimension'] for node in docs.select('[data-sgeo-dimension]')] == expected_order
    assert docs.select_one('#sgeo-scoring')



def test_sgeo_v3_image_alt_is_separated_from_semantic_tables_and_checks_linked_images():
    html = HTML.replace(
        "</main>",
        '<table><thead><tr><th>Spec</th><th>Value</th></tr></thead><tbody><tr><td>Power</td><td>100W</td></tr></tbody></table>'
        '<img src="/photo.png" alt="Widget photo" width="400" height="300">'
        '<a href="/buy"><img src="/btn.png" alt=""></a>'
        '<img src="/decor.png" role="presentation" alt=""></main>',
    )
    result = audit([evidence(html=html)])
    assert page_checks(result)["SGEO-010"].status == "pass"
    assert page_checks(result)["SGEO-010"].evidence["image_alt_moved_to"] == "SGEO-031"
    alt_check = page_checks(result)["SGEO-031"]
    assert alt_check.status == "partial"
    assert alt_check.evidence["missing_link_image_alt"] == 1
    assert alt_check.value <= 0.5


def test_sgeo_v3_cross_page_duplicate_body_copy_detects_duplicates_and_ignores_canonical_aliases():
    body = " ".join(f"Industrial widget calibration guide paragraph token{i}" for i in range(40))
    page_a = HTML.replace("<p>Example widget guide explains setup and operation.</p>", f"<p>{body}</p>")
    page_b = HTML.replace("<p>Example widget guide explains setup and operation.</p>", f"<p>{body}</p>")
    dup_result = audit([
        evidence("https://example.com/blog/a", html=page_a, kind="article"),
        evidence("https://example.com/blog/b", html=page_b, kind="article"),
    ])
    assert page_checks(dup_result, 0)["SGEO-032"].status == "fail"
    assert "https://example.com/blog/b" in page_checks(dup_result, 0)["SGEO-032"].evidence["matched_urls"]

    unique_body = " ".join(f"Completely different enterprise architecture topic segment{i}" for i in range(40))
    page_c = HTML.replace("<p>Example widget guide explains setup and operation.</p>", f"<p>{unique_body}</p>")
    clean_result = audit([
        evidence("https://example.com/blog/a", html=page_a, kind="article"),
        evidence("https://example.com/blog/c", html=page_c, kind="article"),
    ])
    assert page_checks(clean_result, 0)["SGEO-032"].status == "pass"
    assert page_checks(clean_result, 1)["SGEO-032"].status == "pass"


def test_sgeo_v3_technical_deep_checks_mixed_content_robots_assets_blocking_and_zoom_lock():
    source = discovery()
    source.robots.raw_text = "User-agent: *\nAllow: /\nDisallow: /static/\n"
    html = HTML.replace(
        "</head>",
        '<meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">'
        '<link rel="stylesheet" href="/static/app.css">'
        '<script src="/static/main.js"></script>'
        '<script src="/static/vendor.js"></script>'
        '<script src="http://cdn.insecure.example/legacy.js"></script></head>',
    )
    item = evidence(html=html)
    item.response_headers["server"] = "nginx"
    result = audit([item], source=source)
    c001 = page_checks(result)["SGEO-001"]
    assert c001.status == "partial"
    assert c001.evidence["mixed_content"]
    assert len(c001.evidence["missing_core_security_headers"]) == 3
    c002 = page_checks(result)["SGEO-002"]
    assert c002.status == "partial"
    assert c002.evidence["blocked_render_assets"]
    c027 = page_checks(result)["SGEO-027"]
    assert c027.status == "partial"
    assert c027.evidence["zoom_blocked"] is True
    c028 = page_checks(result)["SGEO-028"]
    assert c028.evidence["sync_script_count"] == 3
    assert c028.value < 1.0


def test_sgeo_v3_discovery_cross_conflicts_broken_links_nofollow_orphan_and_utility_exclusion():
    source = discovery()
    source.sitemap.discovered_urls = [
        "https://example.com/",
        "https://example.com/docs/widget",
        "https://example.com/orphan",
    ]
    home_html = HTML.replace(
        "</nav>",
        '<a href="/docs/widget" rel="nofollow">Widget</a><a href="/broken">Broken</a></nav>',
    )
    docs_html = HTML.replace("</head>", '<meta name="robots" content="noindex"></head>')
    cart_html = HTML.replace("</head>", '<meta name="robots" content="noindex"></head>')
    broken = PageEvidence(
        url="https://example.com/broken", final_url="https://example.com/broken",
        page_type="page", status_code=404, html="<html><title>404</title></html>",
        response_headers={"content-type": "text/html"}, response_time_ms=80,
    )
    result = audit([
        evidence("https://example.com/", html=home_html, kind="homepage"),
        evidence("https://example.com/docs/widget", html=docs_html, kind="documentation"),
        evidence("https://example.com/orphan", html=HTML, kind="page"),
        evidence("https://example.com/cart", html=cart_html, kind="page"),
        broken,
    ], source=source)
    c005_home = page_checks(result, 0)["SGEO-005"]
    assert c005_home.evidence["broken_internal_links"] == ["https://example.com/broken"]
    assert c005_home.evidence["internal_nofollow_count"] == 1
    assert page_checks(result, 2)["SGEO-005"].evidence["orphan_candidate"] is True
    assert page_checks(result, 1)["SGEO-008"].evidence["noindex_in_sitemap"] is True
    assert page_checks(result, 0)["SGEO-006"].evidence["sitemap_noindex_conflicts"] == ["https://example.com/docs/widget"]
    assert page_checks(result, 3)["SGEO-008"].status == "na"
    assert page_checks(result, 3)["SGEO-008"].blocker is False


def test_sgeo_v3_semantics_bcp47_microdata_hreflang_reciprocity_and_url_length():
    en_html = HTML.replace(
        "</head>",
        '<meta name="description" content="English guide">'
        '<meta property="og:locale" content="fr_FR">'
        '<link rel="alternate" hreflang="en" href="https://example.com/en/guide">'
        '<link rel="alternate" hreflang="de" href="https://example.com/de/guide">'
        '<link rel="alternate" hreflang="x-default" href="https://example.com/en/guide"></head>',
    ).replace(
        "<main>",
        '<main itemscope itemtype="https://schema.org/Product">',
    )
    de_html = HTML.replace('<html lang="en">', '<html lang="de">').replace(
        "</head>",
        '<meta name="description" content="Deutsch Anleitung">'
        '<link rel="alternate" hreflang="de" href="https://example.com/de/guide">'
        '<link rel="alternate" hreflang="en" href="https://example.com/en/guide">'
        '<link rel="alternate" hreflang="x-default" href="https://example.com/en/guide"></head>',
    )
    long_url = "https://example.com/en/" + "very-long-product-segment-" * 5
    result = audit([
        evidence("https://example.com/en/guide", html=en_html, kind="product"),
        evidence("https://example.com/de/guide", html=de_html, kind="product"),
        evidence(long_url, html=HTML, kind="article"),
    ])
    c021 = page_checks(result, 0)["SGEO-021"]
    assert "og_locale_mismatch" in c021.evidence["lang_conflicts"]
    assert c021.status == "partial"
    c023 = page_checks(result, 0)["SGEO-023"]
    assert c023.status == "partial"
    assert c023.value == 0.5
    assert c023.evidence["format"] == "microdata_or_rdfa"
    c030 = page_checks(result, 0)["SGEO-030"]
    assert c030.evidence["reciprocal_links_verified"] is True
    assert c030.status == "pass"
    c026 = page_checks(result, 2)["SGEO-026"]
    assert c026.evidence["too_long_url"] is True
    assert c026.value <= 0.75


def test_sgeo_v3_rendered_dom_seo_parity_and_definition_toc_trust_policies():
    html = HTML.replace(
        "</head>",
        '<meta name="description" content="Original desc"><link rel="canonical" href="https://example.com/"></head>',
    ).replace(
        "</nav>",
        '<a href="/privacy-policy">Privacy Policy</a><a href="/author/jane">About Jane</a></nav>',
    ).replace(
        "</main>",
        '<p>SGEO is a unified search readiness framework for engines.</p>'
        '<p>Based on methodology with sample size n=200 and 95% accuracy.</p></main>',
    )
    rendered = html.replace("<title>Example widget guide</title>", "<title>Client-mutated title</title>")
    item = evidence(html=html, rendered_html=rendered)
    result = audit([item])
    c011 = page_checks(result)["SGEO-011"]
    assert c011.evidence["seo_signal_parity"]["matches"]["title"] is False
    assert c011.value < 1.0
    assert page_checks(result)["SGEO-013"].evidence["definition_block_detected"] is True
    assert page_checks(result)["SGEO-017"].evidence["policy_links"]
    assert page_checks(result)["SGEO-017"].evidence["author_profile_links"]
    assert page_checks(result)["SGEO-018"].evidence["expert_or_methodology_signal"] is True


def test_sgeo_v3_six_advisories_capture_excel_auxiliary_signals_without_changing_score():
    base = audit([evidence()])
    enriched_html = HTML.replace(
        "</head>",
        '<meta name="google-site-verification" content="abc123">'
        '<script async src="https://www.googletagmanager.com/gtag/js?id=G-TEST1234"></script>'
        '<meta property="og:title" content="Widget"><meta property="og:description" content="Desc"><meta property="og:image" content="https://example.com/og.png">'
        '<meta name="twitter:card" content="summary_large_image"></head>',
    ).replace(
        "</body>",
        '<footer><a href="https://www.linkedin.com/company/example" rel="nofollow">LinkedIn</a>'
        '<a href="https://en.wikipedia.org/wiki/Example" rel="sponsored">Wiki</a></footer></body>',
    )
    enriched = audit([evidence(html=enriched_html)], target_keywords={"/": ["widget"]})
    assert enriched.score == base.score
    adv = {row["key"]: row for row in enriched.advisories}
    assert set(adv) == {
        "analytics", "social_meta", "cwv", "keywords_and_repetition",
        "external_entities_and_profiles", "mobile_parity_and_link_rel",
    }
    assert adv["analytics"]["evidence"][0]["ga4"] is True
    assert adv["analytics"]["evidence"][0]["gsc_verification"] is True
    assert adv["social_meta"]["evidence"][0]["og_complete"] is True
    assert adv["cwv"]["status"] == "unknown"
    assert adv["keywords_and_repetition"]["evidence"][0]["term"] == "widget"
    assert any(r["host"] == "wikipedia.org" for r in adv["external_entities_and_profiles"]["evidence"])
    assert adv["mobile_parity_and_link_rel"]["evidence"][0]["external_link_rels"]["sponsored"] == 1
