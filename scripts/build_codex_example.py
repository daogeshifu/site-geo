"""Build the Codex offline example from three synthetic pages with the real engines.

Run from the development checkout with .venv/bin/python -B scripts/build_codex_example.py.
Only the resulting JSON goes into the plugin.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "codex-plugin" / "example.json"


def reject_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise RuntimeError("The example must be built entirely offline")


async def example_task():
    from app.services.audit.seo import SeoAuditService
    from app.services.audit.seo_measurements import SharedAuditEvidence
    from app.services.audit.sgeo import SgeoAuditService
    from app.services.reporting.audit_report import build_report
    from demo import example

    site, pages = example()
    if site.url != "https://example.com/" or any(not p.url.startswith(site.url) for p in pages):
        raise ValueError("Only use the bundled synthetic site")
    shared = SharedAuditEvidence(live=False)
    args = dict(page_evidence=pages, shared=shared, run_live_probes=False, feedback_lang="zh")
    combined = await SgeoAuditService().audit(site.url, site, **args)
    search = await SeoAuditService().audit(site.url, site, **args)
    batch = "synthetic-example-meter-v1"
    reports = {
        kind: build_report(kind, module.model_dump(mode="json"), batch)
        for kind, module in (("sgeo", combined), ("geo", shared.geo), ("seo", search))
    }
    # Retain per-page evidence for the detailed SGEO template without transport data.
    details = combined.model_dump(mode="json", include={
        "scoring_version": True, "score": True, "score_range": True, "status": True,
        "readiness_status": True, "provisional": True, "coverage": True, "blockers": True,
        "dimensions": True, "advisories": True,
        "pages": {"__all__": {"url", "final_url", "page_type", "title", "status_code",
                             "score", "status", "dimensions", "blockers"}},
    })
    return dict(demo=True, url=site.url, target_locale=site.resolved_target_locale,
                status="completed", include_all=True, task_type="site_geo_audit",
                result=dict(sgeo=details, audit_report=reports.pop("sgeo"), companion_reports=reports))


if __name__ == "__main__":
    sys.path[:0] = [str(ROOT), str(ROOT / "skills/audit-sgeo/scripts")]
    sys.addaudithook(reject_network)
    with patch.dict(os.environ, {"MYSQL_ENABLED": "false", "SEMRUSH_ENABLED": "false",
                                 "ALLOW_PLAYWRIGHT": "false", "SEO_PSI_ENABLED": "false",
                                 "PAGESPEED_API_KEY": "", "OPENROUTER_API_KEY": ""}), \
            patch("dotenv.load_dotenv", return_value=False):
        task = asyncio.run(example_task())
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(task, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(OUTPUT)
