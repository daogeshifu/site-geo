"""Offline views of a server-produced site audit. No local rules or scoring."""
from __future__ import annotations

import json
import math
import re
from html import escape
from pathlib import Path
from unicodedata import east_asian_width
from urllib.parse import urlsplit

import xlsxwriter


STYLES = Path(__file__).resolve().parents[1] / "assets" / "report.css"
LABELS = {
    "pass": "通过", "partial": "部分通过", "fail": "未通过", "na": "不适用",
    "unknown": "待核验", "incomplete": "待核验", "unverified": "待核验", "review": "建议复核",
    "needs_input": "需补充信息", "blocked": "存在阻断", "provisional": "暂定分",
    "ready": "已就绪", "needs_work": "待改进", "critical": "严重", "poor": "较弱",
    "fair": "一般", "good": "良好", "strong": "优秀",
}
MISSING = "—"


def text(value):
    return MISSING if value is None or value == "" else str(value)


def h(value):
    # Keep the same text safe in HTML, standalone SVG and inline SVG.
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text(value)))


def link(value):
    url = text(value)
    try:
        parsed = urlsplit(url)
        if (parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None
                and not any(ord(c) < 32 for c in url)):
            return f'<a href="{h(url)}" target="_blank" rel="noopener noreferrer">{h(url)}</a>'
    except ValueError:
        pass
    return h(url)


def score(value):
    return MISSING if value is None else f"{value:.2f}"


def percent(value):
    if value is None:
        return MISSING
    return f"{value * 100:.2f}".rstrip("0").rstrip(".") + "%"


def summary(record):
    report = record["audit_report"]
    title = ("模拟示例 · " if record.get("demo") else "") + text(record.get("url"))
    info = "  ·  ".join(str(item) for item in (
        record.get("country"), record.get("target_locale"), record.get("completed_at"),
        "缓存结果" if record.get("cached") else None, record.get("task_id"),
    ) if item)
    state = report.get("status")
    status = LABELS.get(state, text(state))
    if report.get("score") is None:
        status = "存在阻断 · 暂无分数" if state == "blocked" else "暂无可评分证据"
    elif report.get("provisional") and state != "provisional":
        status += " · 暂定分"
    bounds = report.get("score_range") or []
    interval = " – ".join(map(score, bounds)) if len(bounds) == 2 else MISSING
    return title, info, status, interval


def trace(report):
    return "  ·  ".join(label + " " + str(report[field]) for label, field in (
        ("证据快照", "snapshot_id"), ("规则指纹", "rules_hash"), ("报告格式", "schema_version"),
    ) if report.get(field))


def radar(record, dimensions):
    """Draw only reported points. Missing dimensions must not close a polygon."""
    title = summary(record)[0]
    labels = [text(d.get("label") or d["key"]) for d in dimensions]
    values = [d.get("score") for d in dimensions]
    count = len(labels)
    desc = "，".join(f"{name} {score(value)}" for name, value in zip(labels, values))
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="560" height="400" '
             'viewBox="0 0 560 400" role="img" text-anchor="middle" '
             'font-family="PingFang SC,Microsoft YaHei,sans-serif">',
             f'<title>{h(title)} · {record["audit_report"]["kind"].upper()}</title><desc>{h(desc)}</desc>']

    def point(i, radius):
        theta = 2 * math.pi * i / count
        return 280 + radius * math.sin(theta), 200 - radius * math.cos(theta)

    def polygon(series):
        return " ".join("%.2f,%.2f" % point(i, n * 1.28) for i, n in enumerate(series))

    if count < 3:
        return "".join(parts) + '<text x="280" y="200">维度不足，无法绘制雷达图</text></svg>'
    for n in range(20, 101, 20):
        parts.append(f'<polygon points="{polygon([n] * count)}" stroke="#d6dfe9" fill="none"/>')
    for i in range(count):
        x, y = point(i, 128)
        parts.append(f'<path d="M280,200 L{x:.2f},{y:.2f}" stroke="#d6dfe9"/>')
    if None not in values:
        parts.append(f'<polygon points="{polygon(values)}" stroke="#487ae0" stroke-width="3" '
                     'fill="#5084ea" fill-opacity=".14" stroke-linejoin="round"/>')
    for i, (label, number) in enumerate(zip(labels, values)):
        if number is not None:
            x, y = point(i, number * 1.28)
            parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="5" fill="#487ae0" stroke="white" stroke-width="2"/>')
        x, y = point(i, 166)
        if abs(x - 280) > 80:
            x = 280 + math.copysign(183, x - 280)
        name = label.split("：")[-1]
        if len(name) > 10:
            name = name[:9] + "…"
        parts.append(f'<text x="{x:.2f}" y="{y-4:.2f}" font-size="17" fill="#32445b">'
                     f'<title>{h(label)}</title>{h(name)}</text>'
                     f'<text x="{x:.2f}" y="{y+19:.2f}" font-size="21" font-weight="700" '
                     f'fill="#172942">{score(number)}</text>')
    return "".join(parts) + "</svg>"


def sections(report):
    """Use identical row order, columns and labels in the web and Excel views."""
    dims = {d["key"]: d.get("label") or d["key"] for d in report["dimensions"]}
    issues = report.get("issues") or []
    issue_columns = [
        ("优先级", 13), ("编号", 18), ("问题项", 35), ("证据", 46), ("影响网址", 48),
        ("整改建议", 47), ("验收条件", 41),
    ]
    issue_rows = [
        [r.get("priority"), r.get("id"), "\n".join(filter(None, (r.get("label"), r.get("description")))),
         r.get("evidence"), "\n".join(map(str, r.get("urls") or [])), r.get("recommendation"),
         r.get("acceptance_criteria")] for r in issues]
    if any(r.get("owner_team") for r in issues):
        issue_columns.append(("责任团队", 20))
        for row, issue in zip(issue_rows, issues):
            row.append(issue.get("owner_team"))
    yield "issues", "问题汇总", issue_columns, issue_rows
    checks = report.get("checks") or []
    columns = [("编号", 19), ("维度", 28), ("检查项", 34), ("满分", 11), ("状态", 14), ("证据", 49)]
    data = [[r.get("id"), dims.get(r.get("dimension"), r.get("dimension")), r.get("label"),
             r.get("max_points"), r.get("status"), r.get("evidence")] for r in checks]
    for field, label, width in (("earned_points", "已获分", 15), ("measured_points", "已测分", 15),
                                ("recommendation", "整改建议", 51)):
        if any(r.get(field) not in (None, "") for r in checks):
            columns.append((label, width))
            for row, item in zip(data, checks):
                row.append(item.get(field))
    yield "checks", "计分检查", columns, data
    yield "pages", "采样页面", (
        ("网址", 64), ("标题", 50), ("页面类型", 23), ("HTTP", 13), ("采集时间", 30), ("页面分数", 15),
    ), [(r.get("url"), r.get("title"), r.get("page_type"), r.get("status_code"), r.get("fetched_at"), r.get("score"))
        for r in report.get("pages") or []]
    yield "advisories", "辅助复核", (
        ("复核项", 42), ("状态", 18), ("说明", 89),
    ), [(r.get("label"), r.get("status"), r.get("evidence")) for r in report.get("advisories") or []]


def html_cell(column, value):
    if column in ("网址", "影响网址"):
        return "<br>".join(link(u) for u in text(value).splitlines())
    if column in ("状态", "优先级"):
        tone = value if value in ("P0", "P1", "P2", "pass", "fail", "partial", "unknown") else ""
        return f'<span class="tag {tone}">{h(LABELS.get(value, value))}</span>'
    return h(value) if column != "页面分数" else score(value)


def html_report(record, svg, tables):
    report = record["audit_report"]
    kind = report["kind"].upper()
    title, info, status, interval = summary(record)
    dims = []
    for d in report["dimensions"]:
        value = d.get("score")
        meter = (f'<span class="track"><span style="background:#5084ea;width:{value}%"></span></span>'
                 if value is not None else "<small>未计分</small>")
        dims.append(f'<tr><td>{h(d.get("label") or d["key"])}</td><td>{percent(d.get("weight"))}</td>'
                    f'<td>{meter}</td><td>{score(value)}</td></tr>')
    nav = []
    panels = []
    for key, label, columns, rows in tables:
        if not rows and key == "advisories":
            continue
        nav.append(f'<a href="#{key}">{label} <span class="count">{len(rows)}</span></a>')
        total_width = sum(width for _, width in columns)
        headers = "".join(f'<th style="width:{width/total_width:.2%}">{column}</th>' for column, width in columns)
        body = "".join("<tr>" + "".join(
            f'<td><div>{html_cell(col, value)}</div></td>' for (col, _), value in zip(columns, row)
        ) + "</tr>" for row in rows)
        if not rows:
            body = f'<tr><td colspan="{len(columns)}">暂无记录</td></tr>'
        panels.append(f'<section class="panel" id="{key}"><div class="section-head between">'
                      f'<h3>{label} <span class="count">{len(rows)}</span></h3><a href="#top">回到概览 ↑</a></div>'
                      f'<div class="scroll"><table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody>'
                      '</table></div></section>')
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{kind} 站点诊断 · {h(title)}</title><style>{STYLES.read_text(encoding="utf-8")}
.tabs{{flex-wrap:wrap;gap:0 20px}}.overview td:nth-child(2){{width:54px}}
.scroll td div{{white-space:pre-line;max-height:15rem;overflow:auto}}
.scroll th,.scroll td{{padding:12px 8px}}.scroll td:first-child .tag{{padding:2px 5px}}
@media(min-width:1200px){{.hero{{grid-template-columns:215px 1fr 33%}}.radar svg{{max-width:440px}}}}
@media screen{{#issues table,#checks table{{min-width:1140px}}}}
@media print{{.scroll td div{{max-height:none;overflow:visible}}.section-head a{{display:none}}}}
</style></head><body id="top">
<header class="bar"><b>站点诊断</b><span>{h(info)}</span></header>
<main><div class="head between"><h1>{h(title)}</h1>
<div class="badges"><span class="tag pass">{kind} 诊断</span><span class="tag accent">{h(report["scoring_version"])}</span></div>
</div><nav class="tabs">{"".join(nav)}</nav><div class="view">
<section class="panel hero"><aside class="stats"><div class="kicker">{kind} 综合评分 / 100</div>
<strong class="score">{score(report.get("score"))}</strong><b>{h(status)}</b>
<div>分数区间　{interval}</div><div class="mini"><div>证据覆盖<b>{percent(report.get("evidence_coverage"))}</b></div>
<div>采样页数<b>{h(report.get("sampled_pages"))}</b></div></div></aside>
<div class="brief"><h2>诊断维度与权重</h2><table class="overview"><tbody>{"".join(dims)}</tbody></table></div>
<aside class="radar"><h3>评分雷达图</h3>{svg}</aside></section>
{"".join(panels)}<p class="meta">分数仅反映本次采样的站内表现。缺少测量的维度保留空值。</p>
<p class="meta">{h(trace(report)) if trace(report) else ""}</p>
</div></main></body></html>"""


def workbook(path, record, tables):
    report = record["audit_report"]
    kind = report["kind"].upper()
    title, info, status, interval = summary(record)
    with xlsxwriter.Workbook(str(path), {"strings_to_formulas": False, "strings_to_urls": False,
                                        "constant_memory": True}) as book:
        def style(bg, color="#203950", size=10, bold=False, num="General"):
            return book.add_format(dict(font_name="Microsoft YaHei", font_size=size, font_color=color,
                                        bg_color=bg, bold=bold, text_wrap=True, num_format=num,
                                        indent=1, align="left", valign="vcenter"))

        navy = style("#102D49", "#FFFFFF", 15, True)
        header = style("#20536B", "#FFFFFF", 10, True)
        band = style("#E8EFF6", bold=True)
        numeric = style("#E1F6F0", "#006F65", 12, True, "0.00")
        pct = style("#F1F6FA", num="0.00%")
        normal = [style("#F2F7FA"), style("#FFFFFF")]
        priority = {"P0": style("#FFF0E8", "#952F17", bold=True),
                    "P1": style("#FFF2D8", "#8C5200", bold=True),
                    "P2": style("#E6F1FC", "#24588D", bold=True)}

        def sheet(name, widths, caption):
            ws = book.add_worksheet(name)
            ws.hide_gridlines(2)
            ws.set_landscape()
            ws.fit_to_pages(1, 0)
            ws.set_zoom(85)
            ws.set_tab_color("#00837A")
            for j, width in enumerate(widths):
                ws.set_column(j, j, width)
            ws.merge_range(0, 0, 0, len(widths)-1, caption, navy)
            ws.set_row(0, 38)
            return ws

        first = sheet("诊断概览", [42, 16, 16, 20, 21, 21, 21],
                      f'{kind} 网站诊断    /    {report["scoring_version"]}')
        first.merge_range("A2:G2", "", band)
        first.write_string("A2", title, band)
        first.merge_range("A3:G3", "", normal[0])
        first.write_string("A3", info, normal[0])
        first.write_row("A5", ["评分状态", "总分", "证据覆盖", "采样页数", "分数区间", "问题数", "计分检查数"], header)
        first.write_string("A6", status, band)
        first.write("B6", report.get("score"), numeric)
        first.write("C6", report.get("evidence_coverage"), pct)
        first.write_row("D6", [report.get("sampled_pages"), interval, len(report.get("issues") or []),
                               len(report.get("checks") or [])], band)
        first.write_row("A8", ["维度", "权重", "得分"], header)
        for row in (1, 2, 4, 5, 7):
            first.set_row(row, 31)
        names, values = [], []
        for i, dim in enumerate(report["dimensions"], 8):
            names.append(text(dim.get("label") or dim["key"]))
            values.append(dim.get("score"))
            first.write_string(i, 0, names[-1], normal[i % 2])
            first.write(i, 1, dim.get("weight"), pct)
            first.write(i, 2, values[-1], numeric)
            first.set_row(i, 42)
        if len(values) >= 3 and None not in values:
            chart = book.add_chart({"type": "radar", "subtype": "filled"})
            last = 7 + len(values)
            chart.add_series({"name": kind, "categories": ["诊断概览", 8, 0, last, 0],
                              "values": ["诊断概览", 8, 2, last, 2],
                              "categories_data": names, "values_data": values,
                              "line": {"color": "#487AE0", "width": 2},
                              "fill": {"color": "#5084EA", "transparency": 72}})
            chart.set_legend({"none": True})
            chart.set_y_axis({"min": 0, "max": 100, "major_unit": 20})
            chart.set_x_axis({"num_font": {"name": "Microsoft YaHei", "size": 9}})
            chart.set_size({"width": 580, "height": 335})
            first.insert_chart("D8", chart)
        else:
            first.merge_range("D8:G8", "部分维度缺少分数，已测点见 radar.svg。", band)
        if trace(report):
            n = max(16, 9 + len(values))
            first.merge_range(n, 0, n, 6, trace(report), normal[0])
            first.set_row(n, 42)

        for _, name, columns, rows in tables:
            ws = sheet(name, [width for _, width in columns], f"{kind}    /    {name}    /    {title}")
            ws.write_row(1, 0, [col for col, _ in columns], header)
            ws.set_row(1, 30)
            ws.freeze_panes(2, 1)
            ws.repeat_rows(0, 1)
            for i, row in enumerate(rows, 2):
                lines = 1
                for j, ((column, width), value) in enumerate(zip(columns, row)):
                    fmt = normal[i % 2]
                    if column == "优先级":
                        fmt = priority.get(value, fmt)
                    elif column == "状态":
                        value = LABELS.get(value, value)
                    if isinstance(value, str):
                        if len(value) > 3000:
                            value = value[:2980] + f"…（全文见 {kind.lower()}.json）"
                        size = sum(2 if east_asian_width(ch) in ("W", "F") else 1 for ch in value)
                        lines = max(lines, math.ceil(size / (width - 4)) + value.count("\n"))
                        ws.write_string(i, j, value, fmt)
                    else:
                        ws.write(i, j, value, fmt)
                ws.set_row(i, min(300, max(36, 16 * lines + 14)))
            if not rows:
                ws.write(2, 0, "暂无记录", normal[0])
            ws.autofilter(1, 0, max(2, len(rows)+1), len(columns)-1)


def generate(record, folder: Path):
    report = record["audit_report"]
    if report["kind"] not in ("seo", "geo", "sgeo"):
        raise ValueError("不支持的站点诊断类型")
    folder = Path(folder)
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise ValueError("报告目录非空，请指定新目录以保留历史结果")
    for row in (report, *report["dimensions"], *(report.get("pages") or [])):
        value = row.get("score")
        if value is not None and (type(value) not in (int, float) or not 0 <= value <= 100):
            raise ValueError("诊断分数超出范围")
    for ratio in (report.get("evidence_coverage"), *(d.get("weight") for d in report["dimensions"])):
        if ratio is not None and (type(ratio) not in (int, float) or not 0 <= ratio <= 1):
            raise ValueError("证据覆盖率或权重无效")
    sampled = report.get("sampled_pages")
    if sampled is not None and (type(sampled) is not int or sampled < 0):
        raise ValueError("采样页数无效")
    raw = json.dumps(record, ensure_ascii=False, allow_nan=False)
    tables = list(sections(report))
    svg = radar(record, report["dimensions"])
    html = html_report(record, svg, tables)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{report["kind"]}.json').write_text(raw, encoding="utf-8")
    (folder / "radar.svg").write_text(svg, encoding="utf-8")
    (folder / "report.html").write_text(html, encoding="utf-8")
    workbook(folder / "issues.xlsx", record, tables)
