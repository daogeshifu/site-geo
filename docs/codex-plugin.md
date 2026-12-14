# DTCPack 网站诊断 · Codex 桌面版

版本 1.1.0。目录标识为 `dtcpack-site-audit`，插件内的指令名为 `$dtcpack-audit`。已有的独立指令 `$audit-sgeo` 可以继续直接连接 Server。二者使用同一套报告解析和导出代码，评分由诊断服务完成。

## 在本机试用

在 site-geo 根目录执行。安装例子使用项目生成的本地目录，和官方公开目录的提审、发布相互独立。

```bash
python3 -B scripts/package_codex.py
codex plugin marketplace add "$PWD/dist/codex-marketplace"
codex plugin add dtcpack-site-audit@dtcpack-local
codex plugin list --marketplace dtcpack-local --json
```

重开 Codex 对话后可输入「使用 $dtcpack-audit，展示内置样例的三种诊断，导出三份报告并列出优先问题」。样例来自虚构站点的 3 个合成页面。Python 3.10+ 可读取摘要。生成 Excel、HTML、SVG 和 JSON 需要额外安装 XlsxWriter。

## 新建在线诊断

本机配置见 [直连接入说明](workbuddy-direct.md)。已安装的 `$audit-sgeo` 支持直接提问「使用 $audit-sgeo 诊断我的德国站，同时输出 SEO、GEO 和 SGEO」。也可告诉插件已安装的 DTCPack 客户端位置。独立客户端使用 `SGEO_API_BASE` 和 `SGEO_API_TOKEN`，由它直接与服务端通信。服务端需支持 `/api/v1/rules`、`include_all` 和 `audit_report`。不要将令牌填入对话或上传至平台。

仅有公开插件的用户可直接读取本地报告或样例。在线功能需另行配置客户端。若用户没有兼容客户端，向其单独提供 `dist/dtcpack-client-v1.1.0.zip`，按其中 README 操作。在线端由服务方按用户分配调用额度。用户提交的网址或任务 ID 会发送至配置的服务器，持有任务 ID 的人可能查看已完成的报告。

## 更新与提交

1. 公开审核包为 `dist/dtcpack-site-audit-codex-v1.1.0.zip`，只包含桌面插件清单、图标、指令、离线解析和渲染脚本、合成样例。私有客户端、密钥和服务端代码不随审核包上传。
2. 进入 [OpenAI Plugins](https://platform.openai.com/plugins)，选择拥有发布权限的组织和已验证身份。首次上传公开审核包，已有草稿时在原条目更新。检查技能扫描和元数据，确认平台声明后提审。审核通过后由发布者选择发布时间。
3. 修改评分规则后在开发环境执行 `python3 -B scripts/build_codex_example.py` 重新生成合成示例。运行 `python3 -B -m pytest tests/test_codex_packaging.py tests/test_workbuddy_direct.py` 核对示例和在线契约。发布新包时升级 `codex-plugin/plugin.json` 的版本并重新打包。评分兼容时，客户端继续读取服务端返回的新规则。
