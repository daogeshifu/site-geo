# DTCPack 诊断客户端

这是直连诊断服务的独立 Python 客户端。已有同版本 audit-sgeo 的用户可沿用已有的 scripts/run.py。

在装有 Python 3.10+ 的电脑上解压后，使用 `python3 -m pip install XlsxWriter` 安装报告依赖。macOS 和 Linux 可在 dtcpack-client 目录中执行 `export PATH="$PWD/bin:$PATH"`。其他平台可将下方命令名替换为 `python3 scripts/run.py`。

由用户在本机配置 `SGEO_API_BASE` 为受信任的服务 HTTPS 根地址，不带 /api/v1。用 `SGEO_API_TOKEN` 提供服务为当前用户分配的独立令牌。请使用本机的凭据管理机制，不向他人发送令牌，不写入聊天、文件、URL 或命令行。启动 Codex 的进程应能使用已配置的客户端。

```bash
dtcpack-audit --rules
dtcpack-audit --url 'https://example.com/de/' --country DE --locale de --type all
dtcpack-audit --task 'TASK_ID'
```

将示例换为获授权的公开网址或真实任务 ID。查询规则和任务不新增诊断。创建任务会消耗调用额度，重新采集时加 `--refresh`。客户端会将请求发往配置的服务。报告链接可能允许其他人凭 ID 查阅内容，请不要随意分享。客户端需要兼容 1.0 统一报告结构的服务端。开发示例选项仅用于 site-geo 源码工程。

[客户支持](https://www.idtcpack.com/contact) · [隐私政策](https://www.idtcpack.com/privacy-policy)
