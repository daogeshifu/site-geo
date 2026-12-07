import asyncio
from types import SimpleNamespace

import httpx

from app.core.config import settings
from app.models.discovery import RobotsResult
from app.services.audit import seo_measurements
from app.services.audit.seo_evaluation import Page, aggregate, evaluate, indexability
from app.services.audit.seo_rules import RULES
from app.services.infra.audit_evidence import PageEvidence
from app.services.infra.cache import CacheService


SITE = "https://example.org"
BODY = "<h1>Battery guide</h1><p>AC storage systems can charge overnight when electricity demand is low.</p>"


def page(path, *, head="", body=BODY, kind="article", lang="en", extra_headers=None, status=200):
    url = SITE + path
    html = f'<html lang="{lang}"><head><title>Battery guide</title>{head}</head><body><main>{body}</main></body></html>'
    return Page(PageEvidence(url=url, final_url=url, page_type=kind, status_code=status, html=html,
                             response_headers=extra_headers or {}, response_time_ms=200))


def source():
    return SimpleNamespace(
        final_url=SITE + "/", scope_root_url=SITE + "/", robots=RobotsResult(url=SITE + "/robots.txt", exists=True, status_code=200, raw_text="User-agent: *\nAllow: /"),
        sitemap=SimpleNamespace(exists=True, invalid_xml=False, discovered_urls=[SITE + "/a"], url=SITE + "/sitemap.xml"),
        homepage=SimpleNamespace(hreflang=[]), site_signals=SimpleNamespace(company_name_detected=False, email_detected=False, phone_detected=False),
        key_pages=SimpleNamespace(about=None, contact=None), llms=SimpleNamespace(url=SITE + "/llms.txt", exists=False, status_code=404),
    )


def evaluate_sample(pages, measured=None, keywords=None, site=None, target_pages=()):
    content = SimpleNamespace(content_score=60, experience_score=60, expertise_score=60,
                              authoritativeness_score=60, trustworthiness_score=60, findings={})
    technical = SimpleNamespace(render_blocking_risk={}, checks={})
    cards, weighted, bounds, advisory = evaluate(pages, measured or {}, site or source(), technical, content,
        SimpleNamespace(checks={}, same_as=["https://www.linkedin.com/company/battery"]), {}, keywords or {}, "zh", target_pages)
    return {r["key"]: r for rows in cards.values() for r in rows}, weighted, bounds, {r["key"]: r for r in advisory}


def test_indexability_robots_canonical_sitemap_and_duplicate_evidence():
    canon = '<link rel="canonical" href="/a">'
    a = page("/a", head=canon, extra_headers={"X-Robots-Tag": "bingbot: noindex", "Link": "<https://example.org/assets>; as=script"})
    b = page("/b", head='<link rel="canonical" href="/b"><meta name="Googlebot" content="none">')
    checkout = page("/checkout", head='<meta name="robots" content="noindex">')
    site = source()
    site.sitemap.discovered_urls.append(b.url)
    rows, _, _, _ = evaluate_sample([a, b, checkout], site=site)
    assert indexability(a, site)["status"] == "eligible"
    assert indexability(b, site) == {"status": "blocked", "reasons": ["noindex"]}
    assert indexability(checkout, site)["status"] == "na"
    assert rows["index"]["earned"] == 1.5
    assert rows["index"]["applicable"] == 2
    assert rows["sitemap"]["earned"] == 1.5
    assert rows["canonical"]["earned"] == 1.5
    assert rows["unique"]["status"] == "fail"
    assert rows["unique"]["evidence"][0]["matched_urls"] == [b.url]
    assert rows["title"]["status"] == "fail"
    assert rows["depth"]["status"] == "partial"
    assert rows["hreflang"]["status"] == "na"
    site.robots.raw_text = "User-agent: Googlebot\nDisallow: /a"
    rows, _, _, _ = evaluate_sample([a], site=site)
    assert rows["robots"]["status"] == rows["canonical"]["status"] == rows["sitemap"]["status"] == "fail"


def test_multilingual_targets_require_reciprocity_and_unmeasured_targets_remain_unknown():
    links = ('<link rel="alternate" hreflang="en" href="/en/a"><link rel="alternate" hreflang="de" href="/de/a">')
    en = page("/en/a", head=links + '<link rel="canonical" href="/en/a">')
    de = page("/de/a", head=links + '<link rel="canonical" href="/de/a">', lang="de")
    rows, _, _, _ = evaluate_sample([en])
    assert rows["hreflang"]["status"] == "incomplete"
    rows, _, _, _ = evaluate_sample([en, de])
    assert rows["hreflang"]["status"] == "pass"
    de.alternates = [("de", de.url)]
    rows, _, _, _ = evaluate_sample([en, de])
    assert any(e["value"] == 0 and e.get("target") == de.url for e in rows["hreflang"]["evidence"])


def test_rendered_content_paragraphs_and_non_scoring_advice():
    a = page("/a", body=BODY + '<p>上述方法可以帮助用户在能源价格较低时安排日常用电。</p><p>battery battery battery</p><a href="https://www.linkedin.com/share">Share</a>')
    changed = a.item.html.replace("Battery guide", "Rendered title").replace(BODY, "<h1>Loaded app</h1>")
    measured = {a.url: {"rendered": changed, "overlay": {"peak_ratio": .72, "samples": 10}}}
    rows, _, bounds, advisory = evaluate_sample([a], measured, {"/a": ["AC storage"]})
    assert rows["render"]["status"] == rows["passages"]["status"] == "partial"
    assert rows["cwv_mobile"]["status"] == "unknown"
    assert advisory["keywords"]["evidence"][0]["body_count"] == 1
    assert advisory["stuffing"]["evidence"][0]["repeated_phrase"] == "battery"
    assert advisory["overlay"]["evidence"][0]["large_overlay"]
    assert [r["source"] for r in advisory["profiles"]["evidence"]] == ["sameAs"]
    assert bounds["provisional"] and bounds["min"] < bounds["max"]
    _, _, without_keywords, advice = evaluate_sample([a], measured)
    assert bounds == without_keywords and advice["keywords"]["status"] == "needs_input"


def test_na_and_unknown_have_different_denominators():
    evidence = {r.key: [{"value": 1}] for rules in RULES.values() for r in rules}
    evidence["hreflang"] = [{"value": None, "na": True}]
    weighted, bounds = aggregate(evidence, "zh")[1:]
    assert weighted["technical"]["applicable_points"] == 23
    assert weighted["technical"]["measured_points"] == 23
    assert weighted["technical"]["evidence_coverage"] == 1.0
    assert bounds == {"score": 100.0, "min": 100.0, "max": 100.0, "provisional": False, "evidence_coverage": 1.0}
    # Unknown checks stay out of the measured denominator (matching GEO / SGEO) and widen score_range.
    evidence["cwv_mobile"] = [{"value": None}]
    weighted, bounds = aggregate(evidence, "zh")[1:]
    assert weighted["performance"]["raw_score"] == 100.0
    assert weighted["performance"]["measured_points"] == 8.0
    assert weighted["performance"]["applicable_points"] == 10.0
    assert weighted["performance"]["evidence_coverage"] == 0.8
    assert bounds == {"score": 100.0, "min": 98.0, "max": 100.0, "provisional": True, "evidence_coverage": 0.98}


def test_seo_scoring_normalizes_by_effective_weight_like_geo():
    # Five dimensions score 80/100; performance (10%) is entirely unmeasured.
    evidence = {r.key: [{"value": 0.8}] for rules in RULES.values() for r in rules}
    for rule in RULES["performance"]:
        evidence[rule.key] = [{"value": None}]
    _, weighted, bounds = aggregate(evidence, "zh")
    assert weighted["performance"]["raw_score"] is None
    assert weighted["performance"]["weighted_value"] is None
    assert weighted["performance"]["effective_weight"] == 0.0
    assert weighted["performance"]["evidence_coverage"] == 0.0
    assert bounds == {"score": 80.0, "min": 72.0, "max": 82.0, "provisional": True, "evidence_coverage": 0.9}
    assert round(sum(v["weighted_value"] for v in weighted.values() if v["weighted_value"] is not None), 2) == 80.0

    # All dimensions unmeasured -> score is None, range [0, 100], provisional True.
    empty = {r.key: [{"value": None}] for rules in RULES.values() for r in rules}
    assert aggregate(empty, "zh")[2] == {
        "score": None, "min": 0.0, "max": 100.0, "provisional": True, "evidence_coverage": 0.0,
    }


def test_measurement_pipeline_reads_each_strategy_and_browser_once(monkeypatch):
    monkeypatch.setitem(settings.__dict__, "allow_playwright", True)
    monkeypatch.setitem(settings.__dict__, "seo_psi_enabled", True)
    monkeypatch.setitem(settings.__dict__, "pagespeed_api_key", "")
    a = page("/a")
    calls = []

    async def public(url):
        return url

    async def capture(self, url, **options):
        assert options["measure_overlay"] and options["mobile"]
        calls.append("browser")
        return {"request": {"status_code": 200, "final_url": url},
                "rendered_html": {"html": a.item.html}, "mobile_overlay": {"samples": 8, "peak_ratio": .3}}

    async def get(self, url, *, params):
        strategy = params["strategy"]
        calls.append(strategy)
        field = {"id": a.url, "metrics": {key: {"percentile": v} for key, v in zip(seo_measurements.METRICS, (2400, 200, 10))}}
        if strategy == "desktop":
            field["origin_fallback"] = True
        return httpx.Response(200, request=httpx.Request("GET", url),
                              json={"loadingExperience": field, "lighthouseResult": {"finalUrl": a.url}})

    monkeypatch.setattr(seo_measurements, "normalize_public_url", public)
    monkeypatch.setattr(seo_measurements.GoogleRenderService, "capture", capture)
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    data = asyncio.run(seo_measurements.measure_pages([a.item], source(), live=True))
    assert set(calls) == {"mobile", "desktop", "browser"}
    assert data[a.url]["mobile"] == (1, {"origin": None, "strategy_url": a.url, "lighthouse_performance": None,
                                         "url_field_p75": {"LCP": 2400, "INP": 200, "CLS": .1}})
    rows, _, _, _ = evaluate_sample([a], data)
    assert rows["cwv_mobile"]["earned"] == 2
    assert rows["cwv_desktop"]["status"] == "unknown"
    assert rows["render"]["earned"] == 3


def test_seo_cache_includes_measurement_settings_and_keyword_input(tmp_path, monkeypatch):
    cache = CacheService(str(tmp_path))
    def key(**extra):
        return cache.build_cache_key(SITE, "standard", task_type="site_seo_audit", **extra)[0]
    monkeypatch.setitem(settings.__dict__, "seo_psi_enabled", False)
    monkeypatch.setitem(settings.__dict__, "pagespeed_api_key", "")
    default = key()
    assert default != key(target_keywords={"/a": ["battery"]})
    monkeypatch.setitem(settings.__dict__, "seo_psi_enabled", True)
    assert key() != default


def test_linked_targets_respect_scope_and_capture_redirect_status(monkeypatch):
    a = page("/a", head='<link rel="canonical" href="/good"><link rel="alternate" hreflang="de" href="https://other.example/a">')
    site = source()
    site.sitemap.discovered_urls += [SITE + "/blocked", SITE + "/redirect"]
    site.robots.raw_text = "User-agent: *\nDisallow: /blocked"
    calls = []
    async def public(url):
        return url
    def respond(request):
        calls.append(str(request.url))
        if request.url.path == "/redirect":
            return httpx.Response(301, headers={"location": a.url})
        return httpx.Response(200, text='<html><head><link rel="canonical" href="/good"></head><main>Sample</main></html>')
    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    monkeypatch.setattr(seo_measurements, "normalize_public_url", public)
    targets = asyncio.run(seo_measurements.linked_targets([a], site))
    assert set(calls) == {SITE + "/good", SITE + "/redirect"}
    assert {p.url: p.item.status_code for p in targets}[SITE + "/redirect"] == 301


def test_p0_robots_transport_image_load_and_chinese_answer_first():
    head = (
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<link rel="stylesheet" href="/assets/app.css">'
        '<script src="http://cdn.example.org/legacy.js"></script>'
    )
    body = (
        '<h1>储能系统指南</h1>'
        '<p>家庭储能系统是指通过电池存储低谷电并在高峰期释放供电的能源设备，简而言之可以帮助用户降低电费并提升用电稳定性。</p>'
        '<h2>什么是双向逆变器？</h2>'
        '<img src="/hero.jpg" width="800" height="450" loading="lazy">'
        '<img src="/detail.jpg" width="600" height="400" loading="lazy">'
    )
    zh_page = page("/zh/guide", head=head, body=body, lang="zh-cn")
    site = source()
    site.robots.raw_text = "User-agent: Googlebot\nDisallow: /assets/\nSitemap: https://example.org/sitemap.xml"
    variants = {"http_to_https": {"value": 0.5, "redirect_codes": [302], "hops": 1}}
    content = SimpleNamespace(content_score=60, experience_score=60, expertise_score=60,
                              authoritativeness_score=60, trustworthiness_score=60, findings={})
    cards, _, _, _ = evaluate(
        [zh_page], {}, site, SimpleNamespace(render_blocking_risk={}, checks={}),
        content, SimpleNamespace(checks={}, same_as=[]), variants, {}, "zh",
    )
    rows = {r["key"]: r for rows in cards.values() for r in rows}
    # Blocked CSS render asset -> partial (0.5)
    assert rows["robots"]["status"] == "partial"
    assert rows["robots"]["evidence"][0]["blocked_assets"] == [SITE + "/assets/app.css"]
    # 302 redirect + mixed content http:// script -> partial transport
    assert rows["transport"]["status"] == "partial"
    assert any(item.get("probe") == "mixed_content" and item["value"] == 0 for item in rows["transport"]["evidence"])
    # Hero image mistakenly lazy-loaded -> penalized below 1.0
    assert rows["image_load"]["evidence"][0]["hero_lazy_misused"] == 1
    assert rows["image_load"]["status"] == "partial"
    # Chinese answer-first + Q&A heading -> full pass
    assert rows["answer"]["status"] == "pass"
    # Missing robots.txt (404) never gets full 3/3
    site.robots = RobotsResult(url=SITE + "/robots.txt", exists=False, status_code=404)
    rows_404, _, _, _ = evaluate_sample([zh_page], site=site)
    assert rows_404["robots"]["status"] == "partial"
    assert rows_404["robots"]["evidence"][0]["robots_missing"] is True


def test_p1_mobile_lang_headings_links_alt_render_schema_and_ai_restrictions():
    head = (
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta property="og:locale" content="de_DE">'
        '<meta name="robots" content="noai, nosnippet">'
    )
    body = (
        '<h1>Guide</h1><h3>Skipped H2</h3><h2></h2>'
        '<div itemscope itemtype="https://schema.org/Article"><span>Microdata</span></div>'
        '<a href="/broken">Broken</a><a href="/good" rel="nofollow">NF</a>'
        '<a href="/target"><img src="/btn.png" alt=""></a>'
        '<p>Battery storage systems help households reduce peak electricity tariffs reliably.</p>'
    )
    a = page("/a", head=head, body=body, lang="en")
    broken = page("/broken", status=404)
    site = source()
    site.robots.raw_text = (
        "User-agent: *\nAllow: /\nContent-Signal: search=no, ai-train=no\n"
        "User-agent: GPTBot\nDisallow: /\nSitemap: https://example.org/sitemap.xml"
    )
    rendered_html = a.item.html.replace(
        "</head>",
        '<script type="application/ld+json">{"@type":"Product","name":"Battery"}</script></head>',
    )
    measured = {
        a.url: {
            "rendered": rendered_html,
            "mobile_usability": {
                "inner_width": 412, "scroll_width": 480, "horizontal_overflow": True,
                "body_font_px": 11.0, "tap_targets_checked": 4, "small_tap_targets": 2,
            },
        }
    }
    rows, _, _, _ = evaluate_sample([a], measured=measured, site=site, target_pages=[broken])
    # Mobile viewport passes, mobile layout fails -> partial
    assert rows["mobile"]["status"] == "partial"
    assert any(item.get("signal") == "mobile_layout" and item.get("horizontal_overflow") for item in rows["mobile"]["evidence"])
    # HTML lang valid but conflicts with og:locale (de_DE vs en) -> partial
    assert rows["lang"]["status"] == "partial"
    assert "og_locale_mismatch" in rows["lang"]["evidence"][0]["conflicts"]
    # Heading skipped h1->h3 and empty h2 -> partial
    assert rows["h1"]["status"] == "partial"
    assert rows["h1"]["evidence"][0]["skipped_levels"] == ["h1->h3"]
    assert rows["h1"]["evidence"][0]["empty_headings"] == 1
    # Broken internal link + internal nofollow detected
    assert any(item.get("signal") == "broken_internal_links" and item["value"] == 0 for item in rows["links"]["evidence"])
    assert any(item.get("signal") == "internal_nofollow" and item["value"] == 0 for item in rows["links"]["evidence"])
    # Linked image without text or alt flagged
    assert rows["alt"]["evidence"][0]["missing_link_image_alt"] == 1
    assert rows["alt"]["status"] == "fail"
    # Render parity catches JS-only JSON-LD injection
    assert rows["render"]["evidence"][0]["matches"]["schema"] is False
    # Microdata Article detected as partial (0.5) when JSON-LD absent
    assert any(item.get("format") == "microdata_or_rdfa" and item["value"] == 0.5 for item in rows["schema_base"]["evidence"])
    assert any(item.get("signal") == "article" and item["value"] == 0.5 for item in rows["schema_type"]["evidence"])
    # AI restrictions (Content-Signal search=no + noai/nosnippet) + full crawler matrix present
    assert any(item.get("restriction") == "content_signal" for item in rows["ai_fetch"]["evidence"])
    assert any(item.get("restriction") == "ai_index_directive" for item in rows["ai_fetch"]["evidence"])
    matrix_item = next(item for item in rows["ai_fetch"]["evidence"] if item.get("signal") == "crawler_matrix")
    assert matrix_item["na"] is True
    assert matrix_item["matrix"]["GPTBot"] == {"allowed": False, "role": "training"}
    assert "Applebot-Extended" in matrix_item["matrix"]
