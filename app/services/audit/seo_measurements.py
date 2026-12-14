"""Optional browser and PSI evidence, bounded to one representative per sampled template."""
from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import settings
from app.core.exceptions import AppError
from app.models.geo import GeoAuditResult
from app.services.google_crawler.google_render import GoogleRenderService
from app.services.google_crawler.googlebot import GOOGLEBOT_SMARTPHONE_UA
from app.services.infra.audit_evidence import PageEvidence
from app.services.audit.geo import verified_render_html
from app.services.audit.seo_evaluation import Page, UTILITY_PATH, absolute
from app.utils.public_url import normalize_public_url
from app.utils.robots_parser import inspect_robot_path
from app.utils.url_utils import is_internal_url, normalize_url


@dataclass
class SharedAuditEvidence:
    """One task's SGEO observations, reused by SEO without an additional site crawl."""

    live: bool = False
    geo: GeoAuditResult | None = None
    measurements: dict[str, dict[str, Any]] = field(default_factory=dict)
    # None means not attempted. An empty target list is a completed observation.
    targets: list[Page] | None = None


def representative_pages(pages) -> list[PageEvidence]:
    """Prefer the first readable page per type without dropping unverified types."""
    selected: dict[str, Page] = {}
    for page in pages:
        if UTILITY_PATH.search(urlsplit(page.item.url).path):
            continue
        if page.kind not in selected or (page.readable and not selected[page.kind].readable):
            selected[page.kind] = page
    return [page.item for page in selected.values()]


METRICS = {
    "LARGEST_CONTENTFUL_PAINT_MS": ("LCP", 2500, 4000),
    "INTERACTION_TO_NEXT_PAINT": ("INP", 200, 500),
    "CUMULATIVE_LAYOUT_SHIFT_SCORE": ("CLS", 0.1, 0.25),
}


def psi_observation(payload, url):
    if not isinstance(payload, dict):
        return None, {"reason": "invalid_psi_response"}
    lighthouse = payload.get("lighthouseResult") or {}
    field = payload.get("loadingExperience") or {}
    origin = (payload.get("originLoadingExperience") or {}).get("id")
    final = lighthouse.get("finalDisplayedUrl") or lighthouse.get("finalUrl")
    note = {"origin": origin, "strategy_url": url}
    if (payload.get("error") or lighthouse.get("runtimeError") or not final
            or normalize_url(final) != normalize_url(url)):
        return None, {**note, "reason": "target_unverified"}
    # HTTP errors can still produce a Lighthouse performance number.
    audits = lighthouse.get("audits") or {}
    http_status = audits.get("http-status-code") or {}
    title = ((audits.get("document-title") or {}).get("details") or {}).get("items") or []
    if http_status.get("score") == 0 or any("captcha" in str(item).lower() for item in title):
        return None, {**note, "reason": "error_page"}
    note["lighthouse_performance"] = (lighthouse.get("categories", {}).get("performance") or {}).get("score")
    if field.get("origin_fallback") or field.get("originFallback") or not field.get("id") or normalize_url(field["id"]) != normalize_url(url):
        return None, {**note, "reason": "no_url_field_data"}
    values, points = {}, []
    for key, (name, good, poor) in METRICS.items():
        value = (field.get("metrics", {}).get(key) or {}).get("percentile")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            return None, {**note, "reason": "incomplete_url_metrics", "available": values}
        # PSI v5 exposes CLS in hundredths, unlike the Lighthouse numericValue.
        value = value / 100 if name == "CLS" else value
        values[name] = value
        points.append(1 if value <= good else 0.5 if value <= poor else 0)
    return sum(points) / len(points), {**note, "url_field_p75": values}


async def measure_pages(representatives, discovery, *, live, reuse_render_notes=False):
    measurements = {}
    limit = asyncio.Semaphore(2)
    renderer = GoogleRenderService()

    async def browser(item, data):
        if item.rendered_html is not None:
            data["rendered"] = item.rendered_html
            return
        if reuse_render_notes and item.render_note:
            data["render_note"] = item.render_note
            return
        if not (live and settings.allow_playwright):
            return
        async with limit:
            try:
                result = await renderer.capture(item.final_url, user_agent=GOOGLEBOT_SMARTPHONE_UA,
                                                initial_html=item.html, mobile=True, measure_overlay=True)
                data["render_note"] = result.get("code") or "rendered_target_unverified"
                rendered = verified_render_html(result, item.final_url)
                if rendered:
                    data.update(rendered=rendered, overlay=result.get("mobile_overlay"),
                                mobile_usability=result.get("mobile_usability"))
            except Exception:
                data["render_note"] = "measurement_unavailable"

    async def psi(item, strategy, data, client):
        if not (live and (settings.seo_psi_enabled or settings.pagespeed_api_key)):
            return
        async with limit:
            try:
                await normalize_public_url(item.final_url)
                params = {"url": item.final_url, "strategy": strategy, "category": "performance"}
                if settings.pagespeed_api_key:
                    params["key"] = settings.pagespeed_api_key
                response = await client.get("https://www.googleapis.com/pagespeedonline/v5/runPagespeed", params=params)
                response.raise_for_status()
                data[strategy] = psi_observation(response.json(), item.final_url)
            except (ValueError, TypeError, AttributeError, httpx.HTTPError, RuntimeError):
                data[strategy] = (None, {"reason": "psi_unavailable"})
            except AppError:
                data[strategy] = (None, {"reason": "target_unverified"})

    async with httpx.AsyncClient(timeout=45.0) as client:
        jobs = []
        for item in representatives:
            data = measurements[item.url] = {}
            allowed = inspect_robot_path(discovery.robots, item.url, crawlers=["Googlebot"])["Googlebot"]
            if not item.html or item.error or item.status_code != 200 or (live and allowed is not True):
                continue
            jobs.append(browser(item, data))
            jobs.extend(psi(item, strategy, data, client) for strategy in ("mobile", "desktop"))
        await asyncio.gather(*jobs)
    return measurements


async def linked_targets(pages, discovery):
    """Check a bounded set of unsampled same-origin targets, without following redirects."""
    origin = urlsplit(discovery.final_url)[:2]
    known = {url for p in pages for url in (p.item.url, p.url)}
    wanted = []
    canonicals = [p.canonical for p in pages if p.readable]
    alternates = [u for p in pages if p.readable for _, u in p.alternates]
    scope = discovery.scope_root_url or discovery.final_url
    sitemap_urls = [u for u in discovery.sitemap.discovered_urls if absolute(scope, u) and is_internal_url(scope, u)]
    for candidates in (canonicals, alternates, sitemap_urls):
        taken = 0
        for target in candidates:
            if not target or target in known or not absolute(discovery.final_url, target) or urlsplit(target)[:2] != origin:
                continue
            known.add(target)
            if inspect_robot_path(discovery.robots, target, crawlers=["Googlebot"])["Googlebot"] is not True:
                continue
            wanted.append(target)
            taken += 1
            if taken == 3:
                break
    async def fetch(target, client):
        limit = 512_000
        try:
            await normalize_public_url(target)
            async with client.stream("GET", target) as response:
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk[:limit + 1 - len(body)])
                    if len(body) > limit:
                        break
                source = body[:limit].decode(response.encoding or "utf-8", errors="replace")
                return Page(PageEvidence(url=target, final_url=target, page_type="reference",
                                         status_code=response.status_code, response_headers=dict(response.headers),
                                         html=source, source_truncated=len(body) > limit))
        except (AppError, httpx.HTTPError, ValueError, LookupError):
            return Page(PageEvidence(url=target, final_url=target, page_type="reference", error="target_unverified"))
    if not wanted:
        return []
    async with httpx.AsyncClient(timeout=settings.request_timeout_seconds, headers={"User-Agent": GOOGLEBOT_SMARTPHONE_UA},
                                 limits=httpx.Limits(max_connections=3)) as client:
        return await asyncio.gather(*(fetch(u, client) for u in wanted))
