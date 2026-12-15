# GEO Audit Service

官网和 WorkBuddy 可以直接调用同一个 FastAPI 服务。服务端负责采样、计分、证据归并和问题排序。接入方按任务返回的报告展示或导出结果。

## 任务与评分

站点任务请显式传入 `task_type`。演示页默认选中 GEO，API 省略该字段时默认执行 SEO。

| 类型 | task_type | 当前评分版本 | 计分项 | 原分数字段 |
|---|---|---|---:|---|
| SEO | `site_seo_audit` | `seo-audit-v3` | 37 | `result.seo.overall_score` |
| GEO | `site_geo_only_audit` | `onsite-geo-v3` | 27 | `result.geo.score` |
| SGEO | `site_geo_audit` | `onsite-sgeo-v3` | 31 | `result.sgeo.score` |

三类站点任务都按六个维度打分，满分均为 100 分。复测应对照同种诊断、评分版本、规则目录指纹和采样条件。单篇内容审计 `site_content_audit` 与单页检查 `audit_scope=page` 各自使用独立结果。

- SEO 有 37 项计分规则、26 项覆盖清单和 5 项不计分辅助复核。覆盖清单按检查主题组织证据，例如内容深度同时关联模板充实度和跨页重复正文。
- GEO 评估站内内容能否被获取、理解、引用和推荐。实际收录、AI 引用与流量需要单独观测。
- SGEO 从页面证据直接计分，重合检查只计一次，另含 6 项不计分辅助复核。SEO 或 GEO 总分都不参与 SGEO 的计算。

站点 SEO 可通过 `target_keywords` 为采样页面提供目标词，如 `{"/product/a": ["solar battery"]}`。目标词和移动弹窗等证据用于复核。启用 `ALLOW_PLAYWRIGHT` 可获得渲染对照与移动弹窗证据。设置 `SEO_PSI_ENABLED=true` 或提供 `PAGESPEED_API_KEY` 可读取 PSI 的移动、桌面 URL 级 CrUX 数据。未采集或未返回的数据记为待核验。

## 站内GEO：六维100分（onsite-geo-v3）

| 维度 | 权重 |
|---|---:|
| 可获取：访问与抓取可达性 | 20% |
| 可获取：页面发现与可索引性 | 15% |
| 可理解：正文读取与信息提取 | 18% |
| 可理解：元数据与实体语义 | 12% |
| 可引用：内容价值与答案适配 | 20% |
| 可推荐：站内可信度与时效性 | 15% |

- 保留「可获取、可理解、可引用、可推荐」四大阶段 × 六项诊断骨架，升级为 27 项唯一规则：新增 AI 爬虫 UA 的 WAF 放行探针、国际+中文站国内检索爬虫矩阵、`Content-Signal`/`Google-Extended` 解析提示、反 CSR 空壳识别、Sitemap 质量、`llms-full.txt`/Markdown 直出、标准语义表格、HTML 信噪比（`GEO-027`）、Schema.org + `sameAs` 实体关联提级、多语言 `hreflang`（`GEO-028`，单语站自动 `na`）及跨页结构化事实初筛。
- 原 `GEO-004`（多时段稳定性）移入持续观测层；不设统一字数/FAQ要求，不按非标准 Schema 数量累计；未测渲染保持未知。
- 外链、OG/Twitter、一般安全头、纯训练授权和平台推测不计入新版GEO；实际索引、AI引用和流量独立观测。
- [完整计分、证据和字段说明](docs/onsite-geo-audit.md)；在线 `/api-doc` 为接入说明。
- 历史 `/api/v1/audit/full` 和五个模块端点仍为 `geo-audit-v3`，不代表新版评分。旧版字段见历史数据字典。

## 诊断结果展示

新站点任务统一从 `data.result.audit_report` 读取报告。报告结构版本 `schema_version` 当前为 `1.0`，与评分版本 `scoring_version`、WorkBuddy 安装包版本分别管理。

| 字段 | 读取方式 |
|---|---|
| `kind`、`scoring_version`、`rules_hash` | 记录诊断类型、评分版本和本次规则目录的 SHA-256 指纹 |
| `snapshot_id`、`sampled_pages`、`pages` | 记录采样批次、实际样本数和页面摘要 |
| `score`、`status`、`provisional` | 展示引擎分数、诊断状态和是否暂定。无分数时保留 `null` |
| `score_range`、`evidence_coverage` | 分数区间格式为 `[下界, 上界]`，证据覆盖率范围为 0–1 |
| `dimensions`、`checks` | 按服务端维度顺序、权重与计分明细展示。避免用舍入后的维度分重新计算总分 |
| `issues`、`advisories` | 保留整改问题顺序、优先级与关联证据，单列不计分的辅助复核 |

- 问题清单支持关键词、维度和优先级筛选，保留检测证据、影响、修复建议和验收条件；问题可定位到受影响页面。
- 完整覆盖清单以桌面每行三项展示编号、事项和状态，小屏依次切换两列/一列；区分通过、待整改、部分满足、待核验和不适用。部分页面通过、其他页面未知时，仍列入待核验队列。
- 平台区域展示采样路径的检索爬虫规则，不生成平台曝光分或引用概率；Google 搜索的共用规则与 Gemini 未采集数据分别说明。
- 逐页证据、站点快照、维度权重与计分说明可展开查看，支持窄屏和键盘操作。Markdown 导出同步包含 GEO 完整检查表、待核验队列、平台规则与逐项建议。

原 `/api/v1` 任务路径与各类型结果字段保留。历史任务缺少 `audit_report` 时，按已保存的原始版本字段读取。历史组合结果按保存的页面证据重新归并展示和导出，未保存的新检查保持待核验，不改写历史存储分数。[SGEO计分、归并与兼容说明](docs/onsite-sgeo-audit.md)。

验证：`.venv/bin/python -m pytest -q`、`node --test tests/*report.test.mjs`。

## 抓取与渲染

抓取限制在精确host和语言路径；默认站点任务最多采样8页，Full Audit按max_pages扩展。
源码证据最多2MB并标记截断，SGEO的一套规则复用同一批抓取证据。
GEO直接检查正文、表格、代码等内容，不靠HTML体积或字数推断SSR。

可选渲染复用现有Chromium检测：

```bash
.venv/bin/playwright install chromium
ALLOW_PLAYWRIGHT=true ./start.sh
```

未启用或无法完成时，对应规则为待核验。当前模拟不来自真实搜索/AI爬虫IP，不模拟当地网络位置。

审计首页和 API 文档共用顶部导航。站点审计（`/`）和 API 文档（`/api-doc`）使用当前服务，[站点爬取](http://101.33.118.104:8765/) 和 [爬虫模拟](http://101.33.118.104:8765/crawler-test) 直达 Site Spider。

旧地址 `/crawler-test`、`/google-crawler-test` 和 `/crawler-test/{platform_id}` 返回 302 跳转，仅保留 `url` 和 `agent` 两个预填参数。

8023 不再提供多平台模拟 API。仅保留需要认证的 `POST /api/v1/google-crawler/test`，供 IDTCPack 的旧版 Google 检测工具使用。站点诊断仍在 8023 内采集抓取和渲染证据。

## 技术栈

- Python 3.10+
- FastAPI
- Pydantic
- Async task pipeline
- Optional OpenRouter LLM enhancement
- Optional Semrush backlink enrichment

---

## 运行方式

### 本地运行

```bash
python -m venv .venv     //启用配置文件
.venv\\Scripts\\activate  //启用虚拟环境
pip install -r requirements.txt  //安装相关依赖
uvicorn app.main:app --reload --port 8023  //指定端口启动脚本

然后浏览器打开  http://127.0.0.1:8023 就可以访问了
```

访问：

```text
http://127.0.0.1:8023
```

### Docker

推荐使用 Compose。服务器首次部署和以后更新均执行：

```bash
chmod +x deploy.sh
./deploy.sh
```

`deploy.sh` 会依次拉取最新代码、重建镜像、重建容器并等待健康检查。
容器参数统一维护在 `compose.yaml` 中；Google Render 的 Playwright 开关由
Compose 强制启用，镜像构建时会安装 Chromium。脚本优先使用新版
`docker compose`；仅有已停止维护的旧版 `docker-compose` v1 或未安装
Compose 时，会自动使用纯 Docker 命令。

如果镜像构建在 `playwright install --with-deps chromium` 前报
`playwright/driver/node: ... libatomic.so.1: cannot open shared object file`，
需要在 **Dockerfile 内、运行 Playwright 之前**安装 `libatomic1`。当前 Dockerfile
已包含此步骤；只在宿主机安装该包不能补齐镜像内的依赖。

若旧容器报 `docker-<容器ID>.scope was already loaded or has a fragment file`，
先检查 `docker inspect --format '{{json .State}}' geo-audit-service`。
确认容器已退出且 `stop/reset-failed` 无效后，可在镜像构建成功后只重建该服务，
让新容器使用新的 ID；不要为此重启整个 Docker 服务。
重建前确认 `.env`、`/app/.data` 的实际挂载和备份，保留 Token 与调用日志。

```bash
COMPOSE_BAKE=false docker compose -p site-geo -f compose.yaml build geo-audit-service &&
docker compose -p site-geo -f compose.yaml up -d --no-deps --no-build --force-recreate geo-audit-service
```

这里显式指定 `site-geo`，与部署脚本使用同一个 Compose 项目。构建失败时不会执行
后面的容器重建；`COMPOSE_BAKE=false` 可用于服务器未安装 buildx 的情况。

常用维护命令：

```bash
docker compose ps
docker compose logs -f --tail 100 geo-audit-service
docker compose restart geo-audit-service
docker compose down
```

---

## 环境变量

### 基础

```env
APP_ENV=development
APP_DEBUG=true
HOST=0.0.0.0
PORT=8023
LOG_LEVEL=INFO
REQUEST_TIMEOUT_SECONDS=15
REQUEST_RETRIES=3
MAX_SITEMAP_URLS=50
MAX_SITEMAP_INDEXES=10
CACHE_TTL_DAYS=7
CACHE_DIR=.cache/audits
MYSQL_ENABLED=false
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_DATABASE=site_geo_audit
MYSQL_USER=site_geo_audit
MYSQL_PASSWORD=
MYSQL_CONNECT_TIMEOUT_SECONDS=5
MYSQL_READ_TIMEOUT_SECONDS=15
MYSQL_WRITE_TIMEOUT_SECONDS=15
MYSQL_POOL_SIZE=5
MYSQL_POOL_MAX_OVERFLOW=10
MYSQL_POOL_TIMEOUT_SECONDS=10
MYSQL_POOL_RECYCLE_SECONDS=1800
MYSQL_POOL_PRE_PING=true
MYSQL_RECOVERY_PROBE_INTERVAL_SECONDS=1
MYSQL_STORE_RAW_HTML=false
MYSQL_STORE_PARSED_CONTENT=true
DISCOVERY_FETCH_CONCURRENCY=8
DEFAULT_USER_AGENT=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36
ALLOW_PLAYWRIGHT=false
GOOGLE_RENDER_TIMEOUT_SECONDS=25
GOOGLE_RENDER_NETWORK_IDLE_SECONDS=5
ALLOW_BENCHMARK_PROXY_IPS=false
```

### AI 增强

```env
LLM_REQUEST_TIMEOUT_SECONDS=30
DEFAULT_OPENROUTER_MODEL=openai/gpt-5.6-sol
OPENROUTER_API_KEY=
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_SITE_URL=http://127.0.0.1:8023
OPENROUTER_APP_NAME=geo-audit-service
```

### Semrush

```env
SEMRUSH_ENABLED=true
SEMRUSH_API_KEY=
SEMRUSH_BASE_URL=https://api.semrush.com/
SEMRUSH_TARGET_TYPE=root_domain
```

### MySQL 站点资产库

启用后，系统会将站点主记录、URL 清单、页面快照、站点知识图谱投影和任务记录写入 MySQL：

- `geo_sites`
- `geo_urls`
- `geo_page_snapshots`
- `geo_graph_entities`
- `geo_graph_edges`
- `geo_graph_evidence`
- `geo_site_graph_snapshots`
- `geo_audit_tasks`

初始化表结构：

```bash
PYTHONPATH=. .venv/bin/python scripts/init_mysql_schema.py
```

建表 SQL 位于：

- `sql/mysql/001_geo_asset_schema.sql`

启用后，`discovery` 会优先复用 MySQL 中的站点资产；传入 `force_refresh=true` 时会清空该站点的页面快照并重新抓取。

当前 MySQL 基础设施包含：

- 连接池复用：`MYSQL_POOL_SIZE` + `MYSQL_POOL_MAX_OVERFLOW`
- 借出前探活：`MYSQL_POOL_PRE_PING=true`
- 长连接回收：`MYSQL_POOL_RECYCLE_SECONDS`
- 短暂故障后的自动恢复尝试：`MYSQL_RECOVERY_PROBE_INTERVAL_SECONDS`
- 操作级重试：`MYSQL_RETRY_ATTEMPTS` + `MYSQL_RETRY_BACKOFF_MS`

异步任务创建时还支持：

- `build_knowledge_graph`: 是否在 discovery 完成后，基于 MySQL 已保存的页面快照构建站点知识图谱投影，默认 `false`

知识图谱构建是附加流程：

- 默认不会改变现有审计打分逻辑
- 构建失败不会让原有 audit 任务失败
- 当前图谱以 MySQL 投影表形式落地，适合做站点级实体、页面、关系和证据溯源
- 任务完成后可通过 `GET /api/v1/tasks/{task_id}/knowledge-graph` 拉取整张图谱结构数据

---

## API

### 读取规则与提交站点任务

下面的请求使用服务根地址 `SGEO_API_BASE` 和调用方的 `SGEO_API_TOKEN`。启用认证时，规则目录和任务状态查询仍需有效 Token，均不消耗调用额度。创建任务按调用计次。请保存 `data.task_id`，中断后继续查询。

```bash
# 全部计分目录。单份目录可改用 /rules/seo、/rules/geo 或 /rules/sgeo
curl -fsS "$SGEO_API_BASE/api/v1/rules" -H "X-API-Token: $SGEO_API_TOKEN"

# 同一批样本生成三种站点报告
curl -fsS "$SGEO_API_BASE/api/v1/tasks/audit" \
  -H "Content-Type: application/json" \
  -H "X-API-Token: $SGEO_API_TOKEN" \
  -d '{"url":"https://example.com/de/","task_type":"site_geo_audit","audit_scope":"site","mode":"standard","country":"DE","target_locale":"de","feedback_lang":"zh","max_pages":8,"include_all":true}'

# 将创建响应的 data.task_id 赋给 TASK_ID
curl -fsS "$SGEO_API_BASE/api/v1/tasks/$TASK_ID" -H "X-API-Token: $SGEO_API_TOKEN"
```

- `GET /api/v1/rules` 在 `data.seo`、`data.geo`、`data.sgeo` 返回三份目录。`GET /api/v1/rules/{kind}` 将单份目录直接放在 `data` 中。每份包含 `kind`、`task_type`、`scoring_version`、`rules_hash`、`rule_count`、`dimensions` 和 `rules`。维度权重 `weight` 为 0–1，各项满分为 `max_points`。目录只反映当前规则，不用于重算历史任务。
- `POST /api/v1/tasks/audit` 仅在 `task_type=site_geo_audit`、`audit_scope=site`、`mode=standard` 时可启用 `include_all=true`。单独诊断任一类型时省略 `include_all`，按上表选择任务标识。
- `GET /api/v1/tasks/{task_id}` 在 `data.status` 为 `completed` 或 `failed` 时停止轮询。完成后读取 `data.result.audit_report`。开启 `include_all` 后主报告仍是 SGEO，另有 `data.result.companion_reports.seo` 和 `data.result.companion_reports.geo`。三份报告各自计分，使用相同的 `snapshot_id`。
- 原生 SGEO 摘要的 `result.summary.sgeo_score`、`overall_score`、`combined_score` 均指 SGEO 总分。纯 GEO 的 `result.summary.composite_geo_score` 是 GEO 总分的兼容别名。

### WorkBuddy 直连

创建任务和查询任务时可携带 `X-Audit-View: skill-v1`，减少重复传输的步骤数据。该视图保留统一报告，SGEO 另附逐页明细和链接信息。需要完整原生结果或旧版本字段时，请省略此请求头。

`audit-sgeo` 从 1.1.0 起支持 `--type seo`、`--type geo`、`--type sgeo` 和 `--type all`。配置 `SGEO_API_BASE` 为诊断服务根地址（不含 `/api/v1`），配置 `SGEO_API_TOKEN` 为调用方自己的 Token。公网地址须使用 HTTPS，本机调试可使用 HTTP。不要把真实 Token 写入 ZIP、URL 或报告。详见 [WorkBuddy 直连接入与部署](docs/workbuddy-direct.md)。

### 历史任务与分享

完成后的任务另存到 `TASK_REPORT_DIR`（默认 `.data/reports`），以原 `task_id` 恢复结果，不受7天请求缓存过期影响。Docker 已挂载 `.data`，因此服务重启和容器重建后仍可通过 `/?task_id=...` 查看。旧版本写入 MySQL 的已完成任务在首次访问时恢复并补存文件；没有保存过的内存任务无法追溯恢复。

持有任务链接的人可直接阅读已完成报告、查看站点链接和导出 Markdown，无需 Token，也不会因地址中的 `force_refresh=1` 重新诊断。只读接口为 `GET /api/v1/public/reports/{task_id}`，其下的 `/pages`、`/pages/{page_id}/source` 和 `/report` 同样只读取已完成任务。新建任务、读取未完成任务和原业务接口仍需 Token。公开视图与保存的报告均排除 LLM API key 和自定义服务地址。

报告完成后，点击“分享报告”可复制仅含 `task_id` 的精简链接（`/?task_id=...`），并显示可手动复制、直接打开的地址。该链接不携带审计配置或 Token，分享者和接收者均可复制；HTTP 地址及剪贴板权限受限时提供选择复制方式。打开已完成的报告时，地址栏也会自动精简。

浏览器按报告结构校验本地HTML缓存；SGEO数据始终使用统一六维报告，即便从旧版报告入口调用也不读取已删除的旧评分字段。页面与报告脚本需重新验证缓存，避免旧模板把缺失字段显示为0分。

新版GEO分数是已测项的暂定估计；同时返回 `provisional`、`readiness_status`、`score_range` 与证据覆盖率。
出现阻断时标记 `blocked`；未知项不视为通过，分数不代表实际引用概率。

- `POST /api/v1/audit/geo`：同步新版GEO，支持传入已有discovery。
- `POST /api/v1/audit/seo`：同步SEO。
- `GET /api/v1/tasks/{task_id}/report`：导出GEO/SEO/SGEO Markdown报告。
- `GET /api/v1/demo/tasks/{task_id}/export.xlsx`：仅SEO任务的Excel导出。
- `POST /api/v1/audit/full`：兼容历史 `geo-audit-v3`，不用于新版GEO或组合审计。

完整参数和评分规则见 `/api-doc`，交互式接口定义见 `/docs`。
单页范围仍使用独立的检查通过率，见[单页面诊断说明](docs/single-page-diagnosis.md)，不冒充站点GEO分。
