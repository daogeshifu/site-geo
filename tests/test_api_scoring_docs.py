"""Check the rendered integration examples against the actual API models."""
import json

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from app.main import app
from app.models.task import TaskAuditRequest
from app.services.audit.catalog import RULE_KINDS, catalog_for
from app.services.reporting.audit_report import SCHEMA_VERSION


def test_documented_catalog_and_report_match_server_contract():
    response = TestClient(app).get("/api-doc")
    assert response.status_code == 200
    doc = BeautifulSoup(response.text, "html.parser")
    assert [n.text for n in doc.select("#rule-catalog .endpoint code")] == [
        "/api/v1/rules", "/api/v1/rules/{kind}",
    ]
    for kind in RULE_KINDS:
        catalog = catalog_for(kind)
        row = doc.select_one(f'#create-task [data-audit-kind="{kind}"]')
        assert row.find("code").text == catalog["task_type"]
        assert f"{catalog['rule_count']} 项计分检查" in row.text
        assert row.find("a").text == catalog["scoring_version"]
        assert doc.select_one(f"#{kind}-scoring .section-note").text == catalog["scoring_version"]

    request = TaskAuditRequest.model_validate_json(doc.select_one("#create-task pre code").text)
    assert request.include_all and request.task_type == catalog_for("sgeo")["task_type"]
    status = doc.select_one("#task-status")
    assert all(f"result.companion_reports.{kind}" in status.text for kind in ("seo", "geo"))
    result = json.loads(status.select_one("pre code").text)["data"]["result"]
    report = result["audit_report"]
    assert report["schema_version"] == SCHEMA_VERSION
    assert report["rules_hash"] == catalog_for("sgeo")["rules_hash"]
    for key in ("audit_report", "sgeo", "summary"):
        assert result[key]["scoring_version"] == catalog_for("sgeo")["scoring_version"]
    assert report["score"] == result["sgeo"]["score"] == result["summary"]["sgeo_score"]
