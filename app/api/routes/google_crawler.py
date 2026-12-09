from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Request

from app.api.demo_access import require_demo_token
from app.models.requests import CrawlerTestRequest, GoogleCrawlerTestRequest
from app.models.responses import success_response
from app.services.crawlers.catalog import PLATFORMS, REVIEWED_ON
from app.services.crawlers.simulation import simulate
from app.services.google_crawler import (
    GoogleRenderService,
    GooglebotService,
    build_crawler_overview,
)


router = APIRouter(tags=["爬虫测试"])
googlebot_service = GooglebotService()
google_render_service = GoogleRenderService()


@router.get("/api/v1/crawler/platforms")
async def crawler_platforms() -> dict:
    """列出全部可选平台、分组、抓取标识、渲染能力、身份类别与官方资料来源。"""
    return success_response({"reviewed_on": REVIEWED_ON, "platforms": [asdict(p) for p in PLATFORMS]})


@router.post("/api/v1/crawler/test")
async def test_platform_crawler(payload: CrawlerTestRequest) -> dict:
    """以所选平台与爬虫标识模拟公开网页抓取；先核验 robots.txt，支持渲染的平台（google / baidu / bing）另返回 Chromium 渲染结果。"""
    return success_response(await simulate(payload.url, payload.platform, payload.agent))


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


@router.post("/api/v1/google-crawler/googlebot")
async def test_googlebot(payload: GoogleCrawlerTestRequest) -> dict:
    """仅运行 Googlebot Smartphone 抓取与可索引性检测。"""
    return success_response(await googlebot_service.test(payload.url))


@router.post("/api/v1/google-crawler/google-render")
async def test_google_render(payload: GoogleCrawlerTestRequest) -> dict:
    """运行抓取前置检查与 Chromium 渲染检测。"""
    googlebot_run = await googlebot_service.run(payload.url)
    result = await google_render_service.test(
        _render_target_url(googlebot_run.result),
        initial_html=googlebot_run.html,
        crawl_allowed=googlebot_run.result["crawlability"]["allowed"],
        **_render_fallback_options(googlebot_run.result),
    )
    return success_response(result)


@router.post("/api/v1/google-crawler/test")
async def test_google_crawler(payload: GoogleCrawlerTestRequest) -> dict:
    """一次返回 Googlebot 与 Google Render 两项检测结果。"""
    return success_response(await _run_full_test(payload.url))


@router.post("/api/v1/demo/google-crawler/test", include_in_schema=False)
async def test_google_crawler_demo(request: Request, payload: GoogleCrawlerTestRequest) -> dict:
    """Demo 页面专用入口，复用现有 X-Demo-Token 保护。"""
    require_demo_token(request)
    return success_response(await _run_full_test(payload.url))
