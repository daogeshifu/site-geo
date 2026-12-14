from __future__ import annotations

from fastapi import APIRouter

from app.models.requests import GoogleCrawlerTestRequest
from app.models.responses import success_response
from app.services.google_crawler import (
    GoogleRenderService,
    GooglebotService,
    build_crawler_overview,
)


router = APIRouter(include_in_schema=False)
googlebot_service = GooglebotService()
google_render_service = GoogleRenderService()


def _render_fallback_options(googlebot_result: dict) -> dict:
    access = googlebot_result.get("access") or {}
    if not access.get("browser_fallback_used"):
        return {}
    return {
        "user_agent": access.get("fallback_user_agent"),
        "mode": "browser_fallback",
    }


def _render_target_url(googlebot_result: dict) -> str:
    access = googlebot_result.get("access") or {}
    control_request = googlebot_result.get("control_request") or {}
    request = googlebot_result.get("request") or {}
    if access.get("browser_fallback_used") and control_request.get("final_url"):
        return str(control_request["final_url"])
    return str(request["final_url"])


async def _run_full_test(url: str) -> dict:
    googlebot_run = await googlebot_service.run(url)
    render_result = await google_render_service.test(
        _render_target_url(googlebot_run.result),
        initial_html=googlebot_run.html,
        crawl_allowed=googlebot_run.result["crawlability"]["allowed"],
        **_render_fallback_options(googlebot_run.result),
    )
    scores = [
        value
        for value in (googlebot_run.result.get("score"), render_result.get("score"))
        if isinstance(value, int)
    ]
    return {
        "url": url,
        "status": (
            "failed"
            if "failed" in {googlebot_run.result["status"], render_result["status"]}
            else "warning"
            if {googlebot_run.result["status"], render_result["status"]}.intersection({"warning", "skipped"})
            else "passed"
        ),
        "score": round(sum(scores) / len(scores)) if scores else None,
        "overview": build_crawler_overview(
            googlebot_run.result,
            render_result,
        ),
        "googlebot": googlebot_run.result,
        "google_render": render_result,
        "disclaimer": (
            "这是基于公开 Googlebot UA 与本地 Chromium 的近似模拟，不来自 Google IP，"
            "不能替代 Search Console URL Inspection 或 Rich Results Test。"
        ),
    }


@router.post("/api/v1/google-crawler/test")
async def test_google_crawler(payload: GoogleCrawlerTestRequest) -> dict:
    """仅兼容 IDTCPack 的 /seo/google-crawler-test 工具。"""
    return success_response(await _run_full_test(payload.url))
