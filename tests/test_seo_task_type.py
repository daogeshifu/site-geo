from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from app.main import app
from app.models.audit import SEO_SCORING_VERSION
from app.services.audit.seo import SeoAuditService
from app.services.audit.seo_evaluation import aggregate
from app.services.audit.seo_rules import RULE_COUNT, RULES
from app.services.orchestration.tasks import TaskService


def test_seo_awards_the_percentage_shown_on_each_rule_card() -> None:
    service = SeoAuditService()
    docs = BeautifulSoup(TestClient(app).get("/api-doc").text, "html.parser")
    section = docs.select_one("#seo-scoring")
    assert section.select_one(".section-note").get_text(strip=True) == SEO_SCORING_VERSION
    intro = section.find("p").get_text(" ", strip=True)
    assert SEO_SCORING_VERSION in intro
    assert f"共 {RULE_COUNT} 项计分检查" in intro
    assert "合计 100 分" in intro
    assert "技术 SEO 25%" in intro
    assert "AI 搜索支持 10%" in intro
    weights = {
        card["data-seo-dimension"]: int(card.select_one(".scoring-weight").get_text().rstrip("%"))
        for card in section.select("[data-seo-dimension]")
    }
    assert weights == service.WEIGHT_PERCENT
    assert sum(weights.values()) == 100
    assert list(weights.values()) == [25, 25, 20, 10, 10, 10]
    observations = {}
    for card in section.select("[data-seo-dimension]"):
        dimension = card["data-seo-dimension"]
        items = card.select(".scoring-rule")
        assert sum(int(i["data-points"]) for i in items) == weights[dimension]
        by_key = {rule.key: rule for rule in RULES[dimension]}
        seen_keys = []
        for element in items:
            if element.has_attr("data-seo-rule-group"):
                keys = element["data-seo-rule-group"].split(",")
                assert int(element["data-points"]) == sum(by_key[k].points for k in keys)
                assert element.select_one(".scoring-rule-value").get_text(strip=True) == f"{element['data-points']}分"
                seen_keys.extend(keys)
            else:
                key = element["data-seo-rule"]
                rule = by_key[key]
                assert element.select_one(".scoring-rule-label").get_text(strip=True) == rule.title
                assert element.select_one(".scoring-rule-note").get_text(strip=True) == rule.description
                assert element.select_one(".scoring-rule-value").get_text(strip=True) == f"{rule.points}分"
                seen_keys.append(key)
        assert seen_keys == [rule.key for rule in RULES[dimension]]
        for rule in RULES[dimension]:
            assert 1 <= rule.points <= 5
            observations[rule.key] = [{"value": 1}]
    _, full, bounds = aggregate(observations, "zh")
    assert bounds == {"score": 100.0, "min": 100.0, "max": 100.0, "provisional": False, "evidence_coverage": 1.0}
    assert all(full[k]["weighted_value"] == w for k, w in weights.items())
    for evidence in observations.values():
        evidence[0]["value"] = 0
    assert aggregate(observations, "zh")[2] == {
        "score": 0.0, "min": 0.0, "max": 0.0, "provisional": False, "evidence_coverage": 1.0,
    }


def test_seo_scoring_docs_include_official_evidence_basis_for_every_dimension() -> None:
    docs = BeautifulSoup(TestClient(app).get("/api-doc").text, "html.parser")
    section = docs.select_one("#seo-scoring")
    evidence = section.select_one("#seo-evidence")
    assert evidence is not None
    assert evidence.get("data-expanded") == "false"
    assert "证据说明" in evidence.select_one(".evidence-section-head").get_text(" ", strip=True)
    assert evidence.select_one(".evidence-pillars") is not None
    toggle = evidence.select_one("[data-evidence-toggle]")
    assert toggle is not None and toggle.get("aria-expanded") == "false"
    assert "辅助检查与人工复核（不计分）" not in section.get_text()
    items = evidence.select("[data-evidence-dimension]")
    assert [item["data-evidence-dimension"] for item in items] == list(RULES.keys())
    # First dimension is shown by default; the remaining 5 dimensions are collapsed until expanded.
    assert not items[0].has_attr("data-evidence-extra")
    assert all(item.has_attr("data-evidence-extra") for item in items[1:])
    for item in items:
        links = [a["href"] for a in item.select("a[href]")]
        assert links and all(href.startswith("https://") for href in links)
        assert any("semrush.com/" in href for href in links)
        assert any("ahrefs.com/" in href for href in links)
    hrefs = {a["href"] for a in evidence.select("a[href]")}
    assert "https://pagespeed.web.dev/" in hrefs
    assert "https://developers.google.com/speed/docs/insights/v5/get-started" in hrefs
    assert "https://developers.google.com/search/docs/appearance/core-web-vitals" in hrefs
    assert "https://search.google.com/test/rich-results" in hrefs
    assert "https://developers.google.com/search/docs/appearance/structured-data/intro-structured-data" in hrefs
    assert "https://developers.google.com/search/docs/appearance/structured-data/sd-policies" in hrefs
    assert "https://developers.google.com/search/docs/appearance/ai-features" in hrefs
    assert "https://www.semrush.com/blog/semrush-ai-overviews-study/" in hrefs
    assert "https://ahrefs.com/blog/ai-overview-brand-correlation/" in hrefs


def test_seo_scoring_docs_include_formula_and_calculation_rules() -> None:
    docs = BeautifulSoup(TestClient(app).get("/api-doc").text, "html.parser")
    section = docs.select_one("#seo-scoring")
    formula = section.select_one(".scoring-formula")
    assert formula is not None
    assert formula.select_one("strong").get_text(strip=True) == "SEO 总分"
    assert formula.select_one("p").get_text(strip=True) == "Σ（有效维度分 × 维度权重）÷ 有效权重之和"
    formula_note = formula.select_one("span").get_text(" ", strip=True)
    assert "维度分 = 维度已获积分 ÷ 维度已测积分 × 100" in formula_note
    assert "证据覆盖率" in formula_note
    headings = [node.get_text(strip=True) for node in section.select("h3.subheading")]
    assert "统一计分与汇总规则" in headings
    rules_text = section.get_text(" ", strip=True)
    assert "已测积分 = 基础满分 × 已核验样本数 ÷ 适用样本数" in rules_text
    assert "score_range.min" in rules_text
    assert "score_range.max" in rules_text


def test_task_service_exposes_seo_step_order() -> None:
    service = TaskService()
    assert service._step_order_for("site_seo_audit") == ["discovery", "seo", "summary"]


def test_sgeo_task_uses_one_unified_diagnosis_step() -> None:
    service = TaskService()
    assert service._step_order_for("site_geo_audit") == [
        "discovery", "sgeo", "observation", "summary",
    ]


def test_seo_issues_put_critical_p0_blockers_first() -> None:
    service = SeoAuditService()
    base = {
        "status": "fail", "category": "Technical SEO", "scope": "sitewide",
        "failure": "failure", "evidence": "evidence", "impact": "impact",
        "recommendation": "fix", "effort": "1 hour", "difficulty": "low", "owner": "Engineering",
    }
    issues = service._issue_results([
        {**base, "id": "CHK-003", "priority": "P1", "severity": "medium"},
        {**base, "id": "CHK-001", "priority": "P0", "severity": "high"},
        {**base, "id": "CHK-004", "priority": "P0", "severity": "critical"},
    ])
    assert [(item.priority, item.severity) for item in issues] == [
        ("P0", "critical"), ("P0", "high"), ("P1", "medium")
    ]
    assert [item.check_item for item in issues] == ["HTTPS", "Robots", "Analytics"]


def test_seo_issue_check_items_are_localized_and_concise() -> None:
    service = SeoAuditService()
    base = {
        "status": "fail", "category": "On-Page SEO", "scope": "sitewide",
        "failure": "页面标题异常", "evidence": "homepage", "impact": "impact",
        "recommendation": "fix", "effort": "1 hour", "difficulty": "low", "owner": "SEO",
        "id": "CHK-014", "priority": "P1", "severity": "high",
    }
    assert service._issue_results([base], feedback_lang="zh")[0].check_item == "页面标题"
    assert service._issue_results([base], feedback_lang="en")[0].check_item == "Title"


def test_seo_checklist_syncs_v3_rule_failures_and_marks_missing_analytics_unknown() -> None:
    service = SeoAuditService()
    checks = [
        {"id": "CHK-014", "check": "Title", "status": "pass", "failure": "old", "summary": "ok", "evidence": ""},
        {"id": "CHK-004", "check": "HTTPS", "status": "pass", "failure": "old", "summary": "ok", "evidence": ""},
    ]
    rule_scores = {
        "on_page": [{
            "key": "title", "title": "Title 页面标题", "status": "fail",
            "evidence": [{"url": "https://example.com/dup", "value": 0.0, "duplicate_urls": ["https://example.com/a"]}],
        }],
        "technical": [{
            "key": "transport", "title": "HTTPS 与主域统一", "status": "partial",
            "evidence": [{"url": "https://example.com/mixed", "value": 0.0, "probe": "mixed_content"}],
        }],
    }
    service._apply_scored_checks(checks, rule_scores, {"http_to_https": {"value": 1.0}}, "zh")
    assert checks[0]["status"] == "fail"
    assert "https://example.com/dup" in checks[0]["evidence"]
    assert checks[1]["status"] == "fail"
    assert "https://example.com/mixed" in checks[1]["evidence"]
