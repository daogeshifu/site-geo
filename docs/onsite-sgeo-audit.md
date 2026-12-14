# SGEO 统一诊断规则（onsite-sgeo-v3）

`site_geo_audit` 沿用原任务标识，产品名称为“网站 SGEO 诊断”。评分版本升级至 `onsite-sgeo-v3`，与 `onsite-geo-v3` 统一采用四阶段 × 六维架构并共享升级后的底层检测能力，同时全面融合站内 SEO 深度校验与 6 项不计分辅助复核。不再并列输出两套报告，也不对 SEO、GEO 总分或维度分做平均。

## 四阶段 × 六维与检查归属（31 项唯一检查 · 100 分）

与 `onsite-geo-v3` 统一采用「可获取（35%）、可理解（30%）、可引用（20%）、可推荐（15%）」四大阶段与六个诊断维度：

| 维度 | 权重 | 唯一检查 |
|---|---:|---|
| 可获取：技术SEO | 20% | SGEO-001 HTTP/HTTPS/主域/重定向/混合内容(4)；002 Robots.txt/AI检索爬虫/渲染资源(4)；003 CDN/WAF与AI爬虫探针(4)；025 TTFB与HTML耗时(3)；027 移动适配与缩放/可选布局实测(2)；028 HTML体量/信噪比/渲染阻塞资源(2)；029 图片加载/尺寸防CLS/文件名(1) |
| 可获取：索引与站内架构 | 15% | SGEO-005 语义导航内链/坏链/Nofollow/孤儿页(3)；006 XML Sitemap质量与目标页可用性(3)；007 Canonical/目标可达/正文等价(3)；008 索引与摘要指令(3)；024 llms.txt与Markdown直出(2)；026 URL静态化与语义规范(1) |
| 可理解：渲染与内容提取 | 18% | SGEO-009 初始HTML直出与反CSR空壳(7)；010 语义表格与关键载体(4)；031 内容图片与链接图片Alt(3)；011 原始与渲染DOM一致性含TDK/Schema(4) |
| 可理解：结构化数据与TDK | 12% | SGEO-021 TDK去重与BCP47语言一致性(4)；022 实体命名/@id/sameAs/BreadcrumbList(2)；023 适用Schema.org兼容Microdata及正文对齐(4)；030 多语言hreflang含HTTP Link与互返(2) |
| 可引用：内容SEO与答案适配 | 20% | SGEO-012 单H1/空标题与主题对应(3)；013 首段结论/定义块/问答摘要(4)；014 标题层级/段落自包含/长文TOC(4)；015 模板内容深度与页面任务(4)；032 跨页重复正文去重(3)；016 具象量化与单页低冗余(2) |
| 可推荐：E-E-A-T与时效 | 15% | SGEO-017 官方主体/作者简介/合规信任页(4)；018 关键主张出处与方法论(5)；019 机器可读日期/版本/报价(4)；020 跨页实体与事实一致性(2) |

共 31 项唯一计分检查、满分 100 分（原 `SGEO-004` 多时段抓取稳定性移入持续观测层）；另含 6 项不计分辅助复核/观测（`result.sgeo.advisories`：GA4/GSC、Open Graph/Twitter Card、Core Web Vitals 观测、关键词相关性与重复词风险、外部百科与第三方品牌主页、移动端双端一致性与外链 `sponsored`/`ugc`）。标题、内链、Schema、图片替代文本等重叠检查各自只有一个计分归属。

规则定义以 `app/services/audit/sgeo.py` 的 `DIMENSIONS`、`RULES` 为准。`GET /api/v1/rules/sgeo` 和在线 `/api-doc#sgeo-scoring` 使用同一份目录，分别提供机器可读的规则和逐项解释。

## 计分与证据

每页独立检测。页面类型等权，同类型页面等权，失败页面保留在样本中。聚合每条检查时，仅在适用页面间归一；待核验页面仍进入证据覆盖率的分母。

- 维度分 = 已获积分 ÷ 已测积分 × 100。
- SGEO 暂定总分 = Σ（已测维度分 × 维度权重）÷ 已测维度权重之和。
- 证据覆盖率按适用维度权重加权；分数下界将未知项按 0 分、上界按满分处理。
- 不适用项从该维度的适用积分中排除；整个维度不适用时才从适用权重中排除。
- HTTP 失败、软 404、WAF/AI 爬虫拦截、robots/Content-Signal 阻止、noindex 或 CSR 空壳无核心正文等阻断独立保留。即使测得较高暂定分，状态仍为 `blocked`。
- 未测渲染保持 `unknown`；`SGEO-020` 在 ≥2 个含可比结构化实体的采样页间自动初筛冲突，单页或无结构化实体时记为 `na`。

HTML 获取耗时使用 800/1500/3000/5000ms 分档；HTML 体量与信噪比使用 250KB/500KB/1MB 启发式预算及正文占比，不冒充 Core Web Vitals。移动端检查 viewport 声明与缩放限制。有浏览器测量证据时，同时评估横向溢出、字号和触控目标。图片检查资源可发现性、宽高预留、文件名与高优先级主图的懒加载冲突。单语且无多语言路径的站点自动判 `na`。多语言站点校验语法、自引用、`x-default` 与 `html lang` 一致性。抽样核验回链后，`reciprocal_links_verified` 标记本次是否完成互返核验。

`llms.txt` 与 Markdown 直出占 2 分。SGEO-001 检查混合内容，并在具有足够响应头证据的 HTTPS 页面上检查核心安全头是否全部缺失。分析代码、社交卡片、纯训练授权、站外权威和平台推测不计分。

SGEO是站内搜索与生成式检索就绪度，不代表实际收录、排名、真实爬虫访问或AI引用概率。语义规则是结构代理；AI配置不改变分值。

## 任务与结果

独立 SGEO 任务的流程为 `discovery → sgeo → observation → summary`。服务端采集一批页面证据，复用 GEO 基础检查并补充搜索信号。默认跳过独立 SEO 评分及 Semrush 请求。

若同一批样本还需要独立 SEO 和 GEO 报告，提交 `task_type=site_geo_audit`、`audit_scope=site`、`mode=standard`、`include_all=true`。相应的两份报告保存在 `result.companion_reports.seo` 和 `result.companion_reports.geo`，与 SGEO 主报告共享 `snapshot_id`。

新站点任务有以下结果字段。

- `result.audit_report` 为统一展示对象。按 `schema_version` 解析结构，用 `scoring_version` 与 `rules_hash` 核对本次评分版本及目录指纹。按服务端顺序展示 `issues`，保留 `checks` 和 `advisories`。
- `result.sgeo.score`：统一总分；`scoring_version`、`status`、`provisional`、`score_range` 一并读取。
- `result.sgeo.dimensions`：唯一的六维评估，计分项编号覆盖 `SGEO-001` 至 `SGEO-032`，其中 `SGEO-004` 已转为持续观测。
- `result.sgeo.pages`、`blockers`、`coverage`：逐页证据、阻断和覆盖率。
- `summary.sgeo_score`：统一摘要分数；`overall_score`、`combined_score`为同一分数的兼容别名。
- `result.observation`：独立观测，不计分。

新 SGEO 任务的原生结果仍为 `result.sgeo`。即使开启 `include_all`，也应从 `companion_reports` 读取独立报告，避免依赖旧组合任务的 `result.seo`、`result.geo` 或 `seo_summary` 字段。

## 展示与历史兼容

沿用GEO报告的概览、问题表、完整清单、六维卡片和逐页证据样式。只显示一个总分、一张雷达图、一组六维卡片和一份行动清单；按维度和优先级筛选，保留影响、修复与验收条件。Markdown导出使用相同的统一模型。

新SGEO缓存包含SGEO版本、基础观察规则版本和渲染开关，与旧组合结果隔离。已有双分结果通过保存的页面检查和成功抓取快照重新归并为SGEO视图；未保存的新测量保持待核验。该过程不请求网络、不改写存储的旧评分。原分与新SGEO分不能直接横比，补齐新增检查需重新诊断。

独立SEO和GEO继续保留原规则与评分含义。共同基础能力的设计参考[Google对AI搜索功能的说明](https://developers.google.com/search/docs/appearance/ai-features)，具体分值和权重为本产品的诊断设计。
