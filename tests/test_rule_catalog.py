import hashlib
import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.api import demo_access
from app.main import app
from app.models.audit import SEO_SCORING_VERSION
from app.models.geo import GEO_SCORING_VERSION
from app.models.sgeo import SGEO_SCORING_VERSION
from app.services.audit import geo, seo_rules, sgeo
from app.services.audit.catalog import catalog_for
from app.services.audit.seo_evaluation import aggregate


@pytest.mark.parametrize("kind,task_type,version,count", [
    ("seo", "site_seo_audit", SEO_SCORING_VERSION, 37),
    ("geo", "site_geo_only_audit", GEO_SCORING_VERSION, 27),
    ("sgeo", "site_geo_audit", SGEO_SCORING_VERSION, 31),
])
def test_catalog_matches_scoring_order_and_points(kind, task_type, version, count):
    catalog = catalog_for(kind)
    assert (catalog["kind"], catalog["task_type"], catalog["scoring_version"]) == (kind, task_type, version)
    dimensions = catalog["dimensions"]
    rules = catalog["rules"]
    assert len(dimensions) == 6
    assert len({r["id"] for r in rules}) == len(rules) == catalog["rule_count"] == count
    assert sum(r["max_points"] for r in rules) == 100
    for dim in dimensions:
        points = sum(r["max_points"] for r in rules if r["dimension"] == dim["key"])
        assert 0 < dim["weight"] == points / 100
    if kind == "seo":
        cards, _, _ = aggregate({}, "zh")
        assert [d["key"] for d in dimensions] == list(cards)
        assert [(r["id"], r["dimension"], r["max_points"], r["label"]) for r in rules] == [
            (row["key"], key, row["max_points"], row["title"]) for key, rows in cards.items() for row in rows
        ]
        assert not {r["id"] for r in rules}.intersection(r.key for r in seo_rules.ADVISORIES)
    else:
        engine = geo if kind == "geo" else sgeo
        assert [d["key"] for d in dimensions] == list(engine.DIMENSIONS)
        assert [(r["id"], r["dimension"], r["max_points"], r["label"], r["label_en"]) for r in rules] == engine.RULES

    digest = catalog.pop("rules_hash")
    payload = json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert digest == hashlib.sha256(payload.encode("utf-8")).hexdigest()
    rules.clear()
    assert catalog_for(kind)["rules_hash"] == digest


def test_rules_hash_tracks_scoring_catalog_changes(monkeypatch):
    original = catalog_for("geo")["rules_hash"]
    monkeypatch.setattr(geo.GeoAuditService, "RULES", list(reversed(geo.RULES)))
    assert catalog_for("geo")["rules_hash"] != original


def test_catalog_routes_require_token_and_return_the_same_rules(monkeypatch):
    settings = replace(demo_access.settings, api_token_required=True, demo_access_token="catalog-test")
    monkeypatch.setattr(demo_access, "settings", settings)
    monkeypatch.setattr(demo_access.demo_token_store, "log_usage", lambda entry: None)
    client = TestClient(app)
    base = "/api/v1/rules"
    assert client.get(base).status_code == 401
    assert client.get(f"{base}/seo").status_code == 401
    client.headers["X-API-Token"] = "catalog-test"
    response = client.get(base)
    assert response.status_code == 200 and response.json()["success"] is True
    catalogs = response.json()["data"]
    assert list(catalogs) == ["seo", "geo", "sgeo"]
    for kind, catalog in catalogs.items():
        single = client.get(f"{base}/{kind}")
        assert single.status_code == 200 and single.json()["success"] is True
        assert single.json()["data"] == catalog == catalog_for(kind)
    assert client.get(f"{base}/other").status_code == 422
    with pytest.raises(ValueError):
        catalog_for("other")
