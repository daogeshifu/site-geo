"""Render a frozen server report or replay a legacy SGEO v3 export."""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
LABELS = {"pass": "通过", "partial": "部分通过", "fail": "未通过", "na": "不适用",
          "unknown": "待核验", "review": "建议复核", "needs_input": "需补充信息",
          "blocked": "存在阻断", "ready": "已就绪", "needs_work": "待改进", "unverified": "待核验"}
OWNERS = dict(access="技术 / 运维", discovery="SEO / 开发", extraction="前端开发",
              semantics="SEO / 开发", answers="内容 / SEO", trust="内容 / 品牌")


def legacy_catalog():
    """Only old exports and the built-in demo rely on the bundled CSV."""
    with (SKILL / "references/rules.csv").open(encoding="utf-8") as source:
        rules = list(csv.DictReader(source))
    specs = {r["dimension"]: (r["name"], int(r["weight"]) / 100) for r in rules}
    return specs, rules


def verify_engine(service):
    specs, rules = legacy_catalog()
    actual = [(rid, key, pts, label) for rid, key, pts, label, _ in service.RULES]
    expected = [(r["id"], r["dimension"], int(r["points"]), r["label"]) for r in rules]
    dims = [(k, (v[1], v[0] / 100)) for k, v in service.DIMENSIONS.items()]
    if service.SCORING_VERSION != rules[0]["version"] or actual != expected or dims != list(specs.items()):
        raise ValueError("本机引擎规则与参考清单不同，请先核实版本、维度与分值")


def snapshot_catalog(s, report):
    """Validate the projection against its own task, never against today's rubric."""
    if report["kind"] != "sgeo" or report["schema_version"] != "1.0":
        raise ValueError("不支持此报告结构，请更新客户端")
    if (any(report[k] != s[k] for k in ("scoring_version", "score", "score_range", "status", "provisional"))
            or any(report[k] != s["coverage"][k] for k in ("sampled_pages", "evidence_coverage"))):
        raise ValueError("SGEO 报告与任务摘要不一致")
    if s["score"] is not None and not 0 <= s["score"] <= 100:
        raise ValueError("SGEO 总分超出范围")
    if (len(report["pages"]) != len(s["pages"]) or
            any(a["url"] != b["url"] or a["score"] != b["score"] for a, b in zip(report["pages"], s["pages"]))):
        raise ValueError("SGEO 采样页面不一致")
    specs = {}
    for dim in report["dimensions"]:
        key = dim["key"]
        if (key in specs or not 0 <= dim["weight"] <= 1 or dim["weight"] != s["dimensions"][key]["weight"]
                or dim["score"] != s["dimensions"][key]["score"]):
            raise ValueError(f"SGEO 维度异常 · {key}")
        specs[key] = (dim["label"], dim["weight"])
    if set(specs) != set(s["dimensions"]):
        raise ValueError("SGEO 维度不一致")
    rules = []
    for c in report["checks"]:
        key, rid = c["dimension"], c["id"]
        if not re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", rid) or not 0 <= c["max_points"] <= 100:
            raise ValueError(f"SGEO 规则异常 · {rid}")
        rules.append(dict(id=rid, dimension=key, label=c["label"], name=specs[key][0],
                          points=c["max_points"], snapshot=c))
    if len({r["id"] for r in rules}) != len(rules):
        raise ValueError("SGEO 规则编号重复")
    return specs, rules


def verified_checks(data, specs, rules):
    dims = data["dimensions"]
    if set(dims) != set(specs):
        raise ValueError("结果缺少 SGEO 六维数据或维度不匹配")
    checks = {}
    for key, (_, weight) in specs.items():
        d = dims[key]
        if d["weight"] != weight or d["key"] != key:
            raise ValueError(f"维度权重或标识异常 · {key}")
        if d["score"] is not None and not 0 <= d["score"] <= 100:
            raise ValueError(f"维度分异常 · {key}")
        for c in d["checks"]:
            if c["id"] in checks or c["dimension"] != key or c["status"] not in (
                    "pass", "partial", "fail", "unknown", "na"):
                raise ValueError(f"重复或错位的检查项 · {c['id']}")
            checks[c["id"]] = c
    if len(checks) != len(rules):
        raise ValueError("SGEO 检查项数量与当前清单不符")
    for rule in rules:
        c = checks[rule["id"]]
        if c["max_points"] != float(rule["points"]) or c["dimension"] != rule["dimension"]:
            raise ValueError(f"规则分值或归属不符 · {rule['id']}")
    return checks


def verify_legacy_summary(s):
    # Check imported totals against the engine's recorded points, not rounded display scores.
    measured = []
    for d in s["dimensions"].values():
        got, tested, applicable = (d[k] for k in ("earned_points", "measured_points", "applicable_points"))
        if not 0 <= got <= tested <= applicable <= d["weight"] * 100 + 1e-6:
            raise ValueError(f"维度积分异常 · {d['key']}")
        if tested:
            if d["score"] is None or abs(got - d["score"] / 100 * tested) > 0.00011 + tested * 0.00005:
                raise ValueError(f"维度分与积分不一致 · {d['key']}")
            measured.append(d)
        elif d["score"] is not None:
            raise ValueError("未测维度应当留空")
    if measured:
        total = sum(d["weight"] * (d["earned_points"] / d["measured_points"]) for d in measured)
        expected = round(total / sum(d["weight"] for d in measured) * 100, 2)
        if s["score"] != expected:
            raise ValueError("总分与六维已测积分不一致，请重新导出完整任务")
    elif s["score"] is not None:
        raise ValueError("没有已测维度时无法给分")
    blocked = {b["url"] for b in s["blockers"]}
    if (bool(blocked) != (s["status"] == "blocked") or
            s["provisional"] != (not s["pages"] or bool(s["coverage"]["unknown_checks"]))):
        raise ValueError("阻断或暂定状态与覆盖统计不一致")


def prepare(s, report=None):
    if report is None:
        specs, rules = legacy_catalog()
        if s["scoring_version"] != rules[0]["version"]:
            raise ValueError("该版本需导入附带 audit_report 的完整任务")
        verify_legacy_summary(s)
    else:
        specs, rules = snapshot_catalog(s, report)
    if not 0 <= s["coverage"]["evidence_coverage"] <= 1 or len(s["score_range"]) != 2:
        raise ValueError("缺少有效的覆盖率或分数区间")
    checks = verified_checks(s, specs, rules)
    pages = [(p, verified_checks(p, specs, rules)) for p in s["pages"]]
    if len(pages) != s["coverage"]["sampled_pages"]:
        raise ValueError("逐页数据与样本数量不符")
    if len({b["url"] for b in s["blockers"]}) != s["coverage"]["blocked_pages"]:
        raise ValueError("阻断页面数量与汇总不符")
    if Counter((p["url"], c["id"]) for p, cs in pages for c in cs.values() if c["blocker"]) != Counter(
            (b["url"], b["check_id"]) for b in s["blockers"]):
        raise ValueError("逐页阻断与汇总不符")
    rows = []
    for rule in rules:
        rid, key = rule["id"], rule["dimension"]
        check = checks[rid]
        observations = [(p, cs[rid]) for p, cs in pages]
        counts = Counter(c["status"] for p, c in observations)
        if counts != Counter(check["evidence"]["page_status_counts"]):
            raise ValueError(f"汇总与逐页证据不一致 · {rid}")
        affected = [(p, c) for p, c in observations if c["blocker"] or c["status"] in ("partial", "fail")]
        affected.sort(key=lambda pair: (not pair[1]["blocker"], pair[1]["status"] != "fail"))
        pending = [(p, c) for p, c in observations if c["status"] == "unknown"]
        if bool(check["blocker"]) != any(c["blocker"] for p, c in observations):
            raise ValueError(f"阻断状态不一致 · {rid}")
        priority = ""
        if report is not None:
            snap = rule["snapshot"]
            if snap["status"] != check["status"]:
                raise ValueError(f"SGEO 检查状态不一致 · {rid}")
            check = dict(check, recommendation=snap["recommendation"])
        elif affected:
            priority = ("P0" if check["blocker"] else "P1" if key in ("access", "discovery", "extraction") else "P2")
        rows.append(dict(**rule, check=check, counts=counts, owner=OWNERS[key], observations=observations,
                         affected=affected, pending=pending, priority=priority,
                         tested=counts["pass"] + counts["partial"] + counts["fail"]))
    if sum(len(r["pending"]) for r in rows) != s["coverage"]["unknown_checks"]:
        raise ValueError("待核验数量与逐页证据不一致")
    affected_rows = {r["id"]: r for r in rows if r["affected"]}
    if report is None:
        issues = sorted(affected_rows.values(), key=lambda r: (r["priority"], -len(r["affected"])))
    else:
        issues = []
        for issue in report["issues"]:
            row = affected_rows.pop(issue["id"], None)
            if row is None or issue["priority"] not in {"P0", "P1", "P2"}:
                raise ValueError("SGEO 问题编号或优先级异常")
            if set(issue["urls"]) != {p["url"] for p, _ in row["affected"]}:
                raise ValueError("SGEO 问题的影响页面与证据不一致")
            row["priority"] = issue["priority"]
            row["check"].update(recommendation=issue["recommendation"],
                                acceptance_criteria=issue["acceptance_criteria"])
            issues.append(row)
        if affected_rows:
            raise ValueError("SGEO 问题清单与逐页证据不一致")
    return specs, rows, issues


def score(value):
    return "—" if value is None else f"{value:.2f}"


def pct(value):
    return f"{value:.2%}"


def title(record):
    return ("模拟示例 · " if record.get("demo") else "") + record["url"]


def trace(record):
    if not record.get("audit_report"):
        return ""
    from site_report import trace as report_trace
    task = f"任务 {record['task_id']}  ·  " if record.get("task_id") else ""
    return task + report_trace(record["audit_report"])


def status(s):
    if s["score"] is None:
        return "存在阻断 · 暂无分数" if s["blockers"] else "暂无可评分证据"
    return ("存在阻断" if s["blockers"] else LABELS.get(s["readiness_status"], "待核验")) + (
        " · 暂定分" if s["provisional"] else "")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


# Each observation is traceable to the original evidence in the JSON and detail worksheet.
FIELDS = {
    "001": "status_code/HTTP soft_404/软404 redirect_count/跳转 mixed_content/混合内容 error/错误",
    "002": "policies/爬虫访问 blocked_render_assets/被拦资源 content_signals/内容信号",
    "003": "challenge_reasons/访问挑战 blocked_ai_crawlers/被拦爬虫",
    "005": "broken_internal_links/坏链 internal_nofollow_count/nofollow orphan_candidate/疑似孤页 internal_link_count/内链",
    "006": "sitemap_exists/存在 sitemap_declared_in_robots/已声明 sitemap_bad_targets/异常目标 sitemap_lastmod_ratio/更新时间覆盖",
    "007": "canonical/规范地址 canonical_multi_tag/多标签 canonical_target_ok/目标有效",
    "008": "noindex_detected/noindex snippet_restriction/摘要受限 noindex_in_sitemap/与站点地图冲突",
    "009": "text_characters/正文字符 csr_shell_detected/空壳 placeholder_only/仅占位",
    "010": "containers/语义容器 tables_without_headers/无表头表格 missing_semantic_table_for_specs/规格缺表格",
    "011": "rendered_token_coverage/原文覆盖 rendered_characters/渲染字符 reason/原因",
    "012": "h1_count/H1数量 empty_headings/空标题 topic_term_coverage/主题覆盖",
    "013": "key_information_block/关键信息块 has_summary_or_tldr/摘要 definition_block_detected/定义块",
    "014": "heading_jumps/标题跳级 context_dependent_openings/依赖上文 has_toc/目录",
    "015": "requirements/任务要素",
    "016": "distinct_block_ratio/独立段落占比 vague_blocks/空泛段落 has_concrete_metrics/有量化指标",
    "017": "publisher_or_author_markup/发布者标记 visible_responsibility/可见署名 contact_signal/联系方式 policy_links/条款",
    "018": "detected_claim_blocks/主张数 claims_with_direct_source_or_citation/有出处 valid_source_links/来源链接",
    "019": "machine_dates/机器可读日期 version_scope_present/标明版本 machine_offer_price/报价标记",
    "020": "id_conflicts/实体冲突 price_conflicts/价格冲突 org_conflicts/机构冲突",
    "021": "duplicate_title/重复标题 duplicate_description/重复描述 meta_description/描述 lang/语言",
    "022": "entity_names/实体 identifiers/标识 has_breadcrumb_list/面包屑",
    "023": "types/已识别类型 syntax_errors/语法异常 visible_text_alignment/正文一致",
    "024": "status_code/HTTP full_exists/完整版 page_markdown_alternate/Markdown直出",
    "025": "response_time_ms/HTML耗时(ms) ttfb_ms/首字节(ms)",
    "026": "url_length/长度 dynamic_entry/动态入口 uppercase_path/大写路径 session_identifier/会话标识",
    "027": "viewport_present/视口声明 device_width_declared/设备宽度 zoom_blocked/禁止缩放",
    "028": "html_bytes/字节数 text_to_html_ratio/正文占比 sync_script_count/同步脚本",
    "029": "images_checked/图片数 dimension_ratio/尺寸覆盖 hero_lazy_conflicts/首图懒加载冲突",
    "030": "alternates/语言标记 reciprocal_links_verified/已验互返",
    "031": "content_images/内容图 covered/已填Alt missing_link_image_alt/链接图缺Alt",
    "032": "peers_compared/对比页 max_similarity/最高相似度 matched_urls/重复页",
}


def fact(c):
    evidence = c["evidence"]
    if c["status"] == "unknown":
        return evidence.get("reason") or evidence.get("error") or "未取得有效证据，需按相同条件补测"
    pieces = []
    for entry in FIELDS.get(c["id"].removeprefix("SGEO-"), "").split():
        key, label = entry.split("/")
        if key not in evidence:
            continue
        value = evidence[key]
        if key == "policies" and isinstance(value, dict):
            denied = [str(k) for k, v in value.items() if v is False]
            label, value = "明确禁止", "、".join(denied) if denied else "未发现"
        if key == "content_signals" and not value:
            continue
        if isinstance(value, bool):
            value = "是" if value else "否"
        elif isinstance(value, list):
            value = f"{len(value)} 项" if value else "无"
        elif key == "requirements" and isinstance(value, dict):
            label = "未满足要素"
            value = "、".join(k for k, v in value.items() if not v) or "无"
        elif isinstance(value, dict):
            value = compact(value)
        elif value is None:
            value = "未记录"
        pieces.append(f"{label} {str(value)[:55]}")
    return " · ".join(pieces) or compact(evidence)[:150]


def generate(record, folder):
    from web_report import html_report, radar
    from workbook import workbook

    s, report = record["sgeo"], record.get("audit_report")
    if report is not None and set(s["dimensions"]) != set(OWNERS):
        from site_report import generate as generic_report
        snapshot_catalog(s, report)
        return generic_report(record, folder)
    specs, rows, issues = prepare(s, report)
    chart = radar(record, specs)
    html = html_report(record, specs, rows, issues)
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise ValueError("报告目录非空，请指定新目录以保留历史结果")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "sgeo.json").write_text(json.dumps(record, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    (folder / "radar.svg").write_text(chart, encoding="utf-8")
    (folder / "report.html").write_text(html, encoding="utf-8")
    workbook(folder / "issues.xlsx", record, specs, rows, issues)
