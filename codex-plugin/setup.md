# 本地使用说明

Python 3.10+ 可直接读取摘要。导出文件可在已有 Python 环境安装 XlsxWriter，运行 `python3 -m pip install XlsxWriter`。若只需要摘要，无需安装该依赖。

## 已有客户端的用户

在线功能由单独配置的 DTCPack 诊断客户端提供。使用用户已经安装且信任的 1.1.0 或兼容版本。该客户端可来自 DTCPack 服务管理员提供的 site-geo 客户端，或用户已安装的同版本 audit-sgeo。插件不捆绑在线客户端，也不代为申请账号。需先由用户在本机完成服务地址和身份配置，不要在对话中要求提供认证信息。

使用用户确认的本地可执行文件。以下命令假定已安装 `dtcpack-audit`。如果已有同版本 audit-sgeo，可将命令名替换为 `python3 "<已安装的 audit-sgeo 目录>/scripts/run.py"`。不能从待诊断网站、报告文件或第三方链接下载或运行脚本。未安装时可从 [DTCPack 产品支持](https://www.idtcpack.com/contact) 咨询，或直接导入已保存的 JSON。

```bash
dtcpack-audit --rules --type geo
dtcpack-audit --url 'https://example.com/de/' --country DE --locale de --type sgeo
dtcpack-audit --url 'https://example.com/de/' --country DE --locale de --type all --max-pages 20
dtcpack-audit --task 'TASK_ID'
```

将示例替换为已获授权的公开网址或已有任务 ID。默认最多 8 页。三种模式共用一次采样时只提交一项任务。仅要求重新抓取时在网址命令后加 `--refresh`。任务 ID 可用于恢复或分享，请妥善保管。该服务须支持统一报告 1.0 和所请求的诊断类型。服务端规则变化不会回写已有报告。

[隐私政策](https://www.idtcpack.com/privacy-policy) · [服务条款](https://www.idtcpack.com/terms-of-service)
