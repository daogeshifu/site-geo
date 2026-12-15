from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app.api.demo_access import API_TOKEN_HEADER, DEMO_TOKEN_HEADER, is_demo_token_enabled, require_demo_token
from app.api.routes.report import build_task_report_response
from app.api.routes.tasks import build_pending_graph_payload, task_service
from app.core.exceptions import AppError
from app.models.responses import success_response
from app.models.task import TaskAuditRequest
from app.services.reporting.site_pages import task_site_pages
from app.services.audit.catalog import RULE_KINDS, catalog_for
from app.services.audit.seo_rules import ADVISORIES, DIMENSION_NAMES, RULES, WEIGHT_PERCENT
from app.services.reporting.audit_report import SCHEMA_VERSION as AUDIT_REPORT_SCHEMA_VERSION
from app.services.reporting.seo_excel import build_seo_excel_export
from app.services.infra.page_sources import read_page_source

# Demo 路由：返回模板化后的交互式 GEO 审计控制台页面
router = APIRouter(tags=["demo"])

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "web" / "templates" / "demo.html"
templates = Jinja2Templates(directory=TEMPLATE_PATH.parent)
API_DOC_TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "web" / "templates" / "api-doc.html"
SITE_SPIDER_URL = "http://101.33.118.104:8765/"
CRAWLER_TEST_URL = f"{SITE_SPIDER_URL}crawler-test"
templates.env.globals.update(site_spider_url=SITE_SPIDER_URL, crawler_test_url=CRAWLER_TEST_URL)


@router.get("/", response_class=HTMLResponse)
async def demo_page(request: Request) -> HTMLResponse:
    """返回 demo 模板页面。

    页面主体、样式和脚本都已拆分到:
    - app/web/templates/demo.html
    - app/web/static/css/demo.css
    - app/web/static/js/demo/
    """
    return templates.TemplateResponse(
        request=request, name=TEMPLATE_PATH.name, context={"active_page": "audit"},
    )


@router.api_route("/google-crawler-test", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/crawler-test", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/crawler-test/{platform_id}", methods=["GET", "HEAD"], include_in_schema=False)
async def redirect_crawler_test(request: Request) -> RedirectResponse:
    """旧书签直达 Site Spider，仅保留平台和表单预填参数。"""
    platform = request.path_params.get("platform_id")
    if platform and not re.fullmatch(r"[a-z0-9_-]{1,40}", platform):
        raise HTTPException(404, "未知的爬虫平台")
    target = f"{CRAWLER_TEST_URL}/{platform}" if platform else CRAWLER_TEST_URL
    query = urlencode({k: request.query_params[k] for k in ("url", "agent") if request.query_params.get(k)})
    return RedirectResponse(
        f"{target}?{query}" if query else target, status_code=302, headers={"Referrer-Policy": "no-referrer"},
    )


@router.get("/api-doc", response_class=HTMLResponse)
async def api_doc_page(request: Request) -> HTMLResponse:
    """返回独立的 API 接入文档，Swagger 交互测试位于 /docs。"""
    return templates.TemplateResponse(request=request, name=API_DOC_TEMPLATE_PATH.name, context={
        "catalogs": {kind: catalog_for(kind) for kind in RULE_KINDS},
        "report_schema_version": AUDIT_REPORT_SCHEMA_VERSION,
        "seo_rules": RULES, "seo_names": DIMENSION_NAMES,
        "seo_weights": WEIGHT_PERCENT, "seo_advisories": ADVISORIES,
        "active_page": "docs",
    })


@router.get("/api/v1/demo/token-status", include_in_schema=False)
async def demo_token_status() -> dict:
    """返回 demo token 保护状态，不暴露真实 token。"""
    return success_response(
        {
            "token_required": is_demo_token_enabled(),
            "header_name": API_TOKEN_HEADER,
            "accepted_headers": [API_TOKEN_HEADER, DEMO_TOKEN_HEADER, "Authorization: Bearer"],
        }
    )


@router.post("/api/v1/demo/verify-token", include_in_schema=False)
async def verify_demo_token(request: Request) -> dict:
    """校验 demo token，用于页面显式解锁按钮。"""
    require_demo_token(request)
    return success_response(
        {
            "token_required": is_demo_token_enabled(),
            "verified": True,
        }
    )


@router.post("/api/v1/demo/tasks/audit", include_in_schema=False)
async def create_demo_audit_task(request: Request, payload: TaskAuditRequest) -> dict:
    """demo 页专用创建任务入口，要求携带 demo token。"""
    require_demo_token(request)
    task = await task_service.create_task(payload)
    return success_response(task.model_dump(mode="json"))


@router.get("/api/v1/demo/tasks/{task_id}", include_in_schema=False)
async def get_demo_audit_task(task_id: str, request: Request) -> dict:
    """demo 页专用任务查询入口，要求携带 demo token。"""
    require_demo_token(request)
    task = await task_service.get_task(task_id)
    if not task:
        raise AppError(404, "task not found")
    return success_response(task.model_dump(mode="json"))


@router.get("/api/v1/demo/tasks/{task_id}/knowledge-graph", include_in_schema=False)
async def get_demo_task_knowledge_graph(task_id: str, request: Request) -> dict:
    """兼容旧接口：demo 页返回结构图谱数据。"""
    require_demo_token(request)
    return await _load_demo_graph(task_id, graph_kind="structure")


@router.get("/api/v1/demo/tasks/{task_id}/pages", include_in_schema=False)
async def get_demo_task_pages(task_id: str, request: Request) -> dict:
    require_demo_token(request)
    task = await task_service.get_task(task_id)
    if not task:
        raise AppError(404, "task not found")
    pages = task_site_pages(task)
    return success_response({"pages": [{k: v for k, v in page.items() if k != "source_key"} for page in pages]})


@router.get("/api/v1/demo/tasks/{task_id}/pages/{page_id}/source", include_in_schema=False)
async def get_demo_page_source(task_id: str, page_id: str, request: Request) -> dict:
    require_demo_token(request)
    task = await task_service.get_task(task_id)
    if not task:
        raise AppError(404, "task not found")
    page = next((page for page in task_site_pages(task) if page["id"] == page_id), None)
    if page is None:
        raise AppError(404, "page not found in this task")
    html = await read_page_source(page["source_key"]) if page.get("source_key") else None
    return success_response({"html": html, "fetched_at": page.get("fetched_at"), "truncated": page.get("source_truncated", False)})


async def _load_demo_graph(task_id: str, *, graph_kind: str) -> dict:
    task = await task_service.get_task(task_id)
    graph_service = (
        task_service.site_entity_graph_service
        if graph_kind == "entity"
        else task_service.site_graph_service
    )
    graph_label = "Entity graph" if graph_kind == "entity" else "Structure graph"
    try:
        graph_payload = await graph_service.load_task_graph(task_id)
    except Exception:
        if task:
            return success_response(
                build_pending_graph_payload(
                    task,
                    f"{graph_label} is still being prepared for this task.",
                    graph_kind=graph_kind,
                )
            )
        raise
    if graph_payload is None:
        if task:
            return success_response(
                build_pending_graph_payload(
                    task,
                    f"{graph_label} has not been built for this task yet.",
                    graph_kind=graph_kind,
                )
            )
        raise AppError(404, f"task {graph_kind} graph not found")
    graph_payload["graph_kind"] = graph_kind
    return success_response(graph_payload)


@router.get("/api/v1/demo/tasks/{task_id}/structure-graph", include_in_schema=False)
async def get_demo_task_structure_graph(task_id: str, request: Request) -> dict:
    """demo 页专用结构图谱查询入口，要求携带 demo token。"""
    require_demo_token(request)
    return await _load_demo_graph(task_id, graph_kind="structure")


@router.get("/api/v1/demo/tasks/{task_id}/entity-graph", include_in_schema=False)
async def get_demo_task_entity_graph(task_id: str, request: Request) -> dict:
    """demo 页专用实体图谱查询入口，要求携带 demo token。"""
    require_demo_token(request)
    return await _load_demo_graph(task_id, graph_kind="entity")


@router.get("/api/v1/demo/tasks/{task_id}/report", response_class=PlainTextResponse, include_in_schema=False)
async def export_demo_task_report(task_id: str, request: Request) -> PlainTextResponse:
    """demo 页专用报告导出入口，要求携带 demo token。"""
    require_demo_token(request)
    return await build_task_report_response(task_id)


@router.get("/api/v1/demo/tasks/{task_id}/export.xlsx", include_in_schema=False)
async def export_demo_seo_excel(task_id: str, request: Request) -> Response:
    """导出 SEO 问题清单与站点链接清单。"""
    require_demo_token(request)
    task = await task_service.get_task(task_id)
    if not task:
        raise AppError(404, "task not found")
    content, filename = build_seo_excel_export(task)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
