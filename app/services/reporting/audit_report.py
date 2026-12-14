"""Stable, presentation-only projection of one completed site audit.

Native modules remain available. This projection is frozen before the task is
cached, so later exports never consult a newer rule catalog or re-score pages.
"""
from __future__ import annotations

import json
from collections import defaultdict

from app.services.audit.catalog import catalog_for

SCHEMA_VERSION = "1.0"


def _text(value) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def _seo_rows(module):
    # The remediation checklist and the scoring rules have distinct IDs.
    checks = [
        dict(id=row["key"], dimension=key, label=row["title"], max_points=row["max_points"],
             status=row["status"], evidence=_text(row.get("evidence")), recommendation="",
             earned_points=row["earned"], measured_points=row["measured_points"])
        for key, rows in module["rule_scores"].items() for row in rows
    ]
    issues = []
    for issue in module["issues_table"]:
        evidence = issue["evidence"]
        urls = [s for s in evidence.split(", ") if s.startswith(("https://", "http://")) and not any(c.isspace() for c in s)]
        issues.append(dict(
            id=issue["issue_id"], label=issue["check_item"], priority=issue["priority"],
            evidence=evidence, description=issue["description"], urls=urls,
            recommendation=issue["recommendation"], acceptance_criteria=issue["acceptance_criteria"],
            owner_team=issue["owner_team"],
        ))
    return checks, issues


def _readiness_rows(module):
    affected = defaultdict(list)
    for page in module["pages"]:
        for dimension in page["dimensions"].values():
            for row in dimension["checks"]:
                if row["blocker"] or row["status"] in {"fail", "partial"}:
                    affected[row["id"]].append((page["url"], row))
    checks, issues = [], []
    for key, dimension in module["dimensions"].items():
        for row in dimension["checks"]:
            rule_id = row["id"]
            details = _text(row["evidence"])
            checks.append(dict(
                id=rule_id, dimension=key, label=row["label"], max_points=row["max_points"],
                status=row["status"], evidence=details, recommendation=row["recommendation"],
                blocker=row["blocker"], value=row["value"],
            ))
            if not affected[rule_id]:
                # A mixture of pass and unknown can yield partial without a fault.
                continue
            items = sorted(affected[rule_id], key=lambda pair: (not pair[1]["blocker"], pair[1]["status"] != "fail"))
            priority = "P0" if row["blocker"] else "P1" if key in {"access", "discovery", "extraction"} else "P2"
            issues.append(dict(
                id=rule_id, label=row["label"], priority=priority,
                evidence=_text(items[0][1]["evidence"]) or details,
                urls=list(dict.fromkeys(url for url, _ in items)),
                recommendation=row["recommendation"], acceptance_criteria=row["acceptance_criteria"],
            ))
    # Keep the engine's order within each priority (SGEO uses lost points).
    order = {label: idx for idx, label in enumerate(module["issues"])}
    issues.sort(key=lambda item: (item["priority"], order.get(item["label"], len(order))))
    return checks, issues


def build_report(kind: str, module: dict, snapshot_id: str) -> dict:
    """Project a freshly evaluated native module, never an unversioned archive."""
    catalog = catalog_for(kind)
    if catalog["scoring_version"] != module["scoring_version"]:
        raise ValueError("The audit result and its scoring catalog have different versions")
    seo = kind == "seo"
    pages = module["sampled_pages" if seo else "pages"]
    bounds = module["score_range"]
    checks, issues = _seo_rows(module) if seo else _readiness_rows(module)
    dimensions = [
        {k: dim[k] for k in ("key", "label", "weight", "score", "evidence_coverage",
                              "earned_points", "measured_points", "applicable_points")}
        for dim in module["dimensions"].values()
    ]
    actual = {c["id"]: (c["dimension"], c["max_points"]) for c in checks}
    expected = {r["id"]: (r["dimension"], r["max_points"]) for r in catalog["rules"]}
    if actual != expected or len(actual) != len(checks) or (
        [(d["key"], d["weight"]) for d in dimensions] != [(d["key"], d["weight"]) for d in catalog["dimensions"]]
    ):
        raise ValueError("The audit result does not match its scoring catalog")
    return dict(
        schema_version=SCHEMA_VERSION, kind=kind, scoring_version=module["scoring_version"],
        rules_hash=catalog["rules_hash"], snapshot_id=snapshot_id,
        score=module["overall_score" if seo else "score"],
        score_range=[bounds["min"], bounds["max"]] if seo else bounds,
        evidence_coverage=module["evidence_coverage"] if seo else module["coverage"]["evidence_coverage"],
        status=module["status"], provisional=module["provisional"], sampled_pages=len(pages),
        dimensions=dimensions, checks=checks, issues=issues,
        pages=[{key: page.get(key) for key in ("url", "title", "page_type", "status_code", "score", "fetched_at")}
               for page in pages],
        advisories=[dict(id=a["key"], label=a["title"], status=a["status"],
                         evidence=a.get("note") or _text(a.get("evidence"))) for a in module.get("advisories", [])],
    )
