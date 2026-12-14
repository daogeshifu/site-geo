from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.core.config import settings
from app.models.audit import SEO_SCORING_VERSION
from app.models.requests import LLMConfig
from app.models.geo import GEO_SCORING_VERSION
from app.models.sgeo import SGEO_SCORING_VERSION
from app.models.task import CachedAuditRecord
from app.utils.url_utils import normalize_url, scope_identifier


class CacheService:
    """基于文件系统的审计结果缓存服务

    缓存键（SHA256）格式：domain|mode|provider|model
    缓存文件：{cache_dir}/{sha256_key}.json
    TTL：默认 7 天（可通过 CACHE_TTL_DAYS 配置）

    设计决策：
    - 使用 SHA256 哈希键避免文件名包含特殊字符
    - standard 模式的缓存键中 provider/model 为 "none"，与 premium 模式隔离
    """

    def __init__(self, cache_dir: str | None = None, ttl_days: int | None = None) -> None:
        self.cache_dir = Path(cache_dir or settings.cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)   # 自动创建缓存目录
        self.ttl_days = ttl_days or settings.cache_ttl_days

    def build_cache_key(
        self,
        url: str,
        mode: str,
        llm_config: LLMConfig | None = None,
        full_audit: bool = False,
        max_pages: int = 12,
        feedback_lang: str = "en",
        task_type: str = "site_geo_audit",
        target_locale: str | None = None,
        audit_scope: str = "site",
        country: str | None = None,
        target_keywords: dict[str, list[str]] | None = None,
        include_all: bool = False,
    ) -> tuple[str, str, str]:
        """生成缓存键，返回 (sha256_digest, normalized_url, domain)

        - standard 模式：provider=none, model=none（不区分 LLM 配置）
        - premium 模式：包含 provider 和 model（不同模型结果不共享缓存）
        """
        normalized_url = normalize_url(url)
        parsed = urlparse(normalized_url)
        domain = parsed.netloc.lower()
        scope_key = scope_identifier(normalized_url)
        provider = llm_config.provider if llm_config and mode == "premium" else "none"
        model = (
            (llm_config.model if llm_config and llm_config.model else settings.default_openrouter_model)
            if mode == "premium"
            else "none"
        )
        normalized_pages = max_pages if full_audit else min(max_pages, 8) if task_type != "site_content_audit" else 5
        # Also invalidate reports whose navigation cleanup deleted core content.
        task_schema_version = "v1"
        if task_type == "site_seo_audit":
            keywords = json.dumps(target_keywords or {}, sort_keys=True, ensure_ascii=False)
            task_schema_version = (f"{SEO_SCORING_VERSION}|render={int(settings.allow_playwright)}"
                                   f"|psi={int(bool(settings.seo_psi_enabled or settings.pagespeed_api_key))}|keywords={keywords}")
        elif task_type in {"site_geo_only_audit", "site_geo_audit"}:
            kw_suffix = (
                f"|keywords={json.dumps(target_keywords, sort_keys=True, ensure_ascii=False)}"
                if task_type == "site_geo_audit" and target_keywords
                else ""
            )
            task_schema_version = f"{SGEO_SCORING_VERSION + '-source-' if task_type == 'site_geo_audit' else ''}{GEO_SCORING_VERSION}-extraction-v2-render-{int(settings.allow_playwright)}{kw_suffix}"
        if task_type in {"site_seo_audit", "site_geo_only_audit", "site_geo_audit"} and audit_scope == "site":
            # Include the rendered contract and each dependent engine's catalog.
            from app.services.audit.catalog import catalog_for
            from app.services.reporting.audit_report import SCHEMA_VERSION

            kinds = {"site_seo_audit": ("seo",), "site_geo_only_audit": ("geo",),
                     "site_geo_audit": ("sgeo", "geo")}[task_type]
            if include_all:
                kinds += ("seo",)
            hashes = ",".join(catalog_for(k)["rules_hash"] for k in kinds)
            task_schema_version += f"|report={SCHEMA_VERSION}|rules={hashes}|entry={normalized_url}"
            if task_type == "site_geo_audit":
                task_schema_version += f"|psi={int(bool(settings.seo_psi_enabled or settings.pagespeed_api_key))}"
        raw_key = (
            f"{task_type}|schema={task_schema_version}|{scope_key}|{mode}|{provider}|{model}"
            f"|full={int(full_audit)}|pages={normalized_pages}|lang={feedback_lang}|target_locale={target_locale or 'auto'}"
        )
        if audit_scope == "page":
            # Never reuse the site/directory namespace for an individual URL.
            raw_key = f"page-v2|{normalized_url}|{mode}|{feedback_lang}|{target_locale or 'auto'}|{country or ''}|{task_type}"
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        return digest, normalized_url, domain

    def _cache_path(self, cache_key: str) -> Path:
        """返回缓存文件的完整路径"""
        return self.cache_dir / f"{cache_key}.json"

    def get(self, cache_key: str) -> CachedAuditRecord | None:
        """读取缓存记录，过期或解析失败时返回 None"""
        path = self._cache_path(cache_key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            record = CachedAuditRecord.model_validate(payload)
        except Exception:
            return None
        # TTL 过期检查
        if record.expires_at <= datetime.now(timezone.utc):
            return None
        return record

    def set(
        self,
        cache_key: str,
        url: str,
        normalized_url: str,
        domain: str,
        mode: str,
        feedback_lang: str,
        full_audit: bool,
        max_pages: int,
        payload: dict[str, Any],
        llm_config: LLMConfig | None = None,
        task_type: str = "site_geo_audit",
        target_locale: str | None = None,
    ) -> CachedAuditRecord:
        """将审计结果写入缓存文件（JSON 格式，缩进 2 格）"""
        now = datetime.now(timezone.utc)
        record = CachedAuditRecord(
            cache_key=cache_key,
            url=url,
            normalized_url=normalized_url,
            domain=domain,
            task_type=task_type,
            mode=mode,
            feedback_lang=feedback_lang,
            full_audit=full_audit,
            max_pages=max_pages,
            # premium 模式记录 LLM 提供商和模型，便于缓存管理和调试
            llm_provider=llm_config.provider if llm_config and mode == "premium" else None,
            llm_model=llm_config.model if llm_config and mode == "premium" else None,
            target_locale=target_locale,
            created_at=now,
            expires_at=now + timedelta(days=self.ttl_days),
            payload=payload,
        )
        self._cache_path(cache_key).write_text(
            record.model_dump_json(indent=2),
            encoding="utf-8",
        )
        return record
