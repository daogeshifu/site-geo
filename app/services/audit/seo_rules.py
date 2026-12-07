"""Global point allocations used by the SEO evaluator and its public rule cards."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    key: str
    points: int
    title: str
    english: str
    description: str


DIMENSION_NAMES = {
    "technical": "技术 SEO", "content_quality": "内容质量", "on_page": "页面 SEO",
    "schema": "结构化数据", "performance": "性能体验", "ai_search": "AI 搜索支持",
}
RULES = {
    "technical": (
        Rule("http", 3, "HTTP 状态码与重定向", "HTTP status and redirects", "HTTP 200 状态码，软 404 识别，重定向链（≤1 跳）"),
        Rule("robots", 3, "robots.txt 与爬虫放行", "robots.txt and crawl access", "robots.txt 可访问，XML Sitemap 声明，Googlebot 放行，CSS/JS 渲染资源误封检查"),
        Rule("index", 3, "Noindex 与索引指令", "Noindex directives", "Meta Robots，X-Robots-Tag，核心页 Noindex 误伤排查，功能页排除"),
        Rule("canonical", 3, "Canonical 规范链接", "Canonical tags", "自引用 Canonical，HTTP Link 规范头，目标 200/可索引，跨页正文等价校验"),
        Rule("sitemap", 3, "XML Sitemap 质量", "XML sitemap quality", "有效 XML，全 HTTPS 与无脏参数，抽查 URL 200/可索引/自引用规范"),
        Rule("render", 3, "异步加载与渲染一致", "JS rendering parity", "SSR/CSR 识别，原始 HTML 与渲染 DOM 一致（TDK、Canonical、Noindex、JSON-LD、正文、内链）"),
        Rule("hreflang", 2, "Hreflang 国际化与回指", "Hreflang alternates", "语言地区代码，自引用与互返校验，目标 200/HTML Lang 一致，单语 N/A"),
        Rule("transport", 2, "HTTPS 与主域统一", "HTTPS and preferred host", "HTTP 301 跳转 HTTPS，WWW/非 WWW 301 统一首选域，混合内容检测"),
        Rule("mobile", 2, "移动端适配", "Mobile usability", "Viewport 声明，移动端横向滚动溢出，正文字号与触控目标实测"),
        Rule("lang", 1, "HTML Lang 标签", "HTML lang attribute", "HTML lang 声明，BCP47 语言代码合法，与 Hreflang/OG Locale 一致"),
    ),
    "content_quality": (
        Rule("unique", 5, "跨页重复正文", "Duplicate body copy", "同语言同模板去重，不同规范 URL 重复/近似正文比对"),
        Rule("depth", 4, "模板内容充实度", "Template content depth", "薄内容排查，文章/服务页正文深度，产品页规格表与参数列表"),
        Rule("editorial", 4, "内容结构与覆盖", "Content structure and coverage", "小标题层级，内容分块与信息密度，FAQ、引用与摘要结构"),
        Rule("experience", 3, "Experience（一手经验）", "Experience", "案例研究页，量化数据与成果，服务介绍与主体信息"),
        Rule("expertise", 3, "Expertise（专业度）", "Expertise", "服务/文章主题深度，首句直答，标题结构与信息密度"),
        Rule("authority", 3, "Authoritativeness（权威性）", "Authoritativeness", "Who 作者署名，奖项认证，sameAs 实体关联，参考来源"),
        Rule("trust", 3, "Trustworthiness（可信度）", "Trustworthiness", "联系方式与主体信息，发布/更新日期，作者署名，文内引用"),
    ),
    "on_page": (
        Rule("title", 4, "Title 页面标题", "Page title", "Title 完整性，同语言跨规范页唯一性校验"),
        Rule("description", 4, "Meta Description", "Meta description", "Meta Description 完整性，同语言跨规范页去重校验"),
        Rule("h1", 4, "H 标签与层级", "Heading hierarchy", "唯一非空 H1，H1–H6 层级无跳级，无空标题标签"),
        Rule("links", 4, "内链结构与 Anchor Text", "Internal links and anchors", "描述性锚文本语义，站内坏链检测，站内误加 Nofollow 排查"),
        Rule("alt", 4, "图片 Alt 标签", "Image alt text", "内容图片非空 Alt 覆盖率，链接图片 Alt 核验，装饰图排除"),
    ),
    "schema": (
        Rule("schema_base", 3, "基础结构化数据", "Base structured data", "JSON-LD / Microdata / RDFa 探测，Organization 与 WebSite 声明"),
        Rule("schema_type", 3, "业务模板 Schema", "Template schema types", "按页面模板适用核验 Service、Article、Product、FAQPage、DefinedTerm"),
        Rule("schema_entity", 2, "实体与关系标记", "Entity and graph markup", "sameAs、稳定 @id、实体关系、BreadcrumbList、datePublished/dateModified"),
        Rule("alignment", 2, "Schema 与正文一致", "Schema-body alignment", "结构化数据字段与页面可见正文一致性校验"),
    ),
    "performance": (
        Rule("latency", 2, "服务器响应耗时", "Server response time", "采样页 HTML 响应耗时分档（≤300ms / 800ms / 1500ms）"),
        Rule("blocking", 2, "渲染阻塞资源", "Render-blocking resources", "首屏同步脚本与外部样式表阻塞风险评估"),
        Rule("image_load", 1, "图片加载与尺寸", "Image loading and sizing", "非首屏图片懒加载，首屏防误加 lazy，图片宽高尺寸预留"),
        Rule("size", 1, "HTML 页面体量", "HTML payload size", "采样页 HTML 字符体积控制（≤250,000 字符）"),
        Rule("cwv_mobile", 2, "移动端核心页面指标", "Mobile Core Web Vitals", "Google PSI API 移动端 URL 级 CrUX P75（LCP、INP、CLS），拒 Origin 回退"),
        Rule("cwv_desktop", 2, "桌面端核心页面指标", "Desktop Core Web Vitals", "Google PSI API 桌面端 URL 级 CrUX P75（LCP、INP、CLS），无数据标待核验"),
    ),
    "ai_search": (
        Rule("ai_fetch", 2, "AI 爬虫矩阵与索引限制", "AI crawlers and directives", "AI 搜索爬虫放行，训练爬虫分列矩阵，NoAI / Nosnippet / Content-Signal 限制"),
        Rule("answer", 2, "答案块与首句直答", "Answer-first blocks", "中英文首段直答，定义块，Q&A 问答标题与 TL;DR 摘要覆盖"),
        Rule("citations", 2, "统计信息与来源引用", "Citations and sources", "文内引用标注，参考来源区块，可追溯出处信号"),
        Rule("passages", 2, "内容自包含与段落结构", "Self-contained passages", "叙事页段落篇幅，句首模糊指代初筛，术语语义人工复核"),
        Rule("brand", 2, "品牌主体与实体信息", "Brand entity signals", "品牌名称识别，关于我们与联系信息主体定位"),
    ),
}
WEIGHT_PERCENT = {key: sum(rule.points for rule in rules) for key, rules in RULES.items()}
RULE_COUNT = sum(len(rules) for rules in RULES.values())

ADVISORIES = (
    Rule("keywords", 0, "关键词相关性", "Target keyword alignment", "按 URL 核对目标词在 Title、H1 与正文命中，人工复核搜索意图"),
    Rule("stuffing", 0, "关键词统计与自然使用", "Keyword repetition risk", "连续重复词组与目标词高频堆砌风险信号，不作排名目标"),
    Rule("overlay", 0, "弹窗问题", "Mobile overlays", "手机视口实测首屏前 3 秒大面积遮罩（>30%）与关闭控件尺寸"),
    Rule("profiles", 0, "第三方平台存在", "External brand profiles", "提取页面链接与 sameAs 主页线索（LinkedIn、Crunchbase、Wikidata 等）"),
    Rule("llms", 0, "llms.txt", "llms.txt", "llms.txt 可选互操作文件发现与 HTTP 状态记录，缺失不扣分"),
)
