from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from uuid import uuid4

from app.core.exceptions import AppError
from app.models.discovery import DiscoveryResult
from app.models.storage import SiteAssetSummary
from app.models.task import AuditTask, GraphJobStatus, TaskAuditRequest, TaskStep
from app.services.infra.cache import CacheService
from app.services.infra.task_reports import TaskReportStore
from app.services.infra.site_graph import SiteEntityGraphService, SiteKnowledgeGraphService
from app.services.audit.content import ContentService
from app.services.discovery.discovery import DiscoveryService
from app.services.reporting.observation import ObservationService
from app.services.audit.page_content import PageContentAuditService
from app.services.audit.single_page import SinglePageAuditService
from app.services.audit.page_diagnostics import PageDiagnosticsService
from app.services.audit.platform import PlatformService
from app.services.audit.schema import SchemaService
from app.services.audit.seo import SeoAuditService
from app.services.audit.seo_measurements import SharedAuditEvidence
from app.services.reporting.audit_report import build_report
from app.services.audit.geo import GeoAuditService
from app.services.audit.sgeo import SgeoAuditService
from app.services.infra.audit_evidence import collect_page_evidence
from app.services.audit.summarizer import SummarizerService
from app.services.audit.technical import TechnicalService
from app.services.audit.visibility import VisibilityService
from app.utils.localization import localize_payload

logger = logging.getLogger(__name__)
_DEFAULT_COLLECT_PAGE_EVIDENCE = collect_page_evidence


class TaskService:
    """异步审计任务管理服务

    职责：
    - 创建并追踪审计任务，持久保存已完成报告，支持重启后按链接恢复
    - 检查并返回缓存结果（支持 force_refresh 跳过）
    - 后台异步执行 7 步审计流程（discovery + 5模块 + summary）
    - 更新任务进度和步骤状态
    - 将完成的结果写入文件缓存
    """

    # 任务步骤的执行顺序
    SITE_GEO_STEP_ORDER = ["discovery", "sgeo", "observation", "summary"]
    SITE_GEO_ONLY_STEP_ORDER = ["discovery", "geo", "observation", "summary"]
    SITE_CONTENT_STEP_ORDER = ["discovery", "content", "summary"]
    SITE_SEO_STEP_ORDER = ["discovery", "seo", "summary"]

    def __init__(self, *, run_live_probes: bool | None = None) -> None:
        self.run_live_probes = run_live_probes
        self.cache_service = CacheService()
        self.report_store = TaskReportStore()
        self.discovery_service = DiscoveryService()
        self.asset_store = self.discovery_service.asset_store
        self.site_graph_service = SiteKnowledgeGraphService()
        self.site_entity_graph_service = SiteEntityGraphService()
        # 所有审计模块共享同一个 discovery_service 实例
        self.visibility_service = VisibilityService(self.discovery_service)
        self.technical_service = TechnicalService(self.discovery_service)
        self.content_service = ContentService(self.discovery_service)
        self.schema_service = SchemaService(self.discovery_service)
        self.platform_service = PlatformService(self.discovery_service)
        self.observation_service = ObservationService()
        self.page_content_audit_service = PageContentAuditService(self.discovery_service)
        self.seo_audit_service = SeoAuditService(self.discovery_service)
        self.geo_audit_service = GeoAuditService(self.discovery_service)
        self.sgeo_audit_service = SgeoAuditService(self.discovery_service)
        self.page_diagnostics_service = PageDiagnosticsService()
        self.summarizer_service = SummarizerService()
        self.tasks: dict[str, AuditTask] = {}  # 内存任务存储
        self._lock = asyncio.Lock()             # 保护 tasks dict 的并发访问

    def _live_probes_enabled(self) -> bool:
        if self.run_live_probes is not None:
            return self.run_live_probes
        # Injected evidence providers default to offline unless explicitly enabled.
        return collect_page_evidence is _DEFAULT_COLLECT_PAGE_EVIDENCE

    def _step_order_for(self, task_type: str) -> list[str]:
        if task_type == "site_geo_only_audit":
            return list(self.SITE_GEO_ONLY_STEP_ORDER)
        if task_type == "site_content_audit":
            return list(self.SITE_CONTENT_STEP_ORDER)
        if task_type == "site_seo_audit":
            return list(self.SITE_SEO_STEP_ORDER)
        return list(self.SITE_GEO_STEP_ORDER)

    def _new_steps(self, step_order: list[str]) -> dict[str, TaskStep]:
        """初始化所有步骤为 pending 状态"""
        return {name: TaskStep(name=name) for name in step_order}

    def _new_graph_jobs(self, build_enabled: bool) -> dict[str, GraphJobStatus]:
        if build_enabled:
            return {
                "structure": GraphJobStatus(kind="structure"),
                "entity": GraphJobStatus(kind="entity"),
            }
        return {
            "structure": GraphJobStatus(
                kind="structure",
                status="skipped",
                note="Structure graph build is disabled for this task.",
            ),
            "entity": GraphJobStatus(
                kind="entity",
                status="skipped",
                note="Entity graph build is disabled for this task.",
            ),
        }

    def _utcnow(self) -> datetime:
        """获取当前 UTC 时间（带时区信息）"""
        return datetime.now(timezone.utc)

    def _progress(self, task: AuditTask) -> int:
        """计算任务完成百分比（completed 步骤数 / 总步骤数 * 100）"""
        completed = sum(1 for step in task.steps.values() if step.status == "completed")
        return int((completed / len(task.steps)) * 100)

    def _detect_llm_model_used(self, payload: dict | None) -> bool:
        """根据模块结果判断是否真正使用并生效了 LLM 增强。"""
        if not payload:
            return False
        for step_payload in payload.values():
            if isinstance(step_payload, dict) and step_payload.get("llm_enhanced") is True:
                return True
        return False

    async def create_task(self, request: TaskAuditRequest) -> AuditTask:
        """创建审计任务并触发后台执行

        流程：
        1. 生成缓存键并查询缓存（force_refresh 时跳过）
        2. 缓存命中：立即将所有步骤标记为 completed 并返回
        3. 缓存未命中：创建任务，注册到内存，启动后台协程
        """
        try:
            cache_key, normalized_url, domain = self.cache_service.build_cache_key(
                request.url,
                request.mode,
                request.llm,
                request.full_audit,
                request.max_pages,
                request.feedback_lang,
                request.task_type,
                request.target_locale,
                audit_scope=request.audit_scope,
                country=request.country,
                target_keywords=request.target_keywords,
                include_all=request.include_all,
            )
        except ValueError as exc:
            raise AppError(400, "invalid URL", str(exc)) from exc

        # force_refresh=True 时跳过缓存查询
        cached_record = None if request.force_refresh or request.observation else self.cache_service.get(cache_key)
        task_id = uuid4().hex
        now = self._utcnow()
        step_order = ["page", "summary"] if request.audit_scope == "page" else self._step_order_for(request.task_type)
        if request.include_all:
            step_order.insert(2, "companions")
        task = AuditTask(
            task_id=task_id,
            url=request.url,
            normalized_url=normalized_url,
            domain=domain,
            cache_key=cache_key,
            target_keywords=request.target_keywords,
            audit_scope=request.audit_scope,
            country=request.country,
            task_type=request.task_type,
            include_all=request.include_all,
            mode=request.mode,
            llm=request.llm,
            target_locale=request.target_locale,
            feedback_lang=request.feedback_lang,
            observation=request.observation,
            full_audit=request.full_audit,
            max_pages=request.max_pages,
            build_knowledge_graph=request.build_knowledge_graph,
            cached=bool(cached_record),
            force_refresh=request.force_refresh,
            storage_backend="file" if request.audit_scope == "page" else self.asset_store.backend,
            created_at=now,
            updated_at=now,
            step_order=step_order,
            steps=self._new_steps(step_order),
            graph_jobs=self._new_graph_jobs(request.build_knowledge_graph),
        )

        # 缓存命中：直接从缓存构建已完成的任务
        if cached_record:
            for step_name in step_order:
                task.steps[step_name].status = "completed"
                task.steps[step_name].started_at = now
                task.steps[step_name].completed_at = now
                task.steps[step_name].data = cached_record.payload.get(step_name)
            task.status = "completed"
            task.current_step = "completed"
            task.progress_percent = 100
            task.completed_at = now
            task.result = cached_record.payload
            task.llm_model_used = self._detect_llm_model_used(cached_record.payload)
            discovery_payload = cached_record.payload.get("discovery") if isinstance(cached_record.payload, dict) else None
            if isinstance(discovery_payload, dict) and discovery_payload.get("asset_summary"):
                task.site_asset_summary = SiteAssetSummary.model_validate(discovery_payload["asset_summary"])
                task.storage_backend = task.site_asset_summary.backend
            self.tasks[task_id] = task
            await asyncio.to_thread(self.report_store.save, task)
            if self.asset_store.available and task.audit_scope != "page":
                try:
                    await self.asset_store.save_task(task)
                except Exception:
                    pass
            if request.build_knowledge_graph:
                await self._maybe_build_knowledge_graph_from_payload(task, cached_record.payload)
                await self._maybe_build_entity_graph_from_payload(task, cached_record.payload)
            return task

        # 新任务：注册后在后台启动审计协程
        async with self._lock:
            self.tasks[task_id] = task
        if self.asset_store.available and task.audit_scope != "page":
            try:
                await self.asset_store.save_task(task)
            except Exception:
                pass
        asyncio.create_task(self._run_task(task_id))
        return task

    async def get_task(self, task_id: str) -> AuditTask | None:
        """Read active tasks or restore a completed report after a restart."""
        async with self._lock:
            task = self.tasks.get(task_id)
        if task is None:
            task = await asyncio.to_thread(self.report_store.get, task_id)
            if task is None and self.asset_store.available:
                task = await self.asset_store.load_task(task_id)
                if task is not None:
                    order = ["page", "summary"] if task.audit_scope == "page" else self._step_order_for(task.task_type)
                    if task.result and task.result.get("companion_reports"):
                        task.include_all = True
                        order.insert(2, "companions")
                    task.step_order = order
                    task.steps = self._new_steps(order)
                    for name, step in task.steps.items():
                        step.status = "completed"
                        step.data = task.result.get(name)
                        step.completed_at = task.completed_at
                    await asyncio.to_thread(self.report_store.save, task)
            if task is not None:
                async with self._lock:
                    task = self.tasks.setdefault(task_id, task)
        if task and task.task_type == "site_geo_audit" and task.result and task.result.get("geo") and task.result.get("seo") and not task.result.get("sgeo"):
            payload = self.sgeo_audit_service.upgrade_legacy_payload(task.result, feedback_lang=task.feedback_lang)
            return task.model_copy(update={"result": payload})
        return task

    async def _update_step(
        self,
        task: AuditTask,
        step_name: str,
        status: str,
        data=None,
        error: str | None = None,
    ) -> None:
        """更新单个步骤的状态、时间戳和结果数据，并刷新任务进度"""
        step = task.steps[step_name]
        now = self._utcnow()
        if status == "running":
            step.started_at = step.started_at or now   # 只记录第一次开始时间
        if status in {"completed", "failed"}:
            step.completed_at = now
        step.status = status
        if data is not None:
            step.data = data
            if isinstance(data, dict) and data.get("llm_enhanced") is True:
                task.llm_model_used = True
        if error:
            step.error = error
        # 非 completed 状态时更新 current_step 指向当前步骤
        task.current_step = step_name if status != "completed" else task.current_step
        task.updated_at = now
        task.progress_percent = self._progress(task)

    async def _update_graph_job(
        self,
        task: AuditTask,
        graph_kind: str,
        status: str,
        *,
        note: str | None = None,
        error: str | None = None,
        built: bool | None = None,
        graph_version: str | None = None,
        persist: bool = False,
    ) -> None:
        job = task.graph_jobs.get(graph_kind)
        if job is None:
            job = GraphJobStatus(kind="entity" if graph_kind == "entity" else "structure")
            task.graph_jobs[graph_kind] = job
        now = self._utcnow()
        if status == "running":
            job.started_at = job.started_at or now
        if status in {"completed", "failed", "skipped"}:
            job.completed_at = now
        job.status = status
        if note is not None:
            job.note = note
        if error is not None:
            job.error = error
        if built is not None:
            job.built = built
        if graph_version is not None:
            job.graph_version = graph_version
        task.updated_at = now
        if persist and self.asset_store.available:
            try:
                await self.asset_store.save_task(task)
            except Exception:
                pass
        if persist and task.status == "completed":
            await asyncio.to_thread(self.report_store.save, task)

    async def _run_task(self, task_id: str) -> None:
        """后台任务执行协程：按任务类型执行不同的审计流程。"""
        task = self.tasks[task_id]
        task.status = "running"
        task.current_step = task.step_order[0] if task.step_order else "running"
        task.updated_at = self._utcnow()
        if self.asset_store.available and task.audit_scope != "page":
            try:
                await self.asset_store.save_task(task)
            except Exception:
                pass
        try:
            if task.audit_scope == "page":
                await self._update_step(task, "page", "running")
                task.result = await SinglePageAuditService().audit(
                    task.url, country=task.country, target_locale=task.target_locale,
                    feedback_lang=task.feedback_lang,
                )
                await self._update_step(task, "page", "completed", task.result["page"])
                await self._update_step(task, "summary", "completed", task.result["summary"])
            elif task.task_type == "site_content_audit":
                task.result = await self._run_site_content_task(task)
            elif task.task_type == "site_seo_audit":
                task.result = await self._run_site_seo_task(task)
            else:
                task.result = await self._run_site_geo_task(task)
            task.result = localize_payload(task.result, task.feedback_lang)
            for step_name in task.step_order:
                task.steps[step_name].data = task.result.get(step_name)
            task.llm_model_used = self._detect_llm_model_used(task.result)
            # 写入文件缓存，供后续相同请求直接命中
            if not getattr(task, "observation", None):
                self.cache_service.set(
                    task.cache_key,
                    url=task.url,
                    normalized_url=task.normalized_url,
                    domain=task.domain,
                    mode=task.mode,
                    feedback_lang=task.feedback_lang,
                    full_audit=task.full_audit,
                    max_pages=task.max_pages,
                    payload=task.result,
                    llm_config=task.llm,
                    task_type=task.task_type,
                    target_locale=task.target_locale,
                )
            completed_at = self._utcnow()
            completion = {"status": "completed", "current_step": "completed", "progress_percent": 100,
                          "completed_at": completed_at, "updated_at": completed_at}
            await asyncio.to_thread(self.report_store.save, task.model_copy(update=completion))
            for name, value in completion.items():
                setattr(task, name, value)
            if self.asset_store.available and task.audit_scope != "page":
                try:
                    await self.asset_store.save_task(task)
                except Exception:
                    pass
        except Exception as exc:
            # 任何步骤失败都标记整体任务失败
            task.status = "failed"
            task.error = str(exc)
            task.error_details = getattr(exc, "errors", None)
            task.current_step = "failed"
            task.updated_at = self._utcnow()
            if self.asset_store.available and task.audit_scope != "page":
                try:
                    await self.asset_store.save_task(task)
                except Exception:
                    pass

    async def _maybe_build_knowledge_graph(self, task: AuditTask, discovery: DiscoveryResult):
        if not task.build_knowledge_graph or not self.site_graph_service.enabled:
            logger.info(
                "Knowledge graph build skipped",
                extra={
                    "task_id": task.task_id,
                    "enabled": task.build_knowledge_graph,
                    "mysql_enabled": self.site_graph_service.enabled,
                    "reason": "disabled_by_request_or_mysql",
                },
            )
            return None
        site_id = discovery.asset_summary.site_id if discovery.asset_summary else None
        if site_id is None:
            logger.info(
                "Knowledge graph build skipped",
                extra={
                    "task_id": task.task_id,
                    "enabled": task.build_knowledge_graph,
                    "mysql_enabled": self.site_graph_service.enabled,
                    "reason": "missing_site_id",
                },
            )
            return None
        logger.info("Knowledge graph build started", extra={"task_id": task.task_id, "site_id": site_id})
        graph_summary = await self.site_graph_service.build(site_id=site_id, discovery=discovery, task_id=task.task_id)
        discovery.asset_summary.knowledge_graph = graph_summary
        task.site_asset_summary = discovery.asset_summary
        logger.info(
            "Knowledge graph build completed",
            extra={
                "task_id": task.task_id,
                "site_id": site_id,
                "built": graph_summary.built,
                "entity_count": graph_summary.entity_count,
                "edge_count": graph_summary.edge_count,
                "evidence_count": graph_summary.evidence_count,
                "note": graph_summary.note,
            },
        )
        return graph_summary

    async def _maybe_build_knowledge_graph_from_payload(self, task: AuditTask, payload: dict | None) -> None:
        if not task.build_knowledge_graph or not isinstance(payload, dict):
            await self._update_graph_job(
                task,
                "structure",
                "skipped",
                note="Structure graph build is disabled for this task.",
            )
            return
        discovery_payload = payload.get("discovery")
        if not isinstance(discovery_payload, dict):
            await self._update_graph_job(
                task,
                "structure",
                "failed",
                note="Structure graph could not start because discovery payload is missing.",
            )
            return
        try:
            discovery = DiscoveryResult.model_validate(discovery_payload)
        except Exception:
            await self._update_graph_job(
                task,
                "structure",
                "failed",
                note="Structure graph could not start because discovery payload is invalid.",
            )
            return
        await self._update_graph_job(task, "structure", "running", note="Structure graph is being prepared from cached discovery data.")
        site_id = discovery.asset_summary.site_id if discovery.asset_summary else None
        if site_id is not None and self.site_graph_service.enabled:
            graph_summary = await self.site_graph_service.ensure_task_snapshot(task_id=task.task_id, site_id=site_id)
            if graph_summary.built:
                discovery.asset_summary.knowledge_graph = graph_summary
                task.site_asset_summary = discovery.asset_summary
            else:
                graph_summary = await self._maybe_build_knowledge_graph(task, discovery)
        else:
            graph_summary = await self._maybe_build_knowledge_graph(task, discovery)
        if graph_summary and graph_summary.built:
            await self._update_graph_job(
                task,
                "structure",
                "completed",
                note=graph_summary.note,
                built=True,
                graph_version=self.site_graph_service.GRAPH_VERSION,
            )
        else:
            await self._update_graph_job(
                task,
                "structure",
                "failed",
                note=(graph_summary.note if graph_summary else "Structure graph build did not produce a snapshot."),
                built=False,
                graph_version=self.site_graph_service.GRAPH_VERSION,
            )
        if isinstance(task.result, dict):
            task.result["discovery"] = discovery.model_dump(mode="json")
        if self.asset_store.available and task.audit_scope != "page":
            try:
                await self.asset_store.save_task(task)
            except Exception:
                pass

    async def _maybe_build_entity_graph(self, task: AuditTask, discovery: DiscoveryResult):
        if not task.build_knowledge_graph or not self.site_entity_graph_service.enabled:
            logger.info(
                "Entity graph build skipped",
                extra={
                    "task_id": task.task_id,
                    "enabled": task.build_knowledge_graph,
                    "mysql_enabled": self.site_entity_graph_service.enabled,
                    "reason": "disabled_by_request_or_mysql",
                },
            )
            return None
        site_id = discovery.asset_summary.site_id if discovery.asset_summary else None
        if site_id is None:
            logger.info(
                "Entity graph build skipped",
                extra={
                    "task_id": task.task_id,
                    "enabled": task.build_knowledge_graph,
                    "mysql_enabled": self.site_entity_graph_service.enabled,
                    "reason": "missing_site_id",
                },
            )
            return None
        logger.info("Entity graph build started", extra={"task_id": task.task_id, "site_id": site_id})
        graph_summary = await self.site_entity_graph_service.build(site_id=site_id, discovery=discovery, task_id=task.task_id)
        logger.info(
            "Entity graph build completed",
            extra={
                "task_id": task.task_id,
                "site_id": site_id,
                "built": graph_summary.built,
                "entity_count": graph_summary.entity_count,
                "edge_count": graph_summary.edge_count,
                "evidence_count": graph_summary.evidence_count,
                "note": graph_summary.note,
            },
        )
        return graph_summary

    async def _maybe_build_entity_graph_from_payload(self, task: AuditTask, payload: dict | None) -> None:
        if not task.build_knowledge_graph or not isinstance(payload, dict):
            await self._update_graph_job(
                task,
                "entity",
                "skipped",
                note="Entity graph build is disabled for this task.",
            )
            return
        discovery_payload = payload.get("discovery")
        if not isinstance(discovery_payload, dict):
            await self._update_graph_job(
                task,
                "entity",
                "failed",
                note="Entity graph could not start because discovery payload is missing.",
            )
            return
        try:
            discovery = DiscoveryResult.model_validate(discovery_payload)
        except Exception:
            await self._update_graph_job(
                task,
                "entity",
                "failed",
                note="Entity graph could not start because discovery payload is invalid.",
            )
            return
        await self._update_graph_job(task, "entity", "running", note="Entity graph is being prepared from cached discovery data.")
        site_id = discovery.asset_summary.site_id if discovery.asset_summary else None
        if site_id is not None and self.site_entity_graph_service.enabled:
            graph_summary = await self.site_entity_graph_service.ensure_task_snapshot(task_id=task.task_id, site_id=site_id)
            if not graph_summary.built:
                graph_summary = await self._maybe_build_entity_graph(task, discovery)
        else:
            graph_summary = await self._maybe_build_entity_graph(task, discovery)
        if graph_summary and graph_summary.built:
            await self._update_graph_job(
                task,
                "entity",
                "completed",
                note=graph_summary.note,
                built=True,
                graph_version=self.site_entity_graph_service.GRAPH_VERSION,
            )
        else:
            await self._update_graph_job(
                task,
                "entity",
                "failed",
                note=(graph_summary.note if graph_summary else "Entity graph build did not produce a snapshot."),
                built=False,
                graph_version=self.site_entity_graph_service.GRAPH_VERSION,
            )

    async def _run_structure_graph_job(self, task: AuditTask, discovery: DiscoveryResult) -> None:
        try:
            if not task.build_knowledge_graph:
                await self._update_graph_job(task, "structure", "skipped", note="Structure graph build is disabled for this task.", persist=True)
                return
            await self._update_graph_job(task, "structure", "running", note="Structure graph is being generated from page snapshots.", persist=True)
            graph_summary = await self._maybe_build_knowledge_graph(task, discovery)
            if graph_summary and graph_summary.built:
                await self._update_graph_job(
                    task,
                    "structure",
                    "completed",
                    note=graph_summary.note,
                    built=True,
                    graph_version=self.site_graph_service.GRAPH_VERSION,
                    persist=True,
                )
            else:
                await self._update_graph_job(
                    task,
                    "structure",
                    "failed",
                    note=(graph_summary.note if graph_summary else "Structure graph build did not produce a snapshot."),
                    built=False,
                    graph_version=self.site_graph_service.GRAPH_VERSION,
                    persist=True,
                )
            if self.asset_store.available and task.audit_scope != "page":
                await self.asset_store.save_task(task)
        except Exception as exc:
            await self._update_graph_job(
                task,
                "structure",
                "failed",
                note="Structure graph background job failed.",
                error=str(exc),
                built=False,
                graph_version=self.site_graph_service.GRAPH_VERSION,
                persist=True,
            )
            logger.warning("Structure graph background job failed", extra={"task_id": task.task_id, "error": str(exc)})

    async def _run_entity_graph_job(self, task: AuditTask, discovery: DiscoveryResult) -> None:
        try:
            if not task.build_knowledge_graph:
                await self._update_graph_job(task, "entity", "skipped", note="Entity graph build is disabled for this task.", persist=True)
                return
            await self._update_graph_job(task, "entity", "running", note="Entity graph is being generated from page text.", persist=True)
            graph_summary = await self._maybe_build_entity_graph(task, discovery)
            if graph_summary and graph_summary.built:
                await self._update_graph_job(
                    task,
                    "entity",
                    "completed",
                    note=graph_summary.note,
                    built=True,
                    graph_version=self.site_entity_graph_service.GRAPH_VERSION,
                    persist=True,
                )
            else:
                await self._update_graph_job(
                    task,
                    "entity",
                    "failed",
                    note=(graph_summary.note if graph_summary else "Entity graph build did not produce a snapshot."),
                    built=False,
                    graph_version=self.site_entity_graph_service.GRAPH_VERSION,
                    persist=True,
                )
        except Exception as exc:
            await self._update_graph_job(
                task,
                "entity",
                "failed",
                note="Entity graph background job failed.",
                error=str(exc),
                built=False,
                graph_version=self.site_entity_graph_service.GRAPH_VERSION,
                persist=True,
            )
            logger.warning("Entity graph background job failed", extra={"task_id": task.task_id, "error": str(exc)})

    def _schedule_graph_jobs(self, task: AuditTask, discovery: DiscoveryResult) -> None:
        if not task.build_knowledge_graph:
            return
        asyncio.create_task(self._run_structure_graph_job(task, discovery))
        asyncio.create_task(self._run_entity_graph_job(task, discovery))

    async def _run_site_geo_task(self, task: AuditTask) -> dict:
        """Run one readiness engine for GEO or unified SGEO over shared evidence."""
        combined = task.task_type == "site_geo_audit"
        limit = task.max_pages if task.full_audit else min(task.max_pages, 8)
        await self._update_step(task, "discovery", "running")
        discovery = await self.discovery_service.discover(
            task.url, full_audit=task.full_audit, max_pages=task.max_pages,
            force_refresh=task.force_refresh, target_locale=task.target_locale,
            include_backlinks=False,
        )
        task.site_asset_summary = discovery.asset_summary
        task.storage_backend = discovery.asset_summary.backend
        discovery_payload = discovery.model_dump(mode="json")
        await self._update_step(task, "discovery", "completed", discovery_payload)
        self._schedule_graph_jobs(task, discovery)
        evidence = await collect_page_evidence(discovery, limit)
        live_probes = self._live_probes_enabled()
        engine = "sgeo" if combined else "geo"
        service = self.sgeo_audit_service if combined else self.geo_audit_service
        await self._update_step(task, engine, "running")
        audit_kwargs = {
            "max_pages": limit,
            "feedback_lang": task.feedback_lang,
            "mode": task.mode,
            "page_evidence": evidence,
            "run_live_probes": live_probes,
        }
        if combined:
            audit_kwargs["target_keywords"] = task.target_keywords
        if task.include_all:
            shared = SharedAuditEvidence(live=live_probes)
            audit_kwargs["shared"] = shared
        readiness = await service.audit(task.url, discovery, **audit_kwargs)
        native = readiness.model_dump(mode="json")
        await self._update_step(task, engine, "completed", native)
        snapshot_id = uuid4().hex
        companions = {}
        if task.include_all:
            await self._update_step(task, "companions", "running")
            # The SGEO pass already evaluated the GEO primitives. Only the
            # SEO-specific checks need an additional pass over this sample.
            seo = await self.seo_audit_service.audit(
                task.url, discovery, mode="standard", page_evidence=evidence, shared=shared,
                target_keywords=task.target_keywords, feedback_lang=task.feedback_lang,
                target_locale=task.target_locale, max_pages=limit,
            )
            companions = {
                "seo": build_report("seo", seo.model_dump(mode="json"), snapshot_id),
                "geo": build_report("geo", shared.geo.model_dump(mode="json"), snapshot_id),
            }
            await self._update_step(task, "companions", "completed")
        await self._update_step(task, "observation", "running")
        observation = self.observation_service.build(task.observation).model_dump(mode="json")
        await self._update_step(task, "observation", "completed", observation)
        await self._update_step(task, "summary", "running")
        summary = service.summarize(readiness, feedback_lang=task.feedback_lang)
        await self._update_step(task, "summary", "completed", summary)
        payload = {
            "url": task.url, "discovery": discovery_payload,
            engine: native, "summary": summary,
            "audit_report": build_report(engine, native, snapshot_id),
            "page_diagnostics": native["pages"],
            "observation": observation,
        }
        if companions:
            payload["companion_reports"] = companions
        return payload

    async def _run_site_content_task(self, task: AuditTask) -> dict:
        await self._update_step(task, "discovery", "running")
        discovery = await self.discovery_service.discover(
            task.url,
            full_audit=False,
            max_pages=5,
            force_refresh=task.force_refresh,
            target_locale=task.target_locale,
        )
        discovery_payload = discovery.model_dump()
        task.site_asset_summary = discovery.asset_summary
        task.storage_backend = discovery.asset_summary.backend
        await self._update_step(task, "discovery", "completed", discovery_payload)
        if self.asset_store.available and task.audit_scope != "page":
            try:
                await self.asset_store.save_task(task)
            except Exception:
                pass
        self._schedule_graph_jobs(task, discovery)

        await self._update_step(task, "content", "running")
        content = await self.page_content_audit_service.audit(
            task.url,
            discovery,
            mode=task.mode,
            llm_config=task.llm,
            feedback_lang=task.feedback_lang,
        )
        content_payload = content.model_dump()
        await self._update_step(task, "content", "completed", content_payload)

        await self._update_step(task, "summary", "running")
        summary = self.page_content_audit_service.summarize(
            discovery,
            content,
            feedback_lang=task.feedback_lang,
        )
        summary_payload = summary.model_dump()
        await self._update_step(task, "summary", "completed", summary_payload)

        return {
            "url": task.url,
            "discovery": discovery_payload,
            "content": content_payload,
            "summary": summary_payload,
        }

    async def _run_site_seo_task(self, task: AuditTask) -> dict:
        await self._update_step(task, "discovery", "running")
        discovery = await self.discovery_service.discover(
            task.url,
            full_audit=task.full_audit,
            max_pages=task.max_pages,
            force_refresh=task.force_refresh,
            target_locale=task.target_locale,
        )
        discovery_payload = discovery.model_dump()
        task.site_asset_summary = discovery.asset_summary
        task.storage_backend = discovery.asset_summary.backend
        await self._update_step(task, "discovery", "completed", discovery_payload)
        if self.asset_store.available and task.audit_scope != "page":
            try:
                await self.asset_store.save_task(task)
            except Exception:
                pass
        self._schedule_graph_jobs(task, discovery)

        await self._update_step(task, "seo", "running")
        limit = task.max_pages if task.full_audit else min(task.max_pages, 8)
        evidence = await collect_page_evidence(discovery, limit)
        seo = await self.seo_audit_service.audit(
            task.url,
            discovery,
            page_evidence=evidence,
            run_live_probes=self._live_probes_enabled(),
            target_keywords=task.target_keywords,
            mode=task.mode,
            llm_config=task.llm,
            feedback_lang=task.feedback_lang,
            target_locale=task.target_locale,
            max_pages=limit,
        )
        seo_payload = seo.model_dump()
        await self._update_step(task, "seo", "completed", seo_payload)

        await self._update_step(task, "summary", "running")
        summary = self.seo_audit_service.summarize(
            seo,
            feedback_lang=task.feedback_lang,
        )
        summary_payload = summary.model_dump()
        await self._update_step(task, "summary", "completed", summary_payload)

        return {
            "url": task.url,
            "discovery": discovery_payload,
            "seo": seo_payload,
            "audit_report": build_report("seo", seo_payload, uuid4().hex),
            "summary": summary_payload,
        }
