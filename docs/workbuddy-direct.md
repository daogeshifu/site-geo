# WorkBuddy 直连诊断服务

## 本次升级

先部署 site-geo，再在 WorkBuddy 的原条目 `audit-sgeo` 发布 `1.1.0`。已安装 `1.0.1` 的用户需确认本机已升级才能使用 SEO、GEO 和同批三份报告。官网继续通过现有方式调用 Server。WorkBuddy 使用独立 Token，直接访问同一服务的 HTTPS 地址，不经过 IDTCPack 的业务接口。

| 用户请求 | WorkBuddy 参数 | Server 任务类型 | 计分项 |
|---|---|---|---:|
| 技术 SEO | `--type seo` | `site_seo_audit` | 37 |
| 站内 GEO | `--type geo` | `site_geo_only_audit` | 27 |
| 综合 SGEO（默认） | `--type sgeo` | `site_geo_audit` | 31 |
| 同批三份报告 | `--type all` | `site_geo_audit` 且 `include_all=true` | 各自计分 |

三种诊断保留各自六维权重和 100 分制。SGEO 直接按检查项计分。WorkBuddy 只提交标准站点任务。单独调用站点 SEO 的高级模式时，AI 只能在规则计分后追加解读。旧版高级模式的 AI 输入曾可能影响计分，比较历史报告时要留意该差异。

## 1. 更新 Server

1. 将本次服务端改动同步到部署目录。沿用现有 `.env`、数据库与 `.data` 挂载，无需重建表。保留官网已用的凭据。若使用独立 Git 包，可在含有基线 `d09a792` 的本地仓库执行下方命令，检查改动后按现有发布流程合入。

   ```bash
   git bundle verify dist/site-geo-workbuddy-v1.1.0.bundle
   git fetch dist/site-geo-workbuddy-v1.1.0.bundle workbuddy-direct-1.1.0
   git diff --stat d09a792 FETCH_HEAD
   ```

2. 检查 `API_TOKEN_REQUIRED=true`，配置管理端专用的 `TOKEN_ADMIN_KEY`。在受控访问的 `/token-admin` 按用户签发独立令牌并设置调用额度。管理密钥只用于管理页面。
3. 在现有 Compose 项目目录更新 8023 服务，等待健康检查通过。

```bash
docker compose -f compose.yaml up -d --build geo-audit-service
docker compose -f compose.yaml ps geo-audit-service
curl -fsS http://127.0.0.1:8023/health
```

现有 HTTPS 域名应直接转发到诊断服务，保留请求方法、路径、请求体和 `X-API-Token`、`X-Audit-View` 请求头。不要重定向带令牌的请求。可在专用的 HTTPS 虚拟主机中按需增加下面的 Nginx 路由，已有反向代理时只检查路径即可。不要覆盖官网的其他路由。

```nginx
location = /api/v1/tasks/audit {
    limit_except POST { deny all; }
    proxy_pass http://127.0.0.1:8023;
}
location ~ ^/api/v1/(tasks/[A-Za-z0-9_-]+|rules(/(seo|geo|sgeo))?)$ {
    limit_except GET { deny all; }
    proxy_pass http://127.0.0.1:8023;
}
```

原服务保留凭任务 ID 查阅已完成报告的公开接口。只有需要无令牌读取时，才在专用域名额外转发 `GET /api/v1/public/reports/{task_id}`。持有分享链接的人可能读取报告，请把任务 ID 当作分享信息管理。令牌用于访问和计次，不提供报告的按用户隔离。

## 2. 配置和验收 WorkBuddy

安装包不包含业务域名、Token 或其他用户配置。请在运行脚本的进程环境内提供以下两项。桌面应用可能不继承终端环境，需确认启动 WorkBuddy 的进程也能读取这两个变量。

| 变量 | 设置 |
|---|---|
| `SGEO_API_BASE` | 现有 HTTPS 服务根地址，末尾不带 `/api/v1`。仅本机调试可用 HTTP |
| `SGEO_API_TOKEN` | 为当前使用者签发的调用令牌。请勿填入对话、安装包、URL 或代码 |

解压 ZIP 后，在含有 `audit-sgeo` 子目录的位置使用 Python 3.10+ 验收。以下为 macOS 的 zsh 示例。将示例地址换成自己的 HTTPS 地址，测试网址换成获准诊断的站点。

```zsh
python3 -m pip install XlsxWriter
export SGEO_API_BASE='https://audit.example.com'
read -rs 'SGEO_API_TOKEN?输入个人诊断令牌（不回显） '
export SGEO_API_TOKEN
echo
python3 audit-sgeo/scripts/run.py --rules
python3 audit-sgeo/scripts/run.py --url 'https://example.com/de/' --country DE --locale de --type all --max-pages 20
```

- 查询规则应返回三种类型、六个维度及各自的版本。查询规则和按 ID 查询任务仍校验令牌，不消耗调用额度。提交一次 `all` 只创建一个任务，按一次创建请求计次。重新提交网址即使命中缓存也按创建请求计次。
- 验证整改成效时，在原网址和相同采样参数后增加 `--refresh`，创建新任务并跳过已有诊断缓存。历史任务 ID 保留原有结果。
- 检查输出目录下的 `seo/`、`geo/`、`sgeo/`。每份均含 HTML、Excel、雷达图 SVG 和 JSON。三份应有相同的任务 ID、`snapshot_id` 和采样网址。不同诊断的分数、覆盖率可以不同。
- 超时或中断后用 `python3 audit-sgeo/scripts/run.py --task 任务ID` 继续查询。已有文件可用 `python3 audit-sgeo/scripts/run.py --input 路径/seo.json` 离线重放。旧 SGEO v3 文件仍可导出。缺少统一报告的旧 SEO、GEO 任务请使用原报告查看。
- 核对同一任务的 `result.audit_report.score` 与原生结果字段。官网可继续使用原字段。后续可优先读取统一报告，并保留旧任务展示逻辑。不同时间独立提交会受页面变化、缓存、渲染及外部测量可用性的影响。

## 3. 发布和后续维护

在项目根目录用 `python3 scripts/package_workbuddy.py --version 1.1.0` 可重新打包，需安装 PyYAML。上传 `dist/audit-sgeo-workbuddy-v1.1.0.zip` 到原条目，确认中英文名称、描述和版本后提交审核。保留旧版 ZIP 以便回退。若服务回滚到不支持统一报告的版本，暂停使用新模式，继续从已导出的 JSON 或原网站读取历史报告。

| 变更 | 维护方式 |
|---|---|
| 检测阈值、计分逻辑、权重或检查项调整 | 在 Server 更新实际规则和对应 `scoring_version`，同步更新回归样本。目录从引擎生成。只改阈值也要升评分版本，因为目录指纹不覆盖函数内部逻辑 |
| 兼容现有报告结构的规则调整 | 现有 1.1.0 客户端读取新任务返回的规则，无需重新打包。历史结果沿用原评分版本和指纹 |
| 报告协议、认证、客户端交互或导出格式变更 | 评估 `schema_version` 兼容性，先部署兼容服务，再升级 WorkBuddy 包并验收旧任务 |
| HTTPS 域名或个人令牌轮换 | 只更新对应环境变量，重启使用它的进程 |

验收新规则时以同一批冻结样本比较站点总分、维度、检查状态、待核验项和问题顺序。三类评分各自维护，禁止客户端重复计分。服务端接口细节见项目 `/api-doc` 与 [README](../README.md)。
