from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from app.models.audit import (
    ContentAuditResult,
    ObservationInput,
    ObservationResult,
    PlatformAuditResult,
    SeoAuditResult,
    SeoSummaryResult,
    SchemaAuditResult,
    TechnicalAuditResult,
    VisibilityAuditResult,
)
from app.models.discovery import DiscoveryResult
from app.services.crawlers.catalog import PLATFORMS

_CRAWLER_PLATFORM_IDS = "、".join(platform.id for platform in PLATFORMS)

# 审计模式：standard（规则驱动）或 premium（LLM 增强）
AuditMode = Literal["standard", "premium"]
FeedbackLang = Literal["en", "zh"]
TargetLocale = Literal["en", "de", "nl", "fr", "zh", "es", "ar", "tr"]
TaskType = Literal["site_geo_only_audit", "site_geo_audit", "site_content_audit", "site_seo_audit"]
# 目前仅支持 OpenRouter 作为 LLM 提供商
LLMProvider = Literal["openrouter"]


KeywordMap = Annotated[dict[Annotated[str, Field(min_length=1, max_length=2048)],
                            Annotated[list[Annotated[str, Field(min_length=1, max_length=120)]], Field(max_length=30)]],
                       Field(max_length=500)]


class LLMConfig(BaseModel):
    """LLM 调用配置，premium 模式下用于指定模型和调用参数"""

    provider: LLMProvider = "openrouter"
    model: str | None = None           # 指定模型，留空则使用全局默认模型
    api_key: str | None = None         # 覆盖全局 API key
    base_url: str | None = None        # 覆盖全局 base URL
    temperature: float = Field(default=0.2, ge=0.0, le=1.0)   # 生成温度，越低越确定
    max_tokens: int = Field(default=1200, ge=200, le=4000)     # 最大输出 token 数


class UrlRequest(BaseModel):
    """最基础的请求模型，包含 URL 和审计模式"""

    url: str = Field(..., min_length=3)   # 待审计的网站 URL
    mode: AuditMode = "standard"          # 审计模式
    llm: LLMConfig | None = None          # 可选 LLM 配置（premium 模式专用）
    observation: ObservationInput | None = None  # 可选观测层输入，不参与评分
    full_audit: bool = False
    max_pages: int = Field(default=12, ge=1, le=10000)
    audit_scope: Literal["site", "page"] = "site"
    country: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")

    @model_validator(mode="after")
    def validate_audit_scope(self):
        if self.audit_scope == "page":
            if self.mode != "standard":
                raise ValueError("Page scope currently supports standard rule-based diagnosis only")
            self.full_audit = False
            self.max_pages = 1
            self.build_knowledge_graph = False
        elif self.max_pages < 5:
            raise ValueError("Site scope requires max_pages >= 5")
        if self.country:
            self.country = self.country.upper()
        return self
    target_locale: TargetLocale | None = None   # 目标站点语言版本（与反馈语言分离）
    feedback_lang: FeedbackLang = "en"
    build_knowledge_graph: bool = False


class GoogleCrawlerTestRequest(BaseModel):
    """Googlebot / Google Render 同步检测请求。"""

    url: str = Field(
        ...,
        min_length=3,
        max_length=2048,
        description="待检测的公开 HTTP/HTTPS 网页地址（自动规范化并拦截本地及内网地址）",
        examples=["https://example.com/"],
    )


class CrawlerTestRequest(GoogleCrawlerTestRequest):
    """多平台爬虫模拟检测请求，选择目录中的平台及其抓取标识。"""

    platform: str = Field(
        ...,
        min_length=1,
        max_length=40,
        description=f"平台 ID，来自 GET /api/v1/crawler/platforms，当前支持：{_CRAWLER_PLATFORM_IDS}",
        examples=["openai"],
    )
    agent: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        description="可选，该平台支持的爬虫标识 token；省略时默认使用该平台 agents 列表第一项",
        examples=["OAI-SearchBot"],
    )


class AuditModuleRequest(UrlRequest):
    """单模块审计请求，可携带预先完成的 discovery 结果以复用"""

    discovery: DiscoveryResult | None = None  # 已有的站点快照，避免重复抓取


class FullAuditRequest(UrlRequest):
    """全量审计请求（5 个模块并行），可携带预先完成的 discovery 结果"""

    discovery: DiscoveryResult | None = None


class SeoAuditRequest(FullAuditRequest):
    target_keywords: KeywordMap = Field(default_factory=dict)


class SummarizeRequest(UrlRequest):
    """汇总计算请求：接收 5 个模块结果，计算复合 GEO 分数"""

    discovery: DiscoveryResult
    visibility: VisibilityAuditResult
    technical: TechnicalAuditResult
    content: ContentAuditResult
    schema_result: SchemaAuditResult = Field(alias="schema")  # 字段别名适配 JSON 中的 "schema" 键
    platform: PlatformAuditResult
    observation_result: ObservationResult | None = Field(default=None, alias="observationResult")


class SeoSummarizeRequest(UrlRequest):
    """SEO audit summary request."""

    discovery: DiscoveryResult
    seo: SeoAuditResult
    summary: SeoSummaryResult | None = None
