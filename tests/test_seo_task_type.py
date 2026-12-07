from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from app.main import app
from app.models.audit import SEO_SCORING_VERSION
from app.services.audit.seo import SeoAuditService
from app.services.orchestration.tasks import TaskService


def test_seo_awards_the_percentage_shown_on_each_rule_card() -> None:
    service = SeoAuditService()
    docs = BeautifulSoup(TestClient(app).get("/api-doc").text, "html.parser")
    section = docs.select_one("#seo-scoring")
    assert section.select_one(".section-note").get_text(strip=True) == SEO_SCORING_VERSION
    weights = {
        card["data-seo-dimension"]: int(card.select_one(".scoring-weight").get_text().rstrip("%"))
        for card in section.select("[data-seo-dimension]")
    }
    assert weights == service.WEIGHT_PERCENT
    assert sum(weights.values()) == 100
    for table in section.select("article table"):
        assert table.select_one("thead th:last-child").get_text(strip=True) == "维度内满分"
        maxima = [int(cell.get_text(strip=True).removesuffix(" 分")) for cell in table.select("tbody td")]
        assert sum(maxima) == 100
        assert table.select_one("tfoot td").get_text(strip=True) == "100 分"
    assert len(section.select("article table")) == len(weights)
    for key, weight in weights.items():
        score, rows = service._weighted_score({key: 100})
        assert score == weight
        assert rows[key]["raw_weight"] == rows[key]["normalized_weight"] == weight / 100
        assert rows[key]["weighted_value"] == weight
    assert service._weighted_score({"content_quality": 80})[0] == 20
    assert service._weighted_score(dict.fromkeys(weights, 100))[0] == 100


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
