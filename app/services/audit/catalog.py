"""Read-only projections of the scoring engines' current rule definitions."""
from __future__ import annotations

import hashlib
import json
from typing import Literal, get_args

from app.models.audit import SEO_SCORING_VERSION
from app.services.audit import seo_rules
from app.services.audit.geo import GeoAuditService
from app.services.audit.sgeo import SgeoAuditService


RuleKind = Literal["seo", "geo", "sgeo"]
RULE_KINDS = get_args(RuleKind)


def catalog_for(kind: str) -> dict:
    """Return a fresh catalog in engine order, excluding advisory and coverage lists.

    The digest covers the version and published metadata. Changes to evaluator
    behavior that leave the metadata unchanged need a scoring version bump.
    """
    if kind == "seo":
        task_type = "site_seo_audit"
        version = SEO_SCORING_VERSION
        dimensions = [
            {"key": key, "label": seo_rules.DIMENSION_NAMES[key], "weight": points / 100}
            for key, points in seo_rules.WEIGHT_PERCENT.items()
        ]
        rules = [
            {"id": rule.key, "dimension": key, "label": rule.title,
             "label_en": rule.english, "max_points": rule.points}
            for key, group in seo_rules.RULES.items() for rule in group
        ]
    elif kind in {"geo", "sgeo"}:
        # The historical site_geo_audit task name is retained for unified SGEO.
        task_type = "site_geo_only_audit" if kind == "geo" else "site_geo_audit"
        service = GeoAuditService if kind == "geo" else SgeoAuditService
        version = service.SCORING_VERSION
        dimensions = [
            {"key": key, "label": label, "weight": points / 100}
            for key, (points, label, _) in service.DIMENSIONS.items()
        ]
        rules = [
            {"id": rule_id, "dimension": key, "label": label,
             "label_en": label_en, "max_points": points}
            for rule_id, key, points, label, label_en in service.RULES
        ]
    else:
        raise ValueError(f"Unknown audit kind: {kind}")

    catalog = {
        "kind": kind,
        "task_type": task_type,
        "scoring_version": version,
        "dimensions": dimensions,
        "rules": rules,
        "rule_count": len(rules),
    }
    canonical = json.dumps(catalog, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    catalog["rules_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return catalog
