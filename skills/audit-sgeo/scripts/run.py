"""WorkBuddy direct client. Live scores and remediation priorities come from site-geo."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

SKILL = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("SGEO_PROJECT_ROOT", SKILL.parents[1])).expanduser().resolve()
TASKS = {"seo": "site_seo_audit", "geo": "site_geo_only_audit", "sgeo": "site_geo_audit"}
ID_PATTERN = re.compile(r"[a-zA-Z0-9_-]{1,128}")


def arguments():
    parser = argparse.ArgumentParser(description="SEO / GEO / SGEO 网站诊断，直连 site-geo 服务")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--url", help="目标市场网址，保留语言路径")
    group.add_argument("--input", type=Path, help="已完成的任务或本工具导出的 JSON")
    group.add_argument("--task", help="续查或重放已有任务 ID")
    group.add_argument("--rules", action="store_true", help="查询当前规则清单，不提交诊断")
    group.add_argument("--demo", action="store_true", help="仅项目开发环境可用的 SGEO 合成示例")
    parser.add_argument("--type", choices=[*TASKS, "all"], help="网站诊断类型，网址默认 sgeo，已有任务自动识别")
    parser.add_argument("--country", type=str.upper, help="两位市场代码")
    parser.add_argument("--locale", choices="en de nl fr zh es ar tr".split())
    parser.add_argument("--max-pages", type=int, default=8)
    parser.add_argument("--refresh", action="store_true", help="复测时重新采集网站并计一次新任务")
    parser.add_argument("--out", type=Path, help="指定空的报告目录")
    args = parser.parse_args()
    if args.country and not re.fullmatch("[A-Z]{2}", args.country):
        parser.error("--country 应为两位市场代码，如 DE")
    if not 5 <= args.max_pages <= 10000:
        parser.error("--max-pages 范围为 5 至 10000")
    if args.task is not None and not ID_PATTERN.fullmatch(args.task):
        parser.error("请传入任务 ID")
    if args.refresh and not args.url:
        parser.error("--refresh 仅适用于 --url 新建复测任务")
    if args.demo and args.type not in (None, "sgeo"):
        parser.error("合成示例仅用于 SGEO")
    if args.url is not None:
        args.type = args.type or "sgeo"
        if "://" not in args.url:
            args.url = "https://" + args.url
        u = urlsplit(args.url)
        if u.scheme not in ("https", "http") or not u.hostname or u.username is not None:
            parser.error("请使用公开 HTTP(S) 网址，勿附带登录信息")
    return args


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("诊断服务返回重定向，请核对 SGEO_API_BASE")


def api_task(args, base):
    """Only trust the configured service, never addresses or tokens from imported data."""
    host = urlsplit(base)
    local = host.hostname in ("localhost", "127.0.0.1", "::1")
    if (host.scheme != "https" and not (host.scheme == "http" and local)) or not host.hostname \
            or host.username is not None or host.query or host.fragment or "\\" in base or any(c.isspace() for c in base):
        raise ValueError("SGEO_API_BASE 需为可信 HTTPS 服务根地址或本机 HTTP 地址")
    if host.path.rstrip("/").endswith("/api/v1"):
        raise ValueError("请从 SGEO_API_BASE 末尾移除 /api/v1")
    token = os.environ.get("SGEO_API_TOKEN", "").strip()
    if token and (not token.isascii() or not token.isprintable()):
        raise ValueError("请检查 SGEO_API_TOKEN 的格式")
    opener = build_opener(NoRedirect)

    def request(path, body=None):
        headers = {"Content-Type": "application/json", "X-Audit-View": "skill-v1"}
        if token:
            headers["X-API-Token"] = token
        raw = json.dumps(body).encode() if body else None
        req = Request(base.rstrip("/") + "/api/v1/" + path, data=raw, headers=headers)
        try:
            with opener.open(req, timeout=60) as resp:
                result = json.load(resp)
        except HTTPError as exc:
            note = {401: "请配置有效的 SGEO_API_TOKEN", 403: "当前令牌无权限",
                    404: "请核对服务版本、任务 ID 或公开报告是否已完成",
                    422: "请检查网址、类型和采样参数", 429: "令牌额度已用尽，请联系管理员"}
            raise ValueError(f"诊断服务 HTTP {exc.code} · {note.get(exc.code, '服务暂不可用')}") from None
        except (URLError, TimeoutError, ConnectionError, json.JSONDecodeError):
            raise ValueError("未收到有效服务响应，请核对网络、证书和 SGEO_API_BASE") from None
        if not result.get("success") or not isinstance(result.get("data"), dict):
            raise ValueError("诊断服务返回了无效结果")
        return result["data"]

    kind = getattr(args, "type", None) or "sgeo"
    if getattr(args, "rules", False):
        return request("rules/" + kind if args.type in TASKS else "rules")
    if args.task:
        task = request(("tasks/" if token else "public/reports/") + args.task)
    else:
        task = request("tasks/audit", {
            "task_type": TASKS["sgeo" if kind == "all" else kind], "audit_scope": "site",
            "include_all": kind == "all", "url": args.url, "mode": "standard",
            "force_refresh": getattr(args, "refresh", False),
            "country": args.country, "target_locale": args.locale, "feedback_lang": "zh",
            "max_pages": args.max_pages, "full_audit": args.max_pages > 8,
        })
    tid = task["task_id"]
    if not ID_PATTERN.fullmatch(tid) or (args.task and tid != args.task):
        raise ValueError("服务返回的任务 ID 无效或与请求不匹配")
    print(f"诊断任务 {tid}", file=sys.stderr, flush=True)
    deadline = time.monotonic() + 1200
    progress = None
    while task["status"] in ("queued", "running"):
        if time.monotonic() >= deadline:
            raise TimeoutError(f"任务仍在运行，请用 --task {tid} 续查")
        if progress != task.get("progress_percent"):
            progress = task["progress_percent"]
            print(f"{task.get('current_step', '')} {progress}%", file=sys.stderr, flush=True)
        time.sleep(4)
        try:
            task = request("tasks/" + tid)
        except ValueError as exc:
            raise ValueError(f"{exc}，请用 --task {tid} 续查") from None
        if task.get("task_id") != tid:
            raise ValueError("任务 ID 发生变化，已停止导出")
    if task["status"] != "completed":
        raise ValueError(f"任务 {tid} 未成功完成，无法生成分数")
    return task


async def demo_task(args):
    """Run only the existing synthetic example, never a local URL audit."""
    if not (ROOT / "app/services/audit/sgeo.py").is_file():
        raise ValueError("合成示例需在 site-geo 项目环境中运行")
    os.environ.update(MYSQL_ENABLED="false", SEMRUSH_ENABLED="false", ALLOW_PLAYWRIGHT="false",
                      SEO_PSI_ENABLED="false", PAGESPEED_API_KEY="")
    sys.path.insert(0, str(ROOT))
    from app.services.audit.sgeo import SgeoAuditService
    from report import verify_engine
    from demo import example

    verify_engine(SgeoAuditService)
    discovery, pages = example()
    result = await SgeoAuditService().audit(discovery.url, discovery, max_pages=args.max_pages,
                                           mode="standard", feedback_lang="zh", page_evidence=pages,
                                           run_live_probes=False)
    return dict(url=discovery.url, target_locale=discovery.resolved_target_locale or args.locale,
                country=args.country, demo=True, completed_at=datetime.now().astimezone().isoformat(),
                sgeo=result.model_dump(mode="json"), discovery=discovery.model_dump(mode="json"))


def main():
    args = arguments()
    base = os.environ.get("SGEO_API_BASE", "").strip()
    if not (args.input or args.demo):
        if not base:
            raise ValueError("请先设置 SGEO_API_BASE 为可信的站点诊断服务根地址")
        if not args.task and not os.environ.get("SGEO_API_TOKEN", "").strip():
            raise ValueError("请先在本机配置独立的 SGEO_API_TOKEN，勿在对话中粘贴")
    if args.rules:
        print(json.dumps(api_task(args, base), ensure_ascii=False, indent=2))
        return
    if args.demo:
        venv = ROOT / ".venv"
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if sys.prefix != str(venv) and python.is_file() and (ROOT / "app/services/audit/sgeo.py").is_file():
            os.execv(str(python), [str(python), "-B", str(Path(__file__).resolve()), *sys.argv[1:]])
    from audit_reports import check_output, export_reports
    check_output(args)
    if args.input:
        raw = json.loads(args.input.read_text(encoding="utf-8-sig"))
    elif args.demo:
        raw = asyncio.run(demo_task(args))
    else:
        raw = api_task(args, base)
    export_reports(raw, args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, ImportError, IndexError) as err:
        raise SystemExit(f"无法生成诊断报告 · {err}") from None
