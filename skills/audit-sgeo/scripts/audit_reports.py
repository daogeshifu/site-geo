"""Validate and export a frozen DTCPack site audit. No service connection."""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

TASKS = {"seo": "site_seo_audit", "geo": "site_geo_only_audit", "sgeo": "site_geo_audit"}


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


def validate_report(report, kind):
    """Validate the wire format without pinning current rules, counts or weights."""
    if report["kind"] != kind or report.get("schema_version") != "1.0":
        raise ValueError("诊断类型或报告结构不兼容，请核对服务和客户端版本")
    if not report["scoring_version"] or not report["snapshot_id"] or not report["rules_hash"]:
        raise ValueError("缺少规则版本或证据批次")
    dims = report["dimensions"]
    keys = {d["key"] for d in dims}
    if not dims or len(keys) != len(dims) or any(not 0 <= d["weight"] <= 1 for d in dims):
        raise ValueError("无效的诊断维度")
    if any(item["score"] is not None and (type(item["score"]) not in (int, float)
           or not 0 <= item["score"] <= 100) for item in [report, *dims]):
        raise ValueError("无效的诊断分数")
    checks = report["checks"]
    if not checks or len({c["id"] for c in checks}) != len(checks) or any(c["dimension"] not in keys for c in checks):
        raise ValueError("检测项重复或维度缺失")
    if not 0 <= report["evidence_coverage"] <= 1 or len(report["score_range"]) != 2 \
            or not 0 <= report["score_range"][0] <= report["score_range"][1] <= 100:
        raise ValueError("无效的覆盖率或分数区间")
    if not isinstance(report["issues"], list) or report["sampled_pages"] != len(report["pages"]):
        raise ValueError("问题清单或采样记录不完整")


def unpack(raw, args):
    task = raw.get("data", raw)
    if isinstance(task.get("task"), dict):
        task = task["task"]
    if raw.get("success") is False or (task.get("status") in ("failed", "running", "queued") and "scoring_version" not in task):
        raise ValueError("需要完整的已完成任务")
    if task.get("audit_scope", "site") != "site":
        raise ValueError("单页通过率不能用于站点诊断")
    payload = task.get("result") or task.get("payload") or task
    report = payload.get("audit_report")
    companions = payload.get("companion_reports") or {}
    kind = report["kind"] if report is not None else "sgeo"
    if kind not in TASKS or task.get("task_type", TASKS[kind]) != TASKS[kind]:
        raise ValueError("任务类型与服务端报告不匹配")
    if report is not None:
        validate_report(report, kind)
    elif "sgeo" not in payload and not ("scoring_version" in payload and "dimensions" in payload):
        raise ValueError("缺少 audit_report，请先升级 site-geo 服务并创建新任务。旧任务仍可通过官网查看")
    if companions or task.get("include_all") or args.type == "all":
        if report is None or kind != "sgeo" or set(companions) != {"seo", "geo"}:
            raise ValueError("服务未返回同批三份报告，请核对任务或升级 site-geo 服务")
        for other, extra in companions.items():
            validate_report(extra, other)
            if extra["snapshot_id"] != report["snapshot_id"] or (
                    [p["url"] for p in extra["pages"]] != [p["url"] for p in report["pages"]]):
                raise ValueError("三份报告的证据批次或采样网址不一致")
    data = {kind: report, **companions}
    if args.type in TASKS:
        if args.type not in data:
            raise ValueError("请求类型与源任务不符")
        data = {args.type: data[args.type]}
    sgeo = payload.get("sgeo", payload) if "sgeo" in data else {}
    if "sgeo" in data and ("scoring_version" not in sgeo or "dimensions" not in sgeo):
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
    records = {}
    for name, view in data.items():
        record = dict(url=url or "未记录站点", country=task.get("country") or args.country,
                      target_locale=locale or args.locale, completed_at=task.get("completed_at"),
                      demo=bool(task.get("demo")), cached=bool(task.get("cached")))
        if task.get("task_id"):
            record["task_id"] = task["task_id"]
        if view is not None:
            record["audit_report"] = view
        if name == "sgeo":
            record.update(sgeo=sgeo, report_context=report_context(task, payload, sgeo))
        records[name] = record
    return records


def check_output(args):
    from importlib.util import find_spec
    if not find_spec("xlsxwriter"):
        raise ValueError("当前 Python 缺少 XlsxWriter，请使用 python3 -m pip install XlsxWriter 安装")
    if args.out and args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        raise ValueError("报告目录非空或不是目录，请指定新目录以保留历史结果")


def export_reports(raw, args):
    records = unpack(raw, args)
    site = urlsplit(next(iter(records.values()))["url"]).hostname or "site"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    label = "all" if len(records) > 1 else next(iter(records))
    name = re.sub("[^a-zA-Z0-9.-]", "-", site)[:100]
    folder = args.out or Path("reports") / label / f"{name}-{stamp}"
    folder.parent.mkdir(parents=True, exist_ok=True)
    # Finish every requested format before publishing the output directory.
    with TemporaryDirectory(dir=folder.parent) as tmp:
        dest = Path(tmp) / "complete"
        for kind, record in records.items():
            if kind == "sgeo":
                from report import generate
            else:
                from site_report import generate
            generate(record, dest / kind if len(records) > 1 else dest)
        if folder.exists():
            if any(folder.iterdir()):
                raise ValueError("报告目录已被使用，未覆盖已有数据")
            for path in dest.iterdir():
                path.rename(folder / path.name)
        else:
            dest.rename(folder)
    print(folder.resolve())


def main():
    parser = argparse.ArgumentParser(description="本地读取 DTCPack 诊断结果，保留原有分数和证据")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, help="指定已完成的诊断 JSON")
    source.add_argument("--example", action="store_true", help="使用随插件提供的合成样本")
    parser.add_argument("--type", choices=[*TASKS, "all"], help="仅导出指定诊断或校验同批三份报告")
    parser.add_argument("--summary", action="store_true", help="仅打印结果摘要，无需 XlsxWriter")
    parser.add_argument("--out", type=Path, help="未使用的报告目录")
    parser.set_defaults(country=None, locale=None)
    args = parser.parse_args()
    if args.out and args.summary:
        parser.error("--summary 不写入文件，不能同时使用 --out")
    source = Path(__file__).resolve().parents[1] / "references/example.json" if args.example else args.input
    if not source.is_file() or source.suffix.lower() != ".json":
        raise ValueError("请指定已完成的诊断 JSON 文件")
    raw = json.loads(source.read_text(encoding="utf-8-sig"))
    if args.summary:
        records = unpack(raw, args)
        items = {}
        for name, record in records.items():
            view = record.get("audit_report")
            if not view:
                raise ValueError("旧 SGEO 文件请直接导出报告")
            items[name] = {
                "demo": record["demo"], "url": record["url"], "cached": record["cached"],
                **{key: view[key] for key in ("score", "score_range", "provisional", "status",
                   "evidence_coverage", "sampled_pages", "scoring_version", "rules_hash",
                   "snapshot_id", "dimensions")},
                "issue_count": len(view["issues"]), "first_issues": view["issues"][:3],
            }
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    check_output(args)
    export_reports(raw, args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, ImportError, IndexError) as err:
        raise SystemExit(f"无法读取诊断报告 · {err}") from None
