"""Unified SGEO rubric (onsite-sgeo-v3): 4 stages x 6 dimensions, 31 uniquely owned checks + 6 advisories."""
from __future__ import annotations

import asyncio
import re
from collections import Counter, defaultdict
from time import perf_counter
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from app.core.config import settings
from app.models.discovery import DiscoveryResult
from app.models.geo import GeoAuditResult, GeoCheckResult, GeoDimensionResult
from app.models.sgeo import SGEO_SCORING_VERSION, SgeoAuditResult, SgeoPageResult
from app.services.audit.geo import (
    GeoAuditService,
    _canonical,
    _parse_http_link_header,
    main_document,
)
from app.services.audit.scoring import ScoringService
from app.services.audit.seo_evaluation import (
    BCP47_RE,
    PROFILE_HOSTS,
    REPETITION,
    UTILITY_PATH,
    VIEWPORT_LOCK_RE,
    WORDS,
    Page,
    _profile,
    _render_agreement,
    absolute,
    index_directives,
)
from app.services.audit.seo_measurements import SharedAuditEvidence, linked_targets, measure_pages, representative_pages
from app.services.infra.audit_evidence import collect_page_evidence
from app.utils.heuristics import assess_render_blocking
from app.utils.html_parser import parse_html
from app.utils.robots_parser import inspect_robot_path
from app.utils.schema_extractor import (
    ARTICLE_LIKE_TYPES,
    ORGANIZATION_LIKE_TYPES,
    PRODUCT_LIKE_TYPES,
    _normalize_type_name,
)
from app.utils.security_headers import evaluate_security_headers
from app.utils.url_utils import detect_explicit_locale, normalize_url


DIMENSIONS = {
    "access": (20, "可获取：技术SEO", "Retrievable: Technical SEO"),
    "discovery": (15, "可获取：索引与站内架构", "Retrievable: Indexing and site architecture"),
    "extraction": (18, "可理解：渲染与内容提取", "Understandable: Rendering and content extraction"),
    "semantics": (12, "可理解：结构化数据与TDK", "Understandable: Structured data and TDK"),
    "answers": (20, "可引用：内容SEO与答案适配", "Citable: Content SEO and answer readiness"),
    "trust": (15, "可推荐：E-E-A-T与时效", "Recommendable: E-E-A-T and freshness"),
}

# id, dimension, max_points, zh_label, en_label (31 checks totaling 100 points)
RULES = [
    ("SGEO-001", "access", 4, "HTTP状态、HTTPS、主域、重定向与混合内容", "HTTP status, HTTPS, canonical host, redirects and mixed content"),
    ("SGEO-002", "access", 4, "Robots.txt、AI检索爬虫与渲染资源放行", "Robots.txt, AI retrieval crawlers and render-asset access"),
    ("SGEO-003", "access", 4, "CDN/WAF放行与AI爬虫访问挑战", "CDN/WAF allowlisting and AI crawler access challenges"),
    ("SGEO-025", "access", 3, "服务器响应耗时（TTFB与HTML获取）", "Server response time (TTFB and HTML fetch)"),
    ("SGEO-027", "access", 2, "移动端适配（视口声明与可选布局实测）", "Mobile readiness (viewport declaration and optional layout check)"),
    ("SGEO-028", "access", 2, "HTML体量、正文信噪比与渲染阻塞资源", "HTML payload, content-to-noise ratio and render-blocking resources"),
    ("SGEO-029", "access", 1, "图片加载策略与尺寸防抖（CLS）", "Image loading policy, dimensions (CLS) and filename hygiene"),
    ("SGEO-005", "discovery", 3, "可抓取导航、语义内链与站内坏链/Nofollow", "Crawlable navigation, semantic links, broken links and internal nofollow"),
    ("SGEO-006", "discovery", 3, "XML Sitemap质量与目标页可用性", "XML Sitemap quality and target page eligibility"),
    ("SGEO-007", "discovery", 3, "Canonical规范链接、目标可达与正文等价", "Canonical tags, target reachability and content equivalence"),
    ("SGEO-008", "discovery", 3, "索引与摘要指令（Noindex/Nosnippet）", "Indexing and snippet directives (Noindex/Nosnippet)"),
    ("SGEO-024", "discovery", 2, "llms.txt与Markdown纯文本直出", "llms.txt and Markdown plain-text delivery"),
    ("SGEO-026", "discovery", 1, "URL静态化与语义规范", "Static-style URLs and semantic hygiene"),
    ("SGEO-009", "extraction", 7, "初始HTML核心正文直出与反CSR空壳", "Initial HTML main content and anti-CSR shell"),
    ("SGEO-010", "extraction", 4, "语义表格与关键信息载体（Table/List/Code）", "Semantic HTML tables and key information containers"),
    ("SGEO-031", "extraction", 3, "内容图片与链接图片Alt文本", "Content image and linked-image alt text"),
    ("SGEO-011", "extraction", 4, "原始HTML与渲染后DOM一致性", "Raw HTML and rendered DOM consistency"),
    ("SGEO-021", "semantics", 4, "页面TDK与HTML lang元数据", "Page TDK and HTML lang metadata"),
    ("SGEO-022", "semantics", 2, "实体命名、@id与权威关联（sameAs等）", "Entity naming, @id, sameAs and BreadcrumbList links"),
    ("SGEO-023", "semantics", 4, "适用Schema.org与正文一致性", "Relevant Schema.org markup and visible alignment"),
    ("SGEO-030", "semantics", 2, "多语言与区域标记（Hreflang与互返校验）", "Multilingual hreflang annotations and reciprocity"),
    ("SGEO-012", "answers", 3, "单H1规范与Title/H1主题聚焦", "Single H1 hygiene and Title/H1 topic alignment"),
    ("SGEO-013", "answers", 4, "首段结论前置与问答/TL;DR摘要结构", "Prominent opening answer, definition blocks and Q&A summary"),
    ("SGEO-014", "answers", 4, "标题层级规范（H1–H6）与段落自包含性", "Heading hierarchy (H1-H6), self-contained passages and TOC"),
    ("SGEO-015", "answers", 4, "模板内容充实度与页面任务核心信息", "Template content depth and core task information"),
    ("SGEO-032", "answers", 3, "跨页重复正文去重", "Cross-page duplicate body copy"),
    ("SGEO-016", "answers", 2, "具象量化表达与单页低冗余", "Specific quantified expression and low intra-page redundancy"),
    ("SGEO-017", "trust", 4, "官方发布主体、作者、责任团队与合规信任页", "Official publisher, author profile, responsible team and trust policies"),
    ("SGEO-018", "trust", 5, "关键主张与数据出处可追溯", "Traceable sources for key claims, data and methodology"),
    ("SGEO-019", "trust", 4, "机器可读时效性与版本/报价明确度", "Machine-readable freshness, version and pricing clarity"),
    ("SGEO-020", "trust", 2, "跨页面关键实体与事实一致性", "Cross-page entity and fact consistency"),
]
RULE_MAP = {row[0]: row for row in RULES}

CORE_SECURITY_HEADERS = (
    "strict-transport-security",
    "x-content-type-options",
    "referrer-policy",
)
NON_SEMANTIC_IMG_RE = re.compile(
    r"^(?:img[_-]?\d+|dsc[_-]?\d+|image[_-]?\d+|photo[_-]?\d+|pic[_-]?\d+|"
    r"screenshot.*|screen[-_ ]shot.*|untitled.*|default|file[_-]?\d+|"
    r"[0-9a-f]{16,}|[0-9]{6,})$",
    re.I,
)
POLICY_LINK_RE = re.compile(
    r"/(?:privacy|privacy-policy|terms|terms-of-service|tos|refund|returns?|legal|cookies?|disclaimer)(?:/|$|\.)|"
    r"隐私|服务条款|使用条款|退款|退换|法律声明|免责声明",
    re.I,
)
AUTHOR_LINK_RE = re.compile(r"/(?:author|authors|writers?|contributors?|team|editors?|bio)(?:/|$)|作者简介|关于作者", re.I)
DEFINITION_BLOCK_RE = re.compile(
    r"(?:^|[。\n])[^。\n]{2,24}(?:是指|指的是|是一种|是一套|是一个|是用于)|"
    r"\b[A-Z][A-Za-z0-9\s/-]{1,36}\s+(?:is|are)\s+(?:a|an|the)\s+[a-z]{3,}",
    re.M,
)
EXPERT_METHOD_RE = re.compile(
    r"样本量|研究方法|测试方法|实验方法|方法论|局限性|限制条件|调研样本|"
    r"\bsample size\b|\bmethodology\b|\bn\s*=\s*\d+|\blimitations?\b|\breviewed by\b|\bdr\.?\s+[a-z]+|\bphd\b",
    re.I,
)
EXTENDED_PROFILE_HOSTS = PROFILE_HOSTS | {"wikipedia.org", "g2.com", "capterra.com", "trustpilot.com"}
WIKI_HOSTS = {"wikipedia.org", "wikidata.org"}
RECOVERED_SIGNAL_CHECKS = {"SGEO-021", "SGEO-027", "SGEO-028", "SGEO-029", "SGEO-030", "SGEO-031", "SGEO-032"}

# A shared check owns one remedy, regardless of which search surface it helps.
REMEDIES = {
    "SGEO-001": ("确保核心页面稳定返回 200 OK 且无软 404，将 HTTP 与 www/非www 统一 301 至首选 HTTPS 主域、重定向 ≤1 跳，清除 HTTPS 混合内容并配置基础安全响应头。", "Serve core pages with 200 OK (no soft 404), 301-unify HTTP and www/apex variants to the preferred HTTPS host in <=1 hop, remove mixed content, and configure core security headers."),
    "SGEO-002": ("按目标路径放行主流搜索与 AI 检索爬虫（中文站同步覆盖国内引擎），避免 robots.txt 误封 CSS/JS/图片渲染资源，核对 Content-Signal 并警惕误屏蔽 Google-Extended。", "Allow search and AI retrieval crawlers on target paths, keep CSS/JS/image render assets crawlable in robots.txt, and check Content-Signal and Google-Extended."),
    "SGEO-003": ("在 CDN/WAF（如 Cloudflare）放行主流 AI 检索爬虫 UA，移除公开页面的 403/429、人机验证与登录挑战并复测。", "Allowlist AI retrieval crawler UAs in CDN/WAF and remove 403/429, CAPTCHA, or login walls from public content."),
    "SGEO-005": ("用可抓取的标准 HTML 链接与语义锚文本连接核心页面，修复站内坏链、移除站内重要链接误加的 nofollow，并消除仅在 Sitemap 中的孤儿页。", "Use crawlable HTML links and descriptive anchor text, fix broken internal links, remove accidental internal nofollow, and link orphan pages."),
    "SGEO-006": ("提供合法、全 HTTPS、无脏链且含 <lastmod> 的 sitemap.xml 并在 robots.txt 声明，确保其中 URL 均为 200、可索引、自引用规范且无 Noindex 冲突。", "Serve a valid HTTPS sitemap.xml with <lastmod> declared in robots.txt containing only 200, indexable, self-canonical URLs with no noindex conflicts."),
    "SGEO-007": ("配置唯一的自引用 rel=\"canonical\"（或 HTTP Link 头），确保指向 200/可索引/正文等价的首选主域地址，不与 Noindex、Hreflang 或 Sitemap 冲突。", "Set a single self-referencing canonical URL matching the preferred host and an indexable equivalent target, without conflicting with noindex or hreflang."),
    "SGEO-008": ("移除公开页面误设的 noindex，核对 Meta Robots 与 X-Robots-Tag 无冲突且不将 noindex 页面写入 Sitemap（购物车/登录等功能页自动豁免）。", "Remove unintended noindex on public pages, eliminate Meta/X-Robots-Tag conflicts, and keep noindex URLs out of Sitemap."),
    "SGEO-009": ("通过 SSR/SSG 在初始 HTML 中完整直出核心正文，消除 CSR 空壳与 Loading 占位页。", "Expose complete main content in initial HTML via SSR/SSG and eliminate CSR placeholder shells."),
    "SGEO-010": ("使用标准 HTML <table>（含 <thead>/<th>）承载规格与对比参数，完善列表与代码块结构，避免空容器或纯图替代表格。", "Use semantic HTML <table> with <thead>/<th> for specs and comparisons, and keep list and code containers complete."),
    "SGEO-031": ("为内容图片补齐描述性 Alt 文本，确保链接图片 Alt 准确表达跳转目的，并为纯装饰图标记空 Alt 或 presentation 角色。", "Provide descriptive alt text for content images and linked images, while marking decorative images appropriately."),
    "SGEO-011": ("通过浏览器渲染对照，确保核心正文、H1/H2、表格、内链以及 TDK、Canonical、Noindex、JSON-LD 在原始 HTML 与渲染 DOM 中保持一致。", "Verify via browser rendering that body text, headings, tables, links, TDK, canonical, noindex, and JSON-LD match between raw HTML and rendered DOM."),
    "SGEO-012": ("保持每页唯一非空 H1、清理空标题标签，使页面 Title、H1 与正文核心主题聚焦对应。", "Maintain a single non-empty H1, remove empty heading tags, and align Title, H1, and body topic."),
    "SGEO-013": ("在首段或清晰信息区直给结论，善用“X 是……”定义块、TL;DR 摘要或问答式标题块。", "Place prominent opening answers, explicit definition blocks, TL;DR summaries, or Q&A heading blocks near the top."),
    "SGEO-014": ("整理 H1–H6 标题层级和段落指代使段落自包含，长文建议补充页内锚点目录（TOC）便于扫描与定位。", "Maintain clean H1-H6 hierarchy and self-contained passages, and provide a table of contents for long-form pages."),
    "SGEO-015": ("按产品、对比选型、文档、服务等页面任务补齐参数规格、操作步骤、选型建议或适用条件，避免薄内容。", "Add the specifications, comparison details, steps, or service scope required for each page template to avoid thin content."),
    "SGEO-032": ("消除同语言同模板不同规范页之间的重复或高度近似正文（5-gram 相似度 ≥85%），为各页面补充差异化核心信息。", "Eliminate duplicate or near-duplicate body copy (>=85% 5-gram similarity) across distinct canonical pages of the same language and template."),
    "SGEO-016": ("删去单页内重复和空泛营销段落，用具体量化数据、规格范围与实证案例表达信息。", "Remove repetitive or vague copy and provide concrete quantified metrics, ranges, and examples."),
    "SGEO-017": ("在可见区与结构化数据中标明官方发布主体、作者/简介页与责任团队，并补齐关于、联系方式及隐私/条款/退款等合规信任页入口。", "Expose publisher/author identity and profiles in copy and JSON-LD, alongside contact, about, privacy, terms, or refund trust links."),
    "SGEO-018": ("为关键数据与主张补充出处链接、标准/报告编号、参考来源区及研究方法/样本说明，避免仅放购买/登录链接。", "Support key claims with source links, citations, references, and methodology or sample context."),
    "SGEO-019": ("展示并同步机器可读的 datePublished/dateModified、产品版本号或明确报价/币种信息。", "Expose visible and machine-readable dates, applicable versions, or clear product pricing/currency."),
    "SGEO-020": ("统一跨采样页的组织名称、实体 @id 与同产品报价/版本事实，避免跨页自相矛盾。", "Keep organization names, entity @id values, and product offers consistent across pages."),
    "SGEO-021": ("补齐准确且跨规范页唯一的 Title、Meta Description 与合法 BCP47 HTML lang，并确保与 hreflang 和 og:locale 语言一致。", "Provide accurate, distinct titles and descriptions plus a valid BCP47 HTML lang aligned with hreflang and og:locale."),
    "SGEO-022": ("在 JSON-LD 中统一实体命名、稳定 @id 与 BreadcrumbList，并通过 sameAs、about、mentions 关联官网与权威实体。", "Use consistent entity names, stable @id, BreadcrumbList, and authoritative sameAs/about/mentions links in JSON-LD."),
    "SGEO-023": ("按全页面类型优先部署标准 Schema.org JSON-LD（兼容核验 Microdata/RDFa），修复语法并与页面可见正文对齐。", "Deploy page-appropriate Schema.org JSON-LD (migrating Microdata/RDFa where present), fix syntax, and align with visible copy."),
    "SGEO-024": ("提供规范可读的 /llms.txt（含标题、简介与可达站内链接），并按需补充 /llms-full.txt 或 .md 纯文本直出。", "Provide a readable /llms.txt with working links, and add /llms-full.txt or .md plain-text delivery where appropriate."),
    "SGEO-025": ("优化服务端 TTFB、缓存与跳转链，缩短 HTML 获取耗时（≤800ms 最佳）。", "Optimize TTFB, caching, and redirects to reduce HTML fetch time (<=800ms ideal)."),
    "SGEO-026": ("使用简短（≤100 字符）、小写、连字符语义化路径，减少动态参数，清理会话标识与哈希路由。", "Use short (<=100 chars), lowercase, hyphenated semantic paths without session parameters or hash routes."),
    "SGEO-027": ("声明 width=device-width 且不禁止用户缩放的 viewport，并结合移动端渲染验证横向溢出、字号与触控目标。", "Declare a width=device-width viewport without disabling zoom, and verify mobile layout overflow, font size, and tap targets."),
    "SGEO-028": ("精简超大内联脚本与冗余 HTML 提升正文信噪比，同时减少首屏同步脚本（改用 defer/async）与阻塞样式表。", "Reduce oversized HTML/inline blobs to improve signal ratio, and defer/async render-blocking scripts and stylesheets."),
    "SGEO-029": ("为图片提供可发现的地址、语义化文件名与 width/height 尺寸预留防 CLS，非首屏按需懒加载且避免对高优先级主图误加 lazy。", "Use discoverable URLs, semantic filenames, width/height dimensions for CLS, below-fold lazy loading, and never lazy-load high-priority hero images."),
    "SGEO-030": ("为多语言站点补齐合法 hreflang（HTML 或 HTTP Link 头）、自引用、x-default 与跨页互返链接，并确保与 HTML lang 及 Canonical 一致。", "Provide valid hreflang (HTML or HTTP Link), self-reference, x-default, and reciprocal links aligned with HTML lang and canonical."),
}

IMPACTS = {
    "access": ("影响搜索引擎与 AI 爬虫对站点的访问放行、HTTPS 安全及首屏加载性能。", "Affects search and AI crawler access, HTTPS security, and loading performance."),
    "discovery": ("影响页面在导航内链、Sitemap、Canonical、Noindex 与 llms.txt 下的发现及索引条件。", "Affects discovery via internal links, Sitemap, canonicalization, indexing directives, and llms.txt."),
    "extraction": ("影响搜索引擎与 AI 对初始 HTML 正文、语义表格、图片替代文本及 JS 渲染结果的读取完整性。", "Affects complete extraction of initial HTML content, semantic tables, image alt text, and rendered DOM parity."),
    "semantics": ("影响搜索摘要展示、实体消歧、Schema 富媒体语义与多语言区域识别。", "Affects search snippets, entity disambiguation, Schema semantics, and multilingual targeting."),
    "answers": ("影响主题聚焦、去重原创性、首段答案定位与内容片段的可引用性。", "Affects topic focus, content uniqueness, answer prominence, and reusable citable passages."),
    "trust": ("影响发布主体、合规背书、数据出处、时效报价与跨页事实的可核验性。", "Affects verification of publisher identity, trust policies, claim sources, freshness/pricing, and cross-page consistency."),
}


def _external_profile_host(url: str) -> tuple[bool, str | None]:
    if not url:
        return False, None
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        path = parsed.path.strip("/")
        if parsed.scheme not in {"http", "https"} or not host or not path:
            return False, None
        if host.endswith(".wikipedia.org") or host == "wikipedia.org":
            return True, "wikipedia.org"
        if host in {"wikidata.org", "g2.com", "capterra.com", "trustpilot.com"}:
            return True, host
        if _profile(url):
            return True, host
    except ValueError:
        return False, None
    return False, None


def _detect_analytics_signals(soup: BeautifulSoup, html: str) -> dict[str, bool]:
    lowered = (html or "").lower()
    return {
        "ga4": (
            "googletagmanager.com/gtag/js" in lowered
            or "gtag(" in lowered
            or bool(re.search(r"\bG-[A-Z0-9]{4,}\b", html or ""))
        ),
        "gtm": "googletagmanager.com/gtm.js" in lowered or bool(re.search(r"\bGTM-[A-Z0-9]{4,}\b", html or "")),
        "gsc_verification": bool(soup.find("meta", attrs={"name": re.compile(r"^google-site-verification$", re.I)})),
    }


def _image_filename(src: str) -> tuple[str, bool]:
    if not src or src.startswith("data:"):
        return "", False
    path = urlparse(src).path.rstrip("/")
    filename = path.rsplit("/", 1)[-1] if path else ""
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    non_semantic = bool(stem and NON_SEMANTIC_IMG_RE.fullmatch(stem))
    return filename, non_semantic


def _meta_and_header_directives(soup: BeautifulSoup, header: str) -> tuple[set[str], set[str]]:
    meta_vals = [
        tag.get("content", "")
        for tag in soup.select("meta[name]")
        if (tag.get("name") or "").lower() in {"robots", "googlebot"}
    ]
    meta_tokens = {tok for tok in re.split(r"[,\s]+", " ".join(meta_vals).lower()) if tok}
    header_vals = []
    agent = ""
    for piece in (header or "").split(","):
        scoped = re.match(r"^\s*([\w*-]+):\s*(.*)", piece)
        if scoped and scoped[1].lower() not in {"max-snippet", "max-video-preview", "max-image-preview", "unavailable_after"}:
            agent, piece = scoped[1].lower(), scoped[2]
        if agent in {"", "*", "googlebot"}:
            header_vals.append(piece)
    header_tokens = {tok for tok in re.split(r"[,\s]+", " ".join(header_vals).lower()) if tok}
    return meta_tokens, header_tokens


class SgeoAuditService(GeoAuditService):
    SCORING_VERSION = SGEO_SCORING_VERSION
    DIMENSIONS = DIMENSIONS
    RULES = RULES

    async def audit(
        self,
        url,
        discovery=None,
        *,
        max_pages=8,
        feedback_lang="en",
        mode="standard",
        page_evidence=None,
        target_keywords=None,
        run_live_probes: bool | None = None,
        shared: SharedAuditEvidence | None = None,
        **_,
    ):
        started = perf_counter()
        if shared is not None and (discovery is None or page_evidence is None):
            raise ValueError("Shared audits require discovery and page_evidence")
        if isinstance(discovery, dict):
            discovery = DiscoveryResult.model_validate(discovery)
        resolved = discovery or await self.discovery_service.discover(
            url, full_audit=True, max_pages=max_pages, include_backlinks=False,
        )
        live = (page_evidence is None) if run_live_probes is None else bool(run_live_probes)
        if shared is not None:
            if run_live_probes is False:
                shared.live = False
            live = shared.live
        evidence = page_evidence if page_evidence is not None else await collect_page_evidence(resolved, max_pages)

        sampled_pages: dict[str, Page] = {}
        for item in evidence:
            try:
                page_obj = Page(item)
            except Exception:
                continue
            sampled_pages[item.url] = page_obj

        # Optional bounded browser/PSI measurement when running live with Playwright or PSI enabled.
        measurements: dict[str, dict[str, Any]] = {}
        if live and (settings.allow_playwright or settings.seo_psi_enabled or settings.pagespeed_api_key):
            representatives = representative_pages(sampled_pages.values())
            if representatives:
                measurements = await measure_pages(representatives, resolved, live=True)
                for item in representatives:
                    rendered = (measurements.get(item.url) or {}).get("rendered")
                    if rendered and item.rendered_html is None:
                        item.rendered_html = rendered
                    elif not rendered:
                        item.render_note = measurements.get(item.url, {}).get("render_note") or item.render_note

        # Reuse observed primitive checks, rather than SEO or GEO dimension scores.
        # Retain failed measurements as unknown without a second render attempt.
        geo = await GeoAuditService(self.discovery_service).audit(
            url,
            resolved,
            max_pages=max_pages,
            feedback_lang=feedback_lang,
            mode=mode,
            page_evidence=evidence,
            run_live_probes=live,
            skip_render_urls=set(measurements),
        )

        target_pages = await linked_targets(list(sampled_pages.values()), resolved) if live and sampled_pages else []
        if shared is not None:
            shared.geo = geo
            shared.measurements = measurements
            shared.targets = target_pages
        page_lookup: dict[str, Page] = {}
        for page_obj in [*target_pages, *sampled_pages.values()]:
            page_lookup[_canonical(page_obj.url)] = page_obj
            page_lookup[_canonical(page_obj.item.url)] = page_obj

        preferred_host = urlparse(resolved.final_url).netloc.lower()
        sitemap_urls = {_canonical(u) for u in (resolved.sitemap.discovered_urls or []) if u}
        homepage_canon = _canonical(resolved.final_url)

        # Cross-page inbound link graph for orphan detection & cross-page duplicate body copy.
        inbound_links: Counter[str] = Counter()
        readable_pages = [p for p in sampled_pages.values() if p.readable and not UTILITY_PATH.search(urlparse(p.item.url).path)]
        for p in readable_pages:
            src_canon = _canonical(p.url)
            seen_targets: set[str] = set()
            for target_url, _ in p.internal_anchors:
                tgt_canon = _canonical(target_url)
                if tgt_canon and tgt_canon != src_canon and tgt_canon not in seen_targets:
                    seen_targets.add(tgt_canon)
                    inbound_links[tgt_canon] += 1

        duplicate_body_map = self._compute_cross_page_duplicates(readable_pages)

        # Sitemap sampled target eligibility stats (shared across site).
        sitemap_target_stats = self._evaluate_sitemap_targets(sitemap_urls, page_lookup, preferred_host, resolved)

        signals: dict[str, dict[str, Any]] = {}
        for item in evidence:
            content_type = item.response_headers.get("content-type", "").lower()
            if item.html is None or item.error or not 200 <= (item.status_code or 0) < 300 or (content_type and "html" not in content_type):
                continue
            parsed = parse_html(item.final_url, item.html, scope_url=resolved.scope_root_url)
            soup = BeautifulSoup(item.html, "lxml")
            _, root, main_text = main_document(item.html)
            page_obj = sampled_pages.get(item.url)
            item_canon = _canonical(item.final_url)
            headers_lower = {k.lower(): str(v) for k, v in item.response_headers.items()}
            link_header_entries = _parse_http_link_header(headers_lower.get("link", ""), item.final_url)

            # Collect HTML + HTTP Link alternates.
            alternates = [
                {"lang": (tag.get("hreflang") or "").strip(), "url": urljoin(item.final_url, tag["href"]) if tag.get("href") else ""}
                for tag in soup.select("link[hreflang]")
            ]
            for entry in link_header_entries:
                if entry.get("rel") == "alternate" and entry.get("hreflang"):
                    alternates.append({"lang": entry["hreflang"], "url": entry["href"]})

            # Collect rich image metadata for SGEO-029 (loading/CLS/filenames) and SGEO-031 (Alt).
            image_policies = []
            for img in soup.find_all("img"):
                src = (img.get("src") or img.get("srcset") or "").strip()
                style = (img.get("style") or "").lower()
                w = str(img.get("width") or "").strip()
                h = str(img.get("height") or "").strip()
                filename, non_semantic = _image_filename(src.split()[0] if src else "")
                image_policies.append({
                    "src": src,
                    "loading": (img.get("loading") or "").strip().lower(),
                    "priority": (img.get("fetchpriority") or "").strip().lower(),
                    "width": w or None,
                    "height": h or None,
                    "has_aspect_ratio": "aspect-ratio" in style,
                    "alt": img.get("alt"),
                    "role": (img.get("role") or "").strip().lower(),
                    "aria_hidden": (img.get("aria-hidden") or "").strip().lower() == "true",
                    "is_tracking_pixel": (w == "1" and h == "1"),
                    "filename": filename,
                    "non_semantic_name": non_semantic,
                })

            # Root-only content images & linked image alt check (aligned with SEO alt check).
            root_images = []
            for img in root.select("img"):
                w = str(img.get("width") or "").strip()
                h = str(img.get("height") or "").strip()
                role = (img.get("role") or "").strip().lower()
                aria_hidden = (img.get("aria-hidden") or "").strip().lower() == "true"
                if role in {"presentation", "none"} or aria_hidden or (w == "1" and h == "1"):
                    continue
                alt_val = (img.get("alt") or "").strip()
                src_val = (img.get("src") or img.get("srcset") or "").strip()
                _, non_semantic_alt = _image_filename(alt_val) if alt_val else ("", False)
                root_images.append({
                    "src": src_val,
                    "alt": alt_val,
                    "has_alt": bool(alt_val),
                    "filename_like_alt": bool(alt_val and re.fullmatch(r"[\w.-]+\.(?:png|jpe?g|webp|gif|svg|avif)", alt_val, re.I)) or non_semantic_alt,
                })
            missing_link_image_alt = 0
            for anchor in root.select("a[href]"):
                if anchor.get_text(strip=True) or (anchor.get("aria-label") or "").strip() or (anchor.get("title") or "").strip():
                    continue
                linked_imgs = anchor.select("img")
                if linked_imgs and not any((img.get("alt") or "").strip() for img in linked_imgs):
                    missing_link_image_alt += 1

            # Internal links: broken links + accidental internal nofollow + external link rel audit.
            internal_nofollow_targets: list[str] = []
            broken_internal_links: list[str] = []
            if page_obj:
                seen_broken: set[str] = set()
                for tgt, is_nf in page_obj.internal_anchors:
                    if is_nf and tgt not in internal_nofollow_targets:
                        internal_nofollow_targets.append(tgt)
                    tgt_page = page_lookup.get(_canonical(tgt))
                    if tgt_page and (
                        (tgt_page.item.status_code is not None and tgt_page.item.status_code >= 400)
                        or tgt_page.soft_error
                    ):
                        if tgt not in seen_broken:
                            seen_broken.add(tgt)
                            broken_internal_links.append(tgt)

            ext_rel_counts = {"sponsored": 0, "ugc": 0, "nofollow": 0, "external_total": 0}
            external_profiles: list[dict[str, str]] = []
            seen_ext_profiles: set[str] = set()
            policy_links: list[str] = []
            author_profile_links: list[str] = []
            page_host = urlparse(item.final_url).netloc.lower()
            for a in soup.find_all("a", href=True):
                href = str(a.get("href") or "").strip()
                if not href or href.startswith(("#", "javascript:")):
                    continue
                if href.startswith(("mailto:", "tel:")):
                    continue
                abs_href = absolute(item.final_url, href)
                if not abs_href:
                    continue
                rel_tokens = (
                    {r.lower() for r in a.get("rel")}
                    if isinstance(a.get("rel"), list)
                    else {r.lower() for r in str(a.get("rel") or "").split()}
                )
                link_text = a.get_text(" ", strip=True)
                if urlparse(abs_href).netloc.lower() == page_host:
                    if (POLICY_LINK_RE.search(urlparse(abs_href).path) or POLICY_LINK_RE.search(link_text)) and abs_href not in policy_links:
                        policy_links.append(abs_href)
                    if ("author" in rel_tokens or AUTHOR_LINK_RE.search(urlparse(abs_href).path) or AUTHOR_LINK_RE.search(link_text)) and abs_href not in author_profile_links:
                        author_profile_links.append(abs_href)
                else:
                    ext_rel_counts["external_total"] += 1
                    for key in ("sponsored", "ugc", "nofollow"):
                        if key in rel_tokens:
                            ext_rel_counts[key] += 1
                    is_prof, prof_host = _external_profile_host(abs_href)
                    if is_prof and abs_href not in seen_ext_profiles:
                        seen_ext_profiles.add(abs_href)
                        external_profiles.append({"url": item.final_url, "profile": abs_href, "host": prof_host or "", "source": "link"})

            # Robots render asset checks (CSS/JS/image assets on same origin).
            render_assets = list(page_obj.render_assets) if page_obj else []
            blocked_render_assets = [
                asset for asset in render_assets
                if inspect_robot_path(resolved.robots, asset, crawlers=["Googlebot"]).get("Googlebot") is False
            ]

            # Meta vs Header directives & Canonical/Hreflang target evaluations.
            meta_directives, header_directives = _meta_and_header_directives(soup, headers_lower.get("x-robots-tag", ""))
            meta_noindex = bool(meta_directives & {"noindex", "none"})
            header_noindex = bool(header_directives & {"noindex", "none"})
            meta_index_explicit = "index" in meta_directives and not meta_noindex
            header_index_explicit = "index" in header_directives and not header_noindex
            directive_conflict = (meta_noindex and header_index_explicit) or (header_noindex and meta_index_explicit)

            canonical_eval = self._evaluate_canonical_deep(page_obj, page_lookup, preferred_host, item_canon)
            hreflang_reciprocity = self._evaluate_hreflang_reciprocity(alternates, item_canon, page_lookup)

            # Rendered DOM SEO signal parity when rendered_html is present.
            rendered_parity = None
            if item.rendered_html and page_obj and page_obj.readable:
                try:
                    rendered_page = Page(item, item.rendered_html)
                    if not rendered_page.soft_error and rendered_page.text:
                        _, full_checks = _render_agreement(page_obj, rendered_page)
                        seo_keys = ("title", "description", "canonical", "indexable", "schema")
                        seo_matches = {k: full_checks[k] for k in seo_keys}
                        rendered_parity = {
                            "score": round(sum(seo_matches.values()) / len(seo_matches), 4),
                            "matches": seo_matches,
                        }
                except Exception:
                    rendered_parity = None

            # Heading empty checks, TOC detection, definition block, expert/methodology cues.
            all_root_headings = [(int(h.name[1]), h.get_text(" ", strip=True)) for h in root.select("h1, h2, h3, h4, h5, h6")]
            empty_h1 = any(lvl == 1 and not txt for lvl, txt in all_root_headings)
            empty_headings = sum(1 for _, txt in all_root_headings if not txt)
            toc_anchors = [
                a.get("href", "") for a in soup.select("nav a[href^='#'], aside a[href^='#'], [class*='toc' i] a[href^='#'], [id*='toc' i] a[href^='#']")
                if len((a.get("href") or "").strip()) > 1
            ]
            if len(toc_anchors) < 3:
                toc_anchors = [a.get("href", "") for a in root.select("ul a[href^='#'], ol a[href^='#']") if len((a.get("href") or "").strip()) > 1]
            has_toc = len(set(toc_anchors)) >= 3
            definition_block_detected = bool(DEFINITION_BLOCK_RE.search(main_text[:2500]))
            expert_method_signal = bool(EXPERT_METHOD_RE.search(main_text))

            # Microdata / RDFa & BreadcrumbList signals.
            microdata_types = sorted(page_obj.microdata_types) if page_obj else []
            has_breadcrumb_list = (
                "breadcrumblist" in (page_obj.schema_types if page_obj else set())
                or "breadcrumblist" in microdata_types
            )

            # Semantic tables / containers (recomputed cleanly without image Alt penalty).
            containers = root.find_all(["table", "pre", "code", "ul", "ol", "dl"])
            empty_containers = [tag.name for tag in containers if not tag.get_text(" ", strip=True)]
            tables = root.find_all("table")
            tables_without_headers = sum(1 for t in tables if not t.find(["thead", "th", "caption"]))

            # Contact signal & repetition signal.
            contact_signal = bool(
                re.search(r"mailto:|tel:|\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", item.html, re.I)
                or any(re.search(r"/(?:contact|support)(?:/|$)", urlparse(u["url"]).path, re.I) for u in parsed.get("internal_links", []))
            )
            rep_match = REPETITION.search(main_text[:50000])
            repeated_phrase = rep_match[1] if rep_match else None

            og_locale = (parsed.get("open_graph") or {}).get("og:locale", "")
            page_meas = measurements.get(item.url) or {}
            orphan_candidate = bool(
                len(readable_pages) >= 2
                and item_canon in sitemap_urls
                and item_canon != homepage_canon
                and inbound_links.get(item_canon, 0) == 0
            )

            parsed.update(
                final_url=item.final_url,
                status_code=item.status_code,
                response_headers=dict(item.response_headers),
                html_bytes=len(item.html.encode("utf-8")),
                main_text_bytes=len(main_text.encode("utf-8")),
                main_text=main_text,
                source_truncated=item.source_truncated,
                alternates=alternates,
                og_locale=og_locale,
                image_policies=image_policies,
                root_images=root_images,
                missing_link_image_alt=missing_link_image_alt,
                mixed_content=list(page_obj.mixed_content) if page_obj else [],
                security_headers=evaluate_security_headers(item.response_headers),
                render_blocking=assess_render_blocking(parsed["scripts"], parsed["stylesheets"]),
                blocked_render_assets=blocked_render_assets[:5],
                render_assets_checked=len(render_assets),
                internal_nofollow_targets=internal_nofollow_targets[:5],
                broken_internal_links=broken_internal_links[:5],
                orphan_candidate=orphan_candidate,
                external_link_rels=ext_rel_counts,
                external_profiles=external_profiles[:12],
                policy_links=policy_links[:6],
                author_profile_links=author_profile_links[:5],
                contact_signal=contact_signal,
                in_sitemap=item_canon in sitemap_urls,
                sitemap_target_stats=sitemap_target_stats,
                canonical_eval=canonical_eval,
                hreflang_reciprocity=hreflang_reciprocity,
                is_utility_path=bool(UTILITY_PATH.search(urlparse(item.url).path)),
                directive_conflict=directive_conflict,
                rendered_parity=rendered_parity,
                empty_h1=empty_h1,
                empty_headings=empty_headings,
                definition_block_detected=definition_block_detected,
                has_toc=has_toc,
                toc_anchor_count=len(set(toc_anchors)),
                expert_method_signal=expert_method_signal,
                microdata_rdfa_types=microdata_types[:10],
                has_breadcrumb_list=has_breadcrumb_list,
                containers_count=len(containers),
                empty_containers=empty_containers[:5],
                table_count=len(tables),
                tables_without_headers=tables_without_headers,
                duplicate_body=duplicate_body_map.get(item.url),
                analytics=_detect_analytics_signals(soup, item.html),
                repeated_phrase=repeated_phrase,
                mobile_usability=page_meas.get("mobile_usability"),
                mobile_overlay=page_meas.get("overlay"),
                psi_mobile=page_meas.get("mobile"),
                psi_desktop=page_meas.get("desktop"),
            )
            signals[item.url] = parsed

        raw_same_as = (
            resolved.schema_summary.get("same_as")
            if isinstance(resolved.schema_summary, dict)
            else getattr(resolved.schema_summary, "same_as", None)
        )
        site_context = {
            "preferred_host": preferred_host,
            "sitemap_url_count": len(resolved.sitemap.discovered_urls or []),
            "discovery_same_as": list(raw_same_as or []),
            "measurements": measurements,
        }
        result = self.build(
            geo,
            signals=signals,
            feedback_lang=feedback_lang,
            site_context=site_context,
            target_keywords=target_keywords,
        )
        result.duration_ms = int((perf_counter() - started) * 1000)
        return result

    @staticmethod
    def _compute_cross_page_duplicates(readable_pages: list[Page]) -> dict[str, dict[str, Any]]:
        groups: dict[tuple[str, str], list[Page]] = defaultdict(list)
        for p in readable_pages:
            groups[(p.lang, p.kind)].append(p)
        output: dict[str, dict[str, Any]] = {}
        for group in groups.values():
            exact: dict[tuple[str, ...], set[str]] = defaultdict(set)
            for p in group:
                if p.words:
                    exact[tuple(p.words)].add(p.identity)
            for p in group:
                peers = [other for other in group[:32] if p.identity != other.identity]
                matches = set(exact[tuple(p.words)] - {p.identity}) if p.words else set()
                max_sim = 1.0 if matches else 0.0
                for other in peers:
                    if not p.shingles or not other.shingles:
                        continue
                    union = len(p.shingles | other.shingles)
                    if not union:
                        continue
                    sim = len(p.shingles & other.shingles) / union
                    if sim > max_sim:
                        max_sim = sim
                    if sim >= 0.85:
                        matches.add(other.url)
                output[p.item.url] = {
                    "matched_urls": sorted(matches)[:5],
                    "peers_compared": len(peers),
                    "max_similarity": round(max_sim, 4),
                    "has_words": bool(p.words),
                }
        return output

    @staticmethod
    def _evaluate_sitemap_targets(
        sitemap_urls: set[str],
        page_lookup: dict[str, Page],
        preferred_host: str,
        discovery: DiscoveryResult,
    ) -> dict[str, Any]:
        checked = 0
        bad_targets: list[str] = []
        noindex_conflicts: list[str] = []
        host_mismatches: list[str] = []
        for url in sitemap_urls:
            page_obj = page_lookup.get(url)
            if not page_obj:
                continue
            checked += 1
            if urlparse(page_obj.url).netloc.lower() != preferred_host:
                host_mismatches.append(page_obj.url)
            if page_obj.readable and not page_obj.indexable:
                noindex_conflicts.append(page_obj.url)
                bad_targets.append(page_obj.url)
            elif (
                (page_obj.item.status_code is not None and page_obj.item.status_code != 200)
                or page_obj.soft_error
                or (page_obj.readable and page_obj.canonical and _canonical(page_obj.canonical) != _canonical(page_obj.url))
            ):
                bad_targets.append(page_obj.url)
        return {
            "checked": checked,
            "bad_targets": sorted(set(bad_targets))[:5],
            "noindex_conflicts": sorted(set(noindex_conflicts))[:5],
            "host_mismatches": sorted(set(host_mismatches))[:5],
            "sitemap_url_count": len(discovery.sitemap.discovered_urls or []),
            "needs_split": len(discovery.sitemap.discovered_urls or []) > 50_000,
        }

    @staticmethod
    def _evaluate_canonical_deep(
        page_obj: Page | None,
        page_lookup: dict[str, Page],
        preferred_host: str,
        item_canon: str,
    ) -> dict[str, Any]:
        if not page_obj:
            return {}
        canonicals = sorted(page_obj.canonicals)
        multi_tag = len(page_obj.canonicals) > 1
        target_url = page_obj.canonical
        target_canon = _canonical(target_url) if target_url else ""
        host_mismatch = bool(target_url and urlparse(target_url).netloc.lower() != preferred_host)
        noindex_conflict = bool(not page_obj.indexable and target_canon and target_canon != item_canon)
        target_verified = False
        target_ok = None
        body_equivalent = None
        if target_canon and target_canon != item_canon:
            tgt = page_lookup.get(target_canon)
            if tgt:
                target_verified = True
                target_ok = bool(
                    tgt.readable
                    and tgt.indexable
                    and (not tgt.canonical or _canonical(tgt.canonical) == target_canon)
                )
                if target_ok and page_obj.shingles and tgt.shingles:
                    union = len(page_obj.shingles | tgt.shingles)
                    body_equivalent = bool(union and (len(page_obj.shingles & tgt.shingles) / union) >= 0.85)
        return {
            "declared": canonicals,
            "multi_tag": multi_tag,
            "host_mismatch": host_mismatch,
            "noindex_conflict": noindex_conflict,
            "target_verified": target_verified,
            "target_ok": target_ok,
            "body_equivalent": body_equivalent,
            "canonical_url": target_url or None,
        }

    @staticmethod
    def _evaluate_hreflang_reciprocity(
        alternates: list[dict[str, str]],
        item_canon: str,
        page_lookup: dict[str, Page],
    ) -> dict[str, Any]:
        if not alternates:
            return {"verified": False, "checked": 0, "reciprocal_ok": 0, "missing_reciprocity": [], "broken_targets": []}
        self_langs = {a["lang"].lower() for a in alternates if a["url"] and _canonical(a["url"]) == item_canon and a["lang"].lower() != "x-default"}
        checked = 0
        reciprocal_ok = 0
        missing_reciprocity: list[str] = []
        broken_targets: list[str] = []
        for alt in alternates:
            tgt_url = alt.get("url") or ""
            tgt_canon = _canonical(tgt_url) if tgt_url else ""
            if not tgt_canon or tgt_canon == item_canon:
                continue
            tgt_page = page_lookup.get(tgt_canon)
            if not tgt_page:
                continue
            checked += 1
            if not tgt_page.readable or not tgt_page.indexable:
                broken_targets.append(tgt_url)
                continue
            tgt_back_urls = {_canonical(u) for _, u in tgt_page.alternates if u}
            tgt_back_pairs = {(code.lower(), _canonical(u)) for code, u in tgt_page.alternates if u}
            back_ok = (
                any((lang, item_canon) in tgt_back_pairs for lang in self_langs)
                if self_langs
                else (item_canon in tgt_back_urls)
            )
            if back_ok:
                reciprocal_ok += 1
            else:
                missing_reciprocity.append(tgt_url)
        return {
            "verified": checked > 0,
            "checked": checked,
            "reciprocal_ok": reciprocal_ok,
            "missing_reciprocity": missing_reciprocity[:5],
            "broken_targets": broken_targets[:5],
        }

    def build(self, geo, *, signals=None, feedback_lang="en", site_context=None, target_keywords=None):
        """Re-score primitive evidence under the SGEO v3 rubric, including old captures."""
        geo = GeoAuditResult.model_validate(geo) if isinstance(geo, dict) else geo
        lang = feedback_lang
        site_context = site_context or {}
        documents = {page.final_url: (signals or {}).get(page.url, {}) for page in geo.pages}
        duplicates = {
            key: Counter(str(s[key]).strip().casefold() for s in documents.values() if s.get(key))
            for key in ("title", "meta_description")
        }
        pages = []
        for page in geo.pages:
            source = {c.id: c for d in page.dimensions.values() for c in d.checks}
            signal = (signals or {}).get(page.url)
            if signal:
                signal = {
                    **signal,
                    "final_url": signal.get("final_url") or page.final_url,
                    **{
                        f"duplicate_{key}": duplicates[key][str(signal.get(key) or "").strip().casefold()] > 1
                        for key in duplicates
                    },
                }
            checks = []
            fetch_blocked = any(c.blocker for key, c in source.items() if key in {"GEO-001", "GEO-003"})
            for rule_id, dimension, points, zh, en in RULES:
                rule_num = int(rule_id[-3:])
                original = source.get(rule_id.replace("SGEO-", "GEO-")) if rule_num <= 26 else None
                check = original.model_copy(deep=True) if original else GeoCheckResult(
                    id=rule_id, dimension=dimension, label="", max_points=points, status="unknown",
                    evidence={"reason": "This measurement is absent from the saved page evidence."},
                )
                check.id, check.dimension, check.max_points = rule_id, dimension, points
                check.label = self._label(zh, en, lang)
                check.recommendation = self._label(*REMEDIES[rule_id], lang)
                check.impact = self._label(*IMPACTS[dimension], lang)
                check.acceptance_criteria = self._label(
                    f"重新检测「{zh}」，适用采样页面均通过并留存证据。",
                    f"Recheck {en}; all applicable sampled pages pass with recorded evidence.",
                    lang,
                )
                if rule_id in RECOVERED_SIGNAL_CHECKS and not signal:
                    check.status, check.value = "unknown", None
                if signal and not fetch_blocked:
                    self._page_signals(check, signal, page.page_type, lang)
                checks.append(check)

            dimensions = {}
            for key, (points, zh, en) in DIMENSIONS.items():
                owned = [c for c in checks if c.dimension == key]
                applicable = sum(c.max_points for c in owned if c.status != "na")
                measured = sum(c.max_points for c in owned if c.status not in {"na", "unknown"})
                earned = sum(c.max_points * (c.value or 0) for c in owned if c.status not in {"na", "unknown"})
                dimensions[key] = GeoDimensionResult(
                    key=key, label=self._label(zh, en, lang), weight=points / 100,
                    applicable_points=applicable, measured_points=measured, earned_points=earned,
                    score=round(100 * earned / measured, 2) if measured else None,
                    evidence_coverage=measured / applicable if applicable else 1, checks=owned,
                )
            blockers = [{"url": page.url, "check_id": c.id, "reason": c.label, "evidence": c.evidence} for c in checks if c.blocker]
            score, coverage, _ = self._scores(dimensions)
            status = "blocked" if blockers else "provisional" if any(c.status == "unknown" for c in checks) else ScoringService().status_from_score(score or 0)
            page_fields = {key: signal[key] for key in ("title", "meta_description", "canonical", "lang", "word_count", "html_length") if signal and key in signal}
            if signal:
                if "h1_count" in signal or "headings" in signal:
                    page_fields["h1_count"] = signal.get("h1_count", sum(h["level"] == "h1" for h in signal.get("headings", [])))
                if "image_count" in signal or "images" in signal:
                    page_fields["image_count"] = signal.get("image_count", len(signal.get("images", [])))
            index_check = next((c for c in checks if c.id == "SGEO-008"), None)
            if index_check and index_check.status not in {"unknown", "na"}:
                page_fields["noindex_detected"] = index_check.value == 0
            pages.append(SgeoPageResult.model_validate({
                **page.model_dump(), **page_fields,
                "dimensions": dimensions, "score": score, "evidence_coverage": coverage, "status": status, "blockers": blockers,
            }))

        counts = Counter(page.page_type for page in pages)
        weights = [1 / (len(counts) * counts[page.page_type]) for page in pages] if counts else []
        dimensions = self._aggregate(pages, weights, lang)
        score, coverage, bounds = self._scores(dimensions)
        blockers = [b for p in pages for b in p.blockers]
        unknown = sum(c.status == "unknown" for p in pages for d in p.dimensions.values() for c in d.checks)
        provisional = unknown > 0 or not pages
        status = "blocked" if blockers else "provisional" if provisional else ScoringService().status_from_score(score or 0)
        failed = sorted(
            (c for d in dimensions.values() for c in d.checks if c.status in {"partial", "fail"}
             and any(p.status in {"fail", "partial"} for page in pages for p in page.dimensions[c.dimension].checks if p.id == c.id)),
            key=lambda c: (not c.blocker, c.dimension not in {"access", "discovery", "extraction"}, -(c.max_points * (1 - (c.value or 0)))),
        )
        advisories = self._build_advisories(signals or {}, site_context, target_keywords or {}, lang)
        geo_aux = geo.auxiliary or {}
        return SgeoAuditResult(
            score_name=self._label("SGEO 搜索与生成式引擎就绪度", "SGEO search and generative-engine readiness", lang),
            score=score, status=status,
            readiness_status="blocked" if blockers else "unverified" if provisional else "ready" if (score or 0) >= 85 else "needs_work",
            provisional=provisional, score_range=bounds, dimensions=dimensions, pages=pages, blockers=blockers,
            coverage={
                **geo.coverage, "sampled_pages": len(pages), "page_type_counts": dict(counts),
                "sample_weights": {page.url: round(weight, 6) for page, weight in zip(pages, weights)},
                "blocked_pages": len({b["url"] for b in blockers}),
                "blocked_page_ratio": len({b["url"] for b in blockers}) / len(pages) if pages else 0,
                "evidence_coverage": coverage, "unknown_checks": unknown, "total_checks": len(RULES),
            },
            issues=[c.label for c in failed], recommendations=list(dict.fromkeys(c.recommendation for c in failed)),
            audit_mode=geo.audit_mode,
            advisories=advisories,
            processing_notes=[
                self._label("SGEO（onsite-sgeo-v3）统一采用四阶段（可获取 35% / 可理解 30% / 可引用 20% / 可推荐 15%）× 六维架构，共 31 项唯一计分检查（100 分）与 6 项不计分辅助复核；同一检查只计分一次。", "SGEO (onsite-sgeo-v3) uses four stages x six dimensions with 31 unique scored checks (100 points) and 6 unscored advisories; each check is scored once.", lang),
                self._label("总分直接由逐项证据计算，不使用 SEO 或 GEO 总分、维度分做平均。", "The total is calculated from check evidence, without averaging SEO or GEO totals or dimension scores.", lang),
                self._label("先逐页计分，再按页面类型等权、同类型页面等权汇总；失败页保留在样本中。", "Score pages individually, then weight page types equally and pages equally within each type; failed pages remain in the sample.", lang),
                self._label("v3 补齐 SEO+GEO 深度检查：拆出图片 Alt（SGEO-031）、新增跨页重复正文去重（SGEO-032），深化混合内容/安全头、渲染资源放行、站内坏链/nofollow/孤儿页、Sitemap/Canonical/Noindex 交叉冲突、渲染 TDK/Schema 一致性、Hreflang 互返与合规信任页。", "v3 adds dedicated Image Alt (SGEO-031), cross-page duplicate body copy (SGEO-032), and deeper SEO+GEO checks across mixed content, render assets, broken links, cross-check conflicts, render parity, hreflang reciprocity, and trust policies.", lang),
                self._label("GA4/GSC、Open Graph/Twitter Card、Core Web Vitals（PSI/CrUX）、关键词相关性与重复词、第三方平台/百科实体及外链 sponsored/ugc 均在辅助复核层输出，不计入 100 分主分。", "GA4/GSC, Open Graph/Twitter Cards, Core Web Vitals (PSI/CrUX), target keywords, external entity/platform profiles, and link rel attributes are reported as unscored advisories.", lang),
                self._label("评分不代表实际收录、排名或 AI 引用概率；AI 配置不改变规则分。", "This score does not establish indexing, rankings or AI citation probability; LLM settings do not change rule scores.", lang),
            ],
            auxiliary={
                "scored": False,
                "continuous_monitoring": geo_aux.get("continuous_monitoring", "Repeated-fetch stability (former SGEO-004) is tracked via continuous observation."),
                "google_extended_allowed": geo_aux.get("google_extended_allowed"),
                "content_signals": geo_aux.get("content_signals", {}),
                "llm_policy_urls": geo_aux.get("llm_policy_urls", []),
                "advisory_count": len(advisories),
                "actual_indexing": "not_verified",
                "actual_ai_citations": "not_measured",
            },
        )

    @staticmethod
    def _set_score(check: GeoCheckResult, value: float | None, *, na: bool = False) -> None:
        if na:
            check.value = None
            check.status = "na"
        elif value is None:
            check.value = None
            check.status = "unknown"
        else:
            clamped = max(0.0, min(1.0, float(value)))
            if abs(clamped - 1.0) <= 1e-9:
                clamped = 1.0
            elif abs(clamped) <= 1e-9:
                clamped = 0.0
            check.value = clamped
            check.status = "pass" if clamped == 1.0 else "fail" if clamped == 0.0 else "partial"

    @classmethod
    def _page_signals(cls, check: GeoCheckResult, signal: dict[str, Any], page_type: str, lang: str) -> None:
        cid = check.id

        # --- SGEO-001: Mixed content + security headers signal ---
        if cid == "SGEO-001" and check.value is not None and check.value > 0:
            mixed = signal.get("mixed_content") or []
            sec = signal.get("security_headers") or {}
            sec_checks = sec.get("checks") or {}
            missing_core = [h for h in CORE_SECURITY_HEADERS if not (sec_checks.get(h) or {}).get("present")]
            headers = signal.get("response_headers") or {}
            is_https = str(signal.get("final_url") or "").startswith("https://")
            val = float(check.value)
            if mixed:
                val = max(0.25, val - 0.25)
            if is_https and len(headers) > 1 and len(missing_core) == len(CORE_SECURITY_HEADERS):
                val = max(0.25, val - 0.1)
            check.evidence = {
                **check.evidence,
                "mixed_content": mixed[:5],
                "security_headers_score": sec.get("score"),
                "missing_core_security_headers": missing_core,
            }
            cls._set_score(check, val)
            return

        # --- SGEO-002: Robots render assets (CSS/JS/image) ---
        if cid == "SGEO-002" and check.value is not None:
            blocked_assets = signal.get("blocked_render_assets") or []
            check.evidence = {
                **check.evidence,
                "render_assets_checked": signal.get("render_assets_checked", 0),
                "blocked_render_assets": blocked_assets,
            }
            if blocked_assets:
                cls._set_score(check, min(float(check.value), 0.5))
            return

        # --- SGEO-005: Broken internal links + accidental internal nofollow + orphan signal ---
        if cid == "SGEO-005" and check.status not in {"na", "unknown"} and check.value is not None:
            broken = signal.get("broken_internal_links") or []
            nf_targets = signal.get("internal_nofollow_targets") or []
            orphan = bool(signal.get("orphan_candidate"))
            val = float(check.value)
            if broken:
                val -= 0.35
            if nf_targets:
                val -= 0.25
            if orphan:
                val -= 0.15
            check.evidence = {
                **check.evidence,
                "broken_internal_links": broken,
                "internal_nofollow_targets": nf_targets,
                "internal_nofollow_count": len(nf_targets),
                "orphan_candidate": orphan,
            }
            cls._set_score(check, val)
            return

        # --- SGEO-006: Sitemap target eligibility & noindex conflict ---
        if cid == "SGEO-006" and check.value is not None:
            stats = signal.get("sitemap_target_stats") or {}
            bad = stats.get("bad_targets") or []
            ni_conflicts = stats.get("noindex_conflicts") or []
            host_mismatches = stats.get("host_mismatches") or []
            val = float(check.value)
            if ni_conflicts:
                val -= 0.25
            elif bad:
                val -= 0.2
            if host_mismatches:
                val -= 0.1
            check.evidence = {
                **check.evidence,
                "sitemap_targets_checked": stats.get("checked", 0),
                "sitemap_bad_targets": bad,
                "sitemap_noindex_conflicts": ni_conflicts,
                "sitemap_host_mismatches": host_mismatches,
                "sitemap_needs_split": stats.get("needs_split", False),
            }
            cls._set_score(check, val)
            return

        # --- SGEO-007: Canonical target reachability, body equivalence & cross-check conflicts ---
        if cid == "SGEO-007" and check.value is not None:
            ce = signal.get("canonical_eval") or {}
            if ce:
                val = float(check.value)
                if ce.get("multi_tag"):
                    val = 0.0
                else:
                    if ce.get("target_verified"):
                        if ce.get("target_ok") and ce.get("body_equivalent") is not False:
                            val = max(val, 0.75)
                        else:
                            val = 0.0
                    if ce.get("host_mismatch"):
                        val = max(0.0, val - 0.25)
                    if ce.get("noindex_conflict"):
                        val = max(0.0, val - 0.25)
                check.evidence = {
                    **check.evidence,
                    "canonical_multi_tag": ce.get("multi_tag", False),
                    "canonical_host_mismatch": ce.get("host_mismatch", False),
                    "canonical_noindex_conflict": ce.get("noindex_conflict", False),
                    "canonical_target_verified": ce.get("target_verified", False),
                    "canonical_target_ok": ce.get("target_ok"),
                    "canonical_body_equivalent": ce.get("body_equivalent"),
                }
                cls._set_score(check, val)
            return

        # --- SGEO-008: Utility page exclusion + Meta/Header & Sitemap conflicts ---
        if cid == "SGEO-008":
            if signal.get("is_utility_path"):
                check.blocker = False
                check.evidence = {**check.evidence, "utility_page_excluded": True}
                cls._set_score(check, None, na=True)
                return
            conflict = bool(signal.get("directive_conflict"))
            noindex_in_sitemap = bool(check.evidence.get("noindex_detected") and signal.get("in_sitemap"))
            check.evidence = {
                **check.evidence,
                "directive_conflict": conflict,
                "noindex_in_sitemap": noindex_in_sitemap,
            }
            if conflict and check.value is not None:
                cls._set_score(check, min(float(check.value), 0.5))
            return

        # --- SGEO-010: Focused semantic tables/containers (Alt moved to SGEO-031) ---
        if cid == "SGEO-010":
            if signal.get("source_truncated"):
                cls._set_score(check, None)
                return
            if "containers_count" in signal:
                empty_containers = signal.get("empty_containers") or []
                tables_without_headers = int(signal.get("tables_without_headers") or 0)
                missing_semantic_table = bool(check.evidence.get("missing_semantic_table_for_specs"))
                if empty_containers:
                    val = 0.0
                else:
                    val = 1.0
                    if tables_without_headers:
                        val -= 0.25
                    if missing_semantic_table:
                        val -= 0.25
                    val = max(0.25, val)
                check.evidence = {
                    **check.evidence,
                    "containers": signal.get("containers_count", 0),
                    "empty_containers": empty_containers,
                    "table_count": signal.get("table_count", 0),
                    "tables_without_headers": tables_without_headers,
                    "image_alt_moved_to": "SGEO-031",
                }
                check.evidence.pop("images_without_text", None)
                cls._set_score(check, val)
            return

        # --- SGEO-031: Content & linked image Alt text (NEW standalone check) ---
        if cid == "SGEO-031":
            if signal.get("source_truncated"):
                check.evidence = {"reason": "HTML truncated before image alt attributes could be verified."}
                cls._set_score(check, None)
                return
            if "root_images" not in signal:
                return
            root_images = signal.get("root_images") or []
            missing_link_alt = int(signal.get("missing_link_image_alt") or 0)
            if not root_images and missing_link_alt == 0:
                check.evidence = {"content_images": 0, "covered": 0, "missing_link_image_alt": 0}
                cls._set_score(check, None, na=True)
                return
            covered = sum(1 for img in root_images if img.get("has_alt"))
            filename_like = sum(1 for img in root_images if img.get("filename_like_alt"))
            if root_images:
                alt_ratio = (covered - 0.25 * filename_like) / len(root_images)
                alt_ratio = max(0.0, alt_ratio)
                if missing_link_alt:
                    alt_ratio = min(alt_ratio, 0.5) if covered else 0.0
            else:
                alt_ratio = 0.0
            check.evidence = {
                "content_images": len(root_images),
                "covered": covered,
                "filename_like_alt_count": filename_like,
                "missing_link_image_alt": missing_link_alt,
                "missing_samples": [img.get("src", "") for img in root_images if not img.get("has_alt")][:5],
            }
            cls._set_score(check, alt_ratio)
            return

        # --- SGEO-011: Rendered DOM parity (+ TDK/Canonical/Noindex/Schema agreement) ---
        if cid == "SGEO-011" and check.value is not None:
            parity = signal.get("rendered_parity")
            if isinstance(parity, dict) and parity.get("score") is not None:
                blended = round(0.6 * float(check.value) + 0.4 * float(parity["score"]), 4)
                check.evidence = {**check.evidence, "seo_signal_parity": parity}
                cls._set_score(check, blended)
            return

        # --- SGEO-012: Empty headings check ---
        if cid == "SGEO-012" and check.value is not None:
            empty_h1 = bool(signal.get("empty_h1"))
            empty_headings = int(signal.get("empty_headings") or 0)
            val = float(check.value)
            if empty_h1:
                val -= 0.25
            elif empty_headings:
                val -= 0.1
            check.evidence = {**check.evidence, "empty_h1": empty_h1, "empty_headings": empty_headings}
            cls._set_score(check, val)
            return

        # --- SGEO-013: Explicit definition block support ---
        if cid == "SGEO-013" and check.value is not None:
            has_def = bool(signal.get("definition_block_detected"))
            check.evidence = {**check.evidence, "definition_block_detected": has_def}
            if has_def and float(check.value) < 1.0:
                cls._set_score(check, 1.0)
            return

        # --- SGEO-014: Long-form TOC signal ---
        if cid == "SGEO-014" and check.value is not None:
            wc = int(signal.get("word_count") or 0)
            check.evidence = {
                **check.evidence,
                "long_form_page": wc >= 1000,
                "has_toc": bool(signal.get("has_toc")),
                "toc_anchor_count": int(signal.get("toc_anchor_count") or 0),
            }
            return

        # --- SGEO-032: Cross-page duplicate body copy (NEW) ---
        if cid == "SGEO-032":
            if signal.get("source_truncated"):
                check.evidence = {"reason": "HTML truncated before cross-page body deduplication."}
                cls._set_score(check, None)
                return
            dup = signal.get("duplicate_body")
            if not isinstance(dup, dict):
                return
            peers = int(dup.get("peers_compared") or 0)
            matches = dup.get("matched_urls") or []
            check.evidence = {
                "peers_compared": peers,
                "matched_urls": matches,
                "max_similarity": dup.get("max_similarity"),
                "similarity_threshold": 0.85,
            }
            if peers == 0 or not dup.get("has_words"):
                cls._set_score(check, None, na=True)
            else:
                cls._set_score(check, 0.0 if matches else 1.0)
            return

        # --- SGEO-017: Author profile + compliance trust policy links + contact ---
        if cid == "SGEO-017" and check.value is not None:
            policy_links = signal.get("policy_links") or []
            author_links = signal.get("author_profile_links") or []
            contact_sig = bool(signal.get("contact_signal"))
            val = float(check.value)
            if (policy_links or author_links or contact_sig) and val < 1.0:
                val = min(1.0, val + 0.15)
            check.evidence = {
                **check.evidence,
                "policy_links": policy_links,
                "author_profile_links": author_links,
                "contact_signal": contact_sig,
            }
            cls._set_score(check, val)
            return

        # --- SGEO-018: Methodology / expert quote signal ---
        if cid == "SGEO-018" and check.status not in {"na", "unknown"} and check.value is not None:
            has_method = bool(signal.get("expert_method_signal"))
            check.evidence = {**check.evidence, "expert_or_methodology_signal": has_method}
            if has_method and float(check.value) < 1.0:
                cls._set_score(check, min(1.0, float(check.value) + 0.1))
            return

        # --- SGEO-021: TDK uniqueness + valid BCP47 lang + hreflang/og:locale consistency ---
        if cid == "SGEO-021":
            parts = {key: signal.get(key) for key in ("title", "meta_description", "lang")}
            if not all(key in signal for key in parts):
                return
            if signal.get("source_truncated") and not all(parts.values()):
                cls._set_score(check, None)
                return
            raw_lang = (parts["lang"] or "").strip().lower()
            valid_lang = bool(raw_lang and BCP47_RE.fullmatch(raw_lang))
            lang_conflicts: list[str] = []
            if valid_lang:
                base_lang = raw_lang.split("-")[0]
                final_canon = _canonical(signal.get("final_url") or "")
                self_hreflangs = {
                    a["lang"].lower()
                    for a in (signal.get("alternates") or [])
                    if a.get("url") and _canonical(a["url"]) == final_canon and (a.get("lang") or "").lower() != "x-default"
                }
                if any(code.split("-")[0] != base_lang for code in self_hreflangs):
                    lang_conflicts.append("hreflang_mismatch")
                og_locale = (signal.get("og_locale") or "").strip().lower()
                if og_locale and og_locale.replace("_", "-").split("-")[0] != base_lang:
                    lang_conflicts.append("og_locale_mismatch")
            lang_part = 1.0 if (valid_lang and not lang_conflicts) else (0.5 if valid_lang else 0.0)
            value = (
                int(bool(parts["title"]) and not signal.get("duplicate_title"))
                + int(bool(parts["meta_description"]) and not signal.get("duplicate_meta_description"))
                + lang_part
            ) / 3
            check.evidence = {
                **parts,
                "duplicate_title": signal.get("duplicate_title", False),
                "duplicate_description": signal.get("duplicate_meta_description", False),
                "valid_bcp47_lang": valid_lang,
                "lang_conflicts": lang_conflicts,
            }
            cls._set_score(check, value)
            return

        # --- SGEO-022: BreadcrumbList + Wikipedia/Wikidata sameAs awareness ---
        if cid == "SGEO-022" and check.status not in {"na", "unknown"} and check.value is not None:
            has_bc = bool(signal.get("has_breadcrumb_list"))
            same_as = check.evidence.get("same_as") or []
            wiki_links = [u for u in same_as if any(h in (urlparse(u).hostname or "").lower() for h in WIKI_HOSTS)]
            check.evidence = {
                **check.evidence,
                "has_breadcrumb_list": has_bc,
                "wiki_same_as": wiki_links[:5],
            }
            if has_bc and float(check.value) < 1.0:
                cls._set_score(check, min(1.0, float(check.value) + 0.1))
            return

        # --- SGEO-023: Microdata / RDFa fallback recognition ---
        if cid == "SGEO-023" and check.status not in {"na", "unknown"} and check.value is not None:
            micro = set(signal.get("microdata_rdfa_types") or [])
            check.evidence = {**check.evidence, "microdata_rdfa_types": sorted(micro)[:10]}
            if float(check.value) == 0.0 and micro and not (check.evidence.get("syntax_errors")):
                expected = set(check.evidence.get("expected_types") or [])
                matched_micro = bool(micro & expected) if expected else bool(micro)
                if not matched_micro:
                    if page_type in {"homepage", "about", "contact"} and (micro & ORGANIZATION_LIKE_TYPES):
                        matched_micro = True
                    elif page_type == "product" and (micro & PRODUCT_LIKE_TYPES):
                        matched_micro = True
                    elif page_type in {"article", "documentation", "case_study"} and (micro & ARTICLE_LIKE_TYPES):
                        matched_micro = True
                if matched_micro:
                    check.evidence = {**check.evidence, "format": "microdata_or_rdfa"}
                    cls._set_score(check, 0.5)
            return

        # --- SGEO-026: URL length > 100 & underscore hygiene ---
        if cid == "SGEO-026" and check.value is not None:
            final_url = str(signal.get("final_url") or "")
            path = urlparse(final_url).path
            too_long = len(final_url) > 100
            has_underscore = "_" in path
            check.evidence = {
                **check.evidence,
                "url_length": len(final_url),
                "too_long_url": too_long,
                "underscore_in_path": has_underscore,
            }
            if (too_long or has_underscore) and float(check.value) > 0.75:
                cls._set_score(check, 0.75)
            return

        # --- SGEO-027: Mobile viewport + zoom lock + optional Playwright layout ---
        if cid == "SGEO-027":
            viewport = signal.get("viewport")
            value: float | None = None
            zoom_blocked = False
            if "viewport" in signal:
                vp_ok = bool(re.search(r"(?:^|[,;])\s*width\s*=\s*device-width\s*(?:[,;]|$)", viewport or "", re.I))
                zoom_blocked = bool(viewport and VIEWPORT_LOCK_RE.search(viewport))
                value = 1.0 if (vp_ok and not zoom_blocked) else (0.5 if vp_ok else 0.0)
            elif signal.get("viewport_present") is False:
                value = 0.0
            if signal.get("source_truncated") and not viewport:
                value = None
            usability = signal.get("mobile_usability")
            layout_measured = isinstance(usability, dict)
            if layout_measured and value is not None:
                no_overflow = not usability.get("horizontal_overflow")
                font_px = usability.get("body_font_px")
                font_ok = 1.0 if font_px is None or font_px >= 14 else (0.5 if font_px >= 12 else 0.0)
                tap_checked = usability.get("tap_targets_checked") or 0
                tap_small = usability.get("small_tap_targets") or 0
                tap_ok = 1.0 if not tap_checked else max(0.0, 1.0 - tap_small / tap_checked)
                layout_score = (float(no_overflow) + font_ok + tap_ok) / 3
                value = round(0.4 * value + 0.6 * layout_score, 4)
            check.evidence = {
                "viewport": viewport,
                "viewport_present": bool(viewport) if "viewport" in signal else signal.get("viewport_present"),
                "device_width_declared": bool(value and value > 0) if value is not None else None,
                "zoom_blocked": zoom_blocked,
                "actual_mobile_layout_measured": layout_measured,
                **({"mobile_usability": usability} if layout_measured else {}),
            }
            check.evidence_type = "browser_measurement" if layout_measured else "structural_proxy"
            cls._set_score(check, value)
            return

        # --- SGEO-028: HTML payload + content-to-noise ratio + render-blocking resources ---
        if cid == "SGEO-028":
            size = signal.get("html_bytes")
            text_bytes = signal.get("main_text_bytes")
            blocking = signal.get("render_blocking")
            value = None
            ratio = None
            if size is not None and not signal.get("source_truncated"):
                payload_score = 1.0 if size <= 250_000 else 0.75 if size <= 500_000 else 0.5 if size <= 1_000_000 else 0.0
                if text_bytes is not None and size > 0:
                    ratio = text_bytes / size
                    ratio_score = 1.0 if ratio >= 0.05 else 0.75 if ratio >= 0.02 else 0.5 if ratio >= 0.008 else 0.0
                else:
                    ratio_score = payload_score
                if isinstance(blocking, dict) and blocking.get("score") is not None:
                    blocking_score = float(blocking["score"]) / 100.0
                    value = round(0.4 * payload_score + 0.4 * ratio_score + 0.2 * blocking_score, 4)
                else:
                    value = round((payload_score + ratio_score) / 2, 4)
            check.evidence = {
                "html_bytes": size,
                "main_text_bytes": text_bytes,
                "text_to_html_ratio": round(ratio, 4) if ratio is not None else None,
                "source_truncated": signal.get("source_truncated"),
                "heuristic_budgets_bytes": [250_000, 500_000, 1_000_000],
                "sync_script_count": blocking.get("sync_script_count") if isinstance(blocking, dict) else None,
                "stylesheet_count": blocking.get("stylesheet_count") if isinstance(blocking, dict) else None,
                "render_blocking_score": blocking.get("score") if isinstance(blocking, dict) else None,
                "render_blocking_risk_level": blocking.get("risk_level") if isinstance(blocking, dict) else None,
                "core_web_vitals_measured": False,
            }
            check.evidence_type = "structural_proxy"
            cls._set_score(check, value)
            return

        # --- SGEO-029: Image loading policy, dimensions (CLS) & semantic filenames ---
        if cid == "SGEO-029":
            images = signal.get("image_policies")
            if signal.get("source_truncated"):
                check.evidence = {"images": images, "source_truncated": True}
                cls._set_score(check, None)
                return
            if images is None:
                return
            real_images = [img for img in images if not img.get("is_tracking_pixel")]
            if not real_images:
                check.evidence = {"images": [], "viewport_positions_measured": False, "all_images_required_lazy": False}
                cls._set_score(check, None, na=True)
                return
            per_image_scores: list[float] = []
            dims_ok_count = 0
            non_semantic_files: list[str] = []
            hero_lazy_conflicts = 0
            for img in real_images:
                valid_src = bool(img.get("src"))
                hero_lazy = img.get("loading") == "lazy" and img.get("priority") == "high"
                if hero_lazy:
                    hero_lazy_conflicts += 1
                if not valid_src or hero_lazy:
                    per_image_scores.append(0.0)
                    continue
                has_dims = bool((img.get("width") and img.get("height")) or img.get("has_aspect_ratio"))
                if has_dims:
                    dims_ok_count += 1
                if img.get("non_semantic_name") and img.get("filename"):
                    non_semantic_files.append(img["filename"])
                img_score = (7 + (2 if has_dims else 0) + (0 if img.get("non_semantic_name") else 1)) / 10
                per_image_scores.append(img_score)
            avg_score = sum(per_image_scores) / len(per_image_scores)
            below_lazy_ratio = None
            if len(real_images) >= 3:
                hero_indices = {i for i, img in enumerate(real_images) if img.get("priority") == "high"} or {0}
                below = [real_images[i] for i in range(len(real_images)) if i not in hero_indices]
                if below:
                    below_lazy_ratio = sum(img.get("loading") == "lazy" for img in below) / len(below)
                    avg_score = 0.85 * avg_score + 0.15 * below_lazy_ratio
            check.evidence = {
                "images_checked": len(real_images),
                "dimension_ratio": round(dims_ok_count / len(real_images), 4),
                "hero_lazy_conflicts": hero_lazy_conflicts,
                "below_fold_lazy_ratio": round(below_lazy_ratio, 4) if below_lazy_ratio is not None else None,
                "non_semantic_filenames": non_semantic_files[:5],
                "viewport_positions_measured": False,
                "all_images_required_lazy": False,
            }
            check.evidence_type = "structural_proxy"
            cls._set_score(check, avg_score)
            return

        # --- SGEO-030: Hreflang (HTML + HTTP Link) + reciprocity + canonical alignment ---
        if cid == "SGEO-030":
            alternates = signal.get("alternates")
            final_url = signal.get("final_url") or ""
            html_lang = (signal.get("lang") or "").strip()
            explicit_locale_path = bool(detect_explicit_locale(final_url)) if final_url else False
            recip = signal.get("hreflang_reciprocity") or {}
            canon_url = (signal.get("canonical_eval") or {}).get("canonical_url") or signal.get("canonical")
            value = None
            na = False
            if signal.get("source_truncated") and not alternates:
                value = None
            elif alternates == []:
                if explicit_locale_path:
                    value = 0.0
                else:
                    na = True
            elif alternates:
                valid_count = sum(
                    bool(re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*|x-default", a["lang"], re.I))
                    and urlparse(a["url"]).scheme in {"http", "https"}
                    for a in alternates
                )
                valid_ratio = valid_count / len(alternates)
                self_match = bool(final_url) and any(_canonical(a["url"]) == _canonical(final_url) for a in alternates if a["url"])
                lang_prefix = html_lang.split("-")[0].lower() if html_lang else ""
                lang_consistent = (not lang_prefix) or any(
                    a["lang"].lower().split("-")[0] == lang_prefix for a in alternates if a["lang"].lower() != "x-default"
                )
                has_x_default = any(a["lang"].lower() == "x-default" for a in alternates)
                canonical_aligned = not (canon_url and _canonical(canon_url) != _canonical(final_url) and self_match)
                if valid_ratio == 0:
                    value = 0.0
                else:
                    base = (
                        0.5 * valid_ratio
                        + 0.35 * (1.0 if (self_match and lang_consistent) else 0.5 if (self_match or lang_consistent) else 0.0)
                        + 0.15 * (1.0 if has_x_default else 0.0)
                    )
                    if not canonical_aligned:
                        base = max(0.0, base - 0.15)
                    if recip.get("verified") and recip.get("checked", 0) > 0:
                        recip_ratio = recip.get("reciprocal_ok", 0) / recip["checked"]
                        base = 0.75 * base + 0.25 * recip_ratio
                    value = round(base, 4)
            check.evidence = {
                "alternates": alternates[:15] if isinstance(alternates, list) else alternates,
                "multilingual_path_detected": explicit_locale_path,
                "reciprocal_links_verified": bool(recip.get("verified")),
                **({"reciprocity": recip} if recip.get("verified") else {}),
            }
            cls._set_score(check, value, na=na)
            return

    def _build_advisories(
        self,
        signals: dict[str, dict[str, Any]],
        site_context: dict[str, Any],
        target_keywords: dict[str, list[str]],
        lang: str,
    ) -> list[dict[str, Any]]:
        """Six unscored auxiliary & observation checks covering remaining Excel items."""
        advisories: list[dict[str, Any]] = []

        # 1. Analytics (GA4 / GTM / GSC verification)
        analytics_rows = [
            {"url": u, **s["analytics"]}
            for u, s in signals.items()
            if isinstance(s.get("analytics"), dict)
        ]
        ga4_any = any(r.get("ga4") for r in analytics_rows)
        gtm_any = any(r.get("gtm") for r in analytics_rows)
        gsc_any = any(r.get("gsc_verification") for r in analytics_rows)
        advisories.append({
            "key": "analytics",
            "title": self._label("GA4 / GTM 与 GSC 数据监测", "GA4 / GTM and GSC tracking", lang),
            "status": "review" if analytics_rows else "unknown",
            "note": self._label(
                f"GA4：{'已识别' if ga4_any else '未识别'}；GTM：{'已识别' if gtm_any else '未识别'}；GSC 验证标签：{'已识别' if gsc_any else '未识别'}。自然流量与转化数据需接入第一方平台补查。",
                f"GA4: {'detected' if ga4_any else 'not detected'}; GTM: {'detected' if gtm_any else 'not detected'}; GSC tag: {'detected' if gsc_any else 'not detected'}. Traffic and conversions require first-party verification.",
                lang,
            ),
            "evidence": analytics_rows[:10],
        })

        # 2. Open Graph & Twitter Card
        social_rows = []
        og_complete = 0
        tw_present = 0
        for u, s in signals.items():
            if "open_graph" not in s and "twitter_cards" not in s:
                continue
            og = s.get("open_graph") or {}
            tw = s.get("twitter_cards") or {}
            has_core_og = all(og.get(k) for k in ("og:title", "og:description", "og:image"))
            if has_core_og:
                og_complete += 1
            if tw:
                tw_present += 1
            social_rows.append({
                "url": u,
                "og_complete": has_core_og,
                "og_keys": sorted(og.keys())[:8],
                "og_locale": og.get("og:locale"),
                "twitter_keys": sorted(tw.keys())[:6],
            })
        advisories.append({
            "key": "social_meta",
            "title": self._label("Open Graph 与 Twitter Card 社交标签", "Open Graph and Twitter Cards", lang),
            "status": "review" if social_rows else "unknown",
            "note": self._label(
                f"{og_complete}/{len(social_rows)} 个采样页具备完整 OG（title/description/image），{tw_present}/{len(social_rows)} 个含 Twitter Card。",
                f"{og_complete}/{len(social_rows)} sampled pages have core OG tags (title/description/image); {tw_present}/{len(social_rows)} include Twitter Cards.",
                lang,
            ) if social_rows else self._label("未采集到社交标签证据。", "No social metadata evidence collected.", lang),
            "evidence": social_rows[:10],
        })

        # 3. Core Web Vitals (PSI / CrUX field data, unscored observation)
        cwv_rows = []
        for u, s in signals.items():
            for strategy, field in (("mobile", "psi_mobile"), ("desktop", "psi_desktop")):
                obs = s.get(field)
                if isinstance(obs, tuple) and len(obs) == 2:
                    val, details = obs
                    cwv_rows.append({"url": u, "strategy": strategy, "score": val, **(details or {})})
        measured_cwv = [r for r in cwv_rows if r.get("score") is not None]
        advisories.append({
            "key": "cwv",
            "title": self._label("核心网页指标（Core Web Vitals · 字段观测）", "Core Web Vitals (CrUX / PSI observation)", lang),
            "status": "review" if measured_cwv else "unknown",
            "note": self._label(
                f"已获取 {len(measured_cwv)} 条 URL 级 CrUX P75（LCP/INP/CLS）观测记录；作为辅助观测不计入 SGEO 主分。"
                if measured_cwv
                else "未启用 PSI 或目标 URL 暂无 CrUX 真实字段样本，标为待补查（不计入 SGEO 主分，不阻塞就绪状态）。",
                f"Collected {len(measured_cwv)} URL-level CrUX P75 (LCP/INP/CLS) observations (unscored)."
                if measured_cwv
                else "PSI disabled or no URL-level CrUX field sample available; marked for verification without blocking SGEO readiness.",
                lang,
            ),
            "evidence": cwv_rows[:10],
        })

        # 4. Target keyword relevance & repetition risk
        kw_rows = []
        repetition_hits = []
        for u, s in signals.items():
            text_cf = (s.get("main_text") or "").casefold()
            title_cf = (s.get("title") or "").casefold()
            h1_cf = (s.get("h1") or "").casefold()
            final_url = s.get("final_url") or u
            terms = (
                target_keywords.get(u)
                or target_keywords.get(final_url)
                or target_keywords.get(urlparse(final_url).path)
                or []
            )
            words = WORDS.findall(text_cf)[:16000]
            frequent: list[str] = []
            for term in terms:
                query = str(term).strip().casefold()
                if not query:
                    continue
                pattern = re.escape(query) if re.search(r"[\u3400-\u9fff]", query) else r"(?<!\w)" + re.escape(query) + r"(?!\w)"
                cnt = len(re.findall(pattern, text_cf))
                kw_rows.append({
                    "url": final_url,
                    "term": term,
                    "in_title": bool(re.search(pattern, title_cf)),
                    "in_h1": bool(re.search(pattern, h1_cf)),
                    "body_count": cnt,
                })
                if cnt >= 4 and words and cnt * max(1, len(WORDS.findall(query))) >= 0.08 * len(words):
                    frequent.append(str(term))
            if s.get("repeated_phrase") or frequent:
                repetition_hits.append({
                    "url": final_url,
                    "repeated_phrase": s.get("repeated_phrase"),
                    "frequent_targets": frequent,
                })
        advisories.append({
            "key": "keywords_and_repetition",
            "title": self._label("关键词相关性与重复词风险", "Target keyword alignment and repetition risk", lang),
            "status": "review" if (kw_rows or repetition_hits) else ("needs_input" if not target_keywords else "review"),
            "note": self._label(
                f"已核对 {len(kw_rows)} 组目标词命中，检出 {len(repetition_hits)} 个页面存在重复词风险线索。"
                if target_keywords
                else f"未传入 target_keywords（按需传入可核对关键词覆盖）；已检出 {len(repetition_hits)} 个重复词风险线索。",
                f"Checked {len(kw_rows)} page/keyword pairs; {len(repetition_hits)} pages show repetition signals."
                if target_keywords
                else f"No target_keywords supplied; {len(repetition_hits)} pages show phrase-repetition signals.",
                lang,
            ),
            "evidence": (kw_rows + repetition_hits)[:15],
        })

        # 5. External entity (Wikipedia/Wikidata) & third-party brand profiles
        profile_rows: list[dict[str, str]] = []
        seen_profiles: set[str] = set()
        for s in signals.values():
            for row in s.get("external_profiles") or []:
                prof = row.get("profile") or ""
                if prof and prof not in seen_profiles:
                    seen_profiles.add(prof)
                    profile_rows.append(row)
        for link in site_context.get("discovery_same_as") or []:
            is_prof, prof_host = _external_profile_host(link)
            if is_prof and link not in seen_profiles:
                seen_profiles.add(link)
                profile_rows.append({"url": "schema:sameAs", "profile": link, "host": prof_host or "", "source": "sameAs"})
        wiki_count = sum(1 for r in profile_rows if r.get("host") in WIKI_HOSTS)
        advisories.append({
            "key": "external_entities_and_profiles",
            "title": self._label("外部实体（百科/Wikidata）与第三方平台存在", "External entities (Wiki) and third-party brand profiles", lang),
            "status": "review" if profile_rows else "unknown",
            "note": self._label(
                f"发现 {len(profile_rows)} 个第三方平台/权威主页线索（其中 Wikipedia/Wikidata {wiki_count} 个）；知识面板与平台归属需人工及站外核验。",
                f"Found {len(profile_rows)} third-party profile/authority links ({wiki_count} Wikipedia/Wikidata); verify ownership and knowledge panels externally.",
                lang,
            ),
            "evidence": profile_rows[:15],
        })

        # 6. Mobile/desktop parity & external link rel (sponsored/ugc/nofollow)
        rel_summary = Counter()
        overlay_alerts = []
        for u, s in signals.items():
            rels = s.get("external_link_rels") or {}
            for k in ("external_total", "sponsored", "ugc", "nofollow"):
                rel_summary[k] += int(rels.get(k) or 0)
            ov = s.get("mobile_overlay")
            if isinstance(ov, dict) and ov.get("samples") and ov.get("peak_ratio", 0) > 0.3:
                overlay_alerts.append({"url": u, "peak_ratio": ov.get("peak_ratio")})
        advisories.append({
            "key": "mobile_parity_and_link_rel",
            "title": self._label("移动端双端一致性、首屏弹窗与外链属性（sponsored/ugc）", "Mobile-desktop parity, overlays and external link rels", lang),
            "status": "review" if (rel_summary["external_total"] or overlay_alerts) else "unknown",
            "note": self._label(
                f"采样外链共 {rel_summary['external_total']} 条（sponsored: {rel_summary['sponsored']}、ugc: {rel_summary['ugc']}、nofollow: {rel_summary['nofollow']}）；检出首屏大遮罩 {len(overlay_alerts)} 页；移动端与桌面端正文/Schema 一致性建议双 UA 复核。",
                f"Observed {rel_summary['external_total']} external links (sponsored: {rel_summary['sponsored']}, ugc: {rel_summary['ugc']}, nofollow: {rel_summary['nofollow']}); {len(overlay_alerts)} large mobile overlays; verify mobile-vs-desktop parity separately.",
                lang,
            ),
            "evidence": [{"external_link_rels": dict(rel_summary), "large_mobile_overlays": overlay_alerts[:5]}],
        })
        return advisories

    def summarize(self, result, *, feedback_lang="en", **_):
        summary = super().summarize(result, feedback_lang=feedback_lang)
        summary.pop("geo_score", None)
        summary.pop("composite_geo_score", None)
        summary.pop("seo_score", None)
        summary.update(
            sgeo_score=result.score, overall_score=result.score, combined_score=result.score,
            score_name=result.score_name, score_policy="Unified SGEO checks; each observation scored once.",
            summary=self._label(
                f"SGEO 就绪度：{result.score if result.score is not None else '待核验'}/100；{len(result.issues)} 项待优化，{result.coverage.get('blocked_pages', 0)} 个阻断页面。",
                f"SGEO readiness: {result.score if result.score is not None else 'unverified'}/100; {len(result.issues)} improvements and {result.coverage.get('blocked_pages', 0)} blocked pages.",
                feedback_lang,
            ),
        )
        return summary

    def upgrade_legacy_payload(self, payload, *, feedback_lang="en"):
        """Derive a view of old combined reports without rewriting saved scores."""
        if payload.get("sgeo") or not payload.get("geo") or not payload.get("seo"):
            return payload
        # Only preserve positive measurements from successful saved fetches.
        signals = {
            page["url"]: page for page in payload["seo"].get("sampled_pages", [])
            if page.get("url") and 200 <= (page.get("status_code") or 0) < 300
        }
        result = self.build(payload["geo"], signals=signals, feedback_lang=feedback_lang)
        result.processing_notes.append(self._label(
            "此报告由历史页面证据重新归并；未保存的新增检查保持待核验，重新诊断可补齐。",
            "This report is regrouped from saved page evidence. New checks without saved measurements remain unverified; rerun the audit to collect them.",
            feedback_lang,
        ))
        return {
            **payload,
            "sgeo": result.model_dump(mode="json"),
            "summary": self.summarize(result, feedback_lang=feedback_lang),
            "page_diagnostics": [page.model_dump(mode="json") for page in result.pages],
        }
