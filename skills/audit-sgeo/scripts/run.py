"""Run the site's SGEO engine, or render a completed v3 task without a server."""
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
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

SKILL = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("SGEO_PROJECT_ROOT", SKILL.parents[1])).expanduser().resolve()


def arguments():
    parser = argparse.ArgumentParser(description="SGEO 网站六维诊断与报告")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--url", help="目标市场网址，保留语言路径")
    group.add_argument("--input", type=Path, help="系统任务或 SGEO 结果 JSON")
    group.add_argument("--task", help="通过已配置服务读取现有任务 ID")
    group.add_argument("--demo", action="store_true", help="本地合成示例，不联网")
    parser.add_argument("--country", type=str.upper, help="两位市场代码")
    parser.add_argument("--locale", choices="en de nl fr zh es ar tr".split())
    parser.add_argument("--max-pages", type=int, default=8)
    parser.add_argument("--out", type=Path, help="新建的报告目录，默认 reports/sgeo/站点-时间")
    args = parser.parse_args()
    if args.country and not re.fullmatch("[A-Z]{2}", args.country):
        parser.error("--country 应为两位市场代码，如 DE")
    if not 5 <= args.max_pages <= 10000:
        parser.error("--max-pages 范围为 5 至 10000")
    if args.task and not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", args.task):
        parser.error("请传入任务 ID")
    if args.url:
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
    """Use the same POST / GET contract as site-geo. Never take credentials from input files."""
    host = urlsplit(base)
    local = host.hostname in ("localhost", "127.0.0.1", "::1")
    if (host.scheme != "https" and not (host.scheme == "http" and local)) or not host.hostname \
            or host.username is not None or host.query or host.fragment:
        raise ValueError("SGEO_API_BASE 需为可信 HTTPS 服务根地址或本机 HTTP 地址")
    token = os.environ.get("SGEO_API_TOKEN")
    opener = build_opener(NoRedirect)

    def request(path, body=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-API-Token"] = token
        raw = json.dumps(body).encode() if body else None
        req = Request(base.rstrip("/") + "/api/v1/" + path, data=raw, headers=headers)
        with opener.open(req, timeout=60) as resp:
            result = json.load(resp)
        if not result.get("success"):
            raise ValueError("请求失败，请核实服务和授权")
        return result["data"]

    if args.task:
        task = request(("tasks/" if token else "public/reports/") + args.task)
    else:
        task = request("tasks/audit", {
            "task_type": "site_geo_audit", "url": args.url, "mode": "standard",
            "country": args.country, "target_locale": args.locale, "feedback_lang": "zh",
            "max_pages": args.max_pages, "full_audit": args.max_pages > 8,
        })
    tid = task["task_id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", tid):
        raise ValueError("服务返回的任务 ID 无效")
    print(f"SGEO 任务 {tid}", file=sys.stderr, flush=True)
    deadline = time.monotonic() + 1200
    while task["status"] in ("queued", "running"):
        if time.monotonic() >= deadline:
            raise TimeoutError(f"任务仍在运行，请用 --task {tid} 续查")
        time.sleep(4)
        task = request("tasks/" + tid)
    if task["status"] != "completed":
        raise ValueError(f"任务 {tid} 未成功完成，无法生成分数")
    return task


async def engine_task(args):
    if not (ROOT / "app/services/audit/sgeo.py").is_file():
        raise ValueError("请设置 SGEO_PROJECT_ROOT 或 SGEO_API_BASE，已有结果可用 --input")
    # Only for this process. Keep interactive diagnostics independent of site storage.
    os.environ.update(MYSQL_ENABLED="false", SEMRUSH_ENABLED="false",
                      SEO_PSI_ENABLED="false", PAGESPEED_API_KEY="")
    if args.demo:
        os.environ["ALLOW_PLAYWRIGHT"] = "false"
    sys.path.insert(0, str(ROOT))
    from app.services.audit.sgeo import SgeoAuditService
    from app.core.exceptions import AppError
    from app.utils.public_url import normalize_public_url
    from report import verify_engine

    verify_engine(SgeoAuditService)
    service = SgeoAuditService()
    if args.demo:
        from demo import example
        discovery, pages = example()
    else:
        try:
            url = await normalize_public_url(args.url)
            discovery = await service.discovery_service.discover(
                url, target_locale=args.locale, max_pages=args.max_pages,
                full_audit=args.max_pages > 8, include_backlinks=False,
            )
        except AppError as error:
            raise ValueError(f"未完成站点采集，请核对网址、语言及网络环境 · {error.message}") from error
        pages = None
    result = await service.audit(discovery.url, discovery, max_pages=args.max_pages,
                                 mode="standard", feedback_lang="zh", page_evidence=pages,
                                 run_live_probes=not args.demo)
    return dict(url=discovery.url, target_locale=discovery.resolved_target_locale or args.locale,
                country=args.country, demo=args.demo, completed_at=datetime.now().astimezone().isoformat(),
                sgeo=result.model_dump(mode="json"), discovery=discovery.model_dump(mode="json"))


def report_context(task, payload, sgeo):
    """Keep only public link labels and same-version narrative. Never copy task configuration."""
    discovery = payload.get("discovery") or {}
    prior = task.get("report_context") or {}
    summary = payload.get("summary") or prior.get("summary") or {}
    if not isinstance(summary, dict) or summary.get("scoring_version") != sgeo["scoring_version"]:
        summary = {}
    enhanced = summary.get("llm_enhanced") is True
    context = {}
    if enhanced and isinstance(summary.get("summary"), str) and summary["summary"].strip():
        context["summary"] = dict(scoring_version=sgeo["scoring_version"], llm_enhanced=True,
                                  summary=summary["summary"].strip())
    urls = {}

    def include(url, source):
        if not isinstance(url, str) or any(ord(ch) < 32 for ch in url):
            return
        try:
            u = urlsplit(url)
            if u.scheme in ("http", "https") and u.hostname and u.username is None:
                urls.setdefault(u._replace(fragment="").geturl(), source)
        except ValueError:
            pass

    for item in prior.get("links", []):
        if isinstance(item, dict):
            include(item.get("url"), item.get("source") or "站点发现")
    for url in (discovery.get("key_pages") or {}).values():
        include(url, "关键页发现")
    for page in [*(discovery.get("page_profiles") or {}).values(),
                 *(discovery.get("additional_page_profiles") or [])]:
        if isinstance(page, dict):
            include(page.get("url"), "页面发现")
    for item in (discovery.get("homepage") or {}).get("internal_links", []):
        include(item.get("url") if isinstance(item, dict) else item, "首页内链")
    for url in (discovery.get("sitemap") or {}).get("discovered_urls", []):
        include(url, "Sitemap")
    if urls:
        context["links"] = [dict(url=u, source=source) for u, source in urls.items()]
    return context


def unpack(raw, args):
    task = raw.get("data", raw)
    if isinstance(task.get("task"), dict):
        task = task["task"]
    if task.get("status") in ("failed", "running", "queued") and "scoring_version" not in task:
        raise ValueError("需要完整的已完成任务")
    payload = task.get("result") or task.get("payload") or task
    sgeo = payload.get("sgeo", payload)
    if "scoring_version" not in sgeo or "dimensions" not in sgeo:
        raise ValueError("未找到 result.sgeo，请导入完整的 SGEO 任务")
    for page in sgeo.get("pages", []):
        for key in ("response_headers", "source_key", "redirect_chain"):
            page.pop(key, None)
    url = payload.get("url") or task.get("url") or sgeo.get("coverage", {}).get("scope")
    if not url and sgeo.get("pages"):
        url = sgeo["pages"][0].get("url")
    locale = task.get("target_locale") or (payload.get("discovery") or {}).get("resolved_target_locale")
    if (args.country and task.get("country") and args.country != task["country"].upper()) or (
            args.locale and locale and args.locale != locale.split("-")[0].lower()):
        raise ValueError("任务市场或语言与本次要求不符，请核对源任务")
    return dict(url=url or "未记录站点", country=task.get("country") or args.country,
                target_locale=locale or args.locale, completed_at=task.get("completed_at"),
                demo=bool(task.get("demo")), cached=bool(task.get("cached")), sgeo=sgeo,
                report_context=report_context(task, payload, sgeo))


def main():
    args = arguments()
    base = os.environ.get("SGEO_API_BASE")
    venv = ROOT / ".venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if sys.prefix != str(venv) and python.is_file() and (ROOT / "app/services/audit/sgeo.py").is_file():
        os.execv(str(python), [str(python), "-B", str(Path(__file__).resolve()), *sys.argv[1:]])
    from report import generate
    from importlib.util import find_spec
    if not find_spec("xlsxwriter"):
        raise ValueError("当前 Python 缺少 XlsxWriter，请使用项目虚拟环境或安装 XlsxWriter")
    if args.out and args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        raise ValueError("报告目录非空或不是目录，请指定新目录以保留历史结果")
    if args.input:
        raw = json.loads(args.input.read_text(encoding="utf-8-sig"))
    elif args.task or (args.url and base):
        raw = api_task(args, base or "http://127.0.0.1:8023")
    else:
        raw = asyncio.run(engine_task(args))
    record = unpack(raw, args)
    site = urlsplit(record["url"]).hostname or "site"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    name = re.sub("[^a-zA-Z0-9.-]", "-", site)[:100]
    folder = args.out or Path("reports/sgeo") / f"{name}-{stamp}"
    generate(record, folder)
    print(folder.resolve())


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, ImportError) as err:
        raise SystemExit(f"无法生成 SGEO 报告 · {err}") from None
