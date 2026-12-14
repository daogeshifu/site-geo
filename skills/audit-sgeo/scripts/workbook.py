"""Editable Excel output with a native radar series and filterable evidence."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
from math import ceil
from unicodedata import east_asian_width

import xlsxwriter

from report import LABELS, compact, fact, pct, score, status, title, trace


def workbook(path, rec, specs, rows, issues):
    s = rec["sgeo"]
    cov = s["coverage"]
    with xlsxwriter.Workbook(str(path), {"strings_to_formulas": False, "strings_to_urls": False,
                                        "constant_memory": True}) as book:
        @lru_cache(None)
        def fmt(bg, color="#203950", size=10, bold=False, align="left", num="General"):
            return book.add_format(dict(font_name="Microsoft YaHei", font_size=size, bold=bold, align=align,
                                        valign="vcenter", text_wrap=True, bg_color=bg, font_color=color,
                                        indent=1 if align == "left" else 0, num_format=num))
        navy = fmt("#102D49", "#FFFFFF", 15, True)
        band = fmt("#E8EFF6", "#2D4E68", 10, True)
        head = fmt("#20536B", "#FFFFFF", 10, True)
        muted = fmt("#F1F6FA", "#435D73")
        warning = fmt("#FFF0E8", "#952F17", 11, True)
        emphasis = fmt("#E1F6F0", "#006F65", 15, True, "center")
        priorities = {"P0": warning, "P1": fmt("#FFF2D8", "#8C5200", 11, True),
                      "P2": fmt("#E6F1FC", "#24588D", 11, True)}

        def sheet(name, widths):
            ws = book.add_worksheet(name)
            ws.hide_gridlines(2)
            ws.set_landscape()
            ws.set_paper(8)
            ws.fit_to_pages(1, 0)
            ws.set_zoom(85)
            ws.set_tab_color("#00837A" if name in ("诊断概览", "问题汇总") else "#6392AC")
            for col, width in enumerate(widths):
                ws.set_column(col, col, width)
            return ws

        overview = sheet("诊断概览", [31, 11, 13, 16, 16, 16, 16, 16, 16])
        overview.merge_range("A1:I1", f"SGEO  网站六维诊断    /    {s['scoring_version']}", navy)
        overview.set_row(0, 38)
        overview.merge_range("A2:I2", "", band)
        overview.write_string("A2", title(rec), band)
        overview.set_row(1, 33)
        overview.merge_range("A3:I3", "", muted)
        overview.write_string("A3", "    ·    ".join(filter(None, [
            rec["country"], rec["target_locale"], rec["completed_at"], "缓存结果" if rec["cached"] else "",
            status(s), "分数区间 " + " – ".join(map(score, s["score_range"]))])), muted)
        overview.set_row(2, 26)
        counts = Counter(r["priority"] for r in issues)
        summary = [("A", "A", "SGEO 总分 / 100", s["score"] if s["score"] is not None else "—"),
                   ("B", "C", "证据覆盖率", pct(cov["evidence_coverage"])),
                   ("D", "E", "采样页 / 阻断页", f'{len(s["pages"])} / {cov["blocked_pages"]}'),
                   ("F", "G", "问题项 / 待核验记录", f'{len(issues)} / {cov["unknown_checks"]}'),
                   ("H", "I", "P0 / P1 / P2", " / ".join(str(counts[k]) for k in priorities))]
        for n in (5, 6):
            overview.set_row(n-1, 26 if n == 5 else 38)
            for a, b, caption, value in summary:
                val, style = (caption, head) if n == 5 else (value, emphasis)
                if a == b:
                    overview.write(f"{a}{n}", val, style)
                else:
                    overview.merge_range(f"{a}{n}:{b}{n}", val, style)
        overview.write_row("A8", ["诊断维度", "权重", "得分", "证据覆盖"], head)
        overview.set_row(7, 28)
        names, values = [], []
        for i, (key, (name, weight)) in enumerate(specs.items(), 8):
            d = s["dimensions"][key]
            names.append(name.split("：")[-1])
            values.append(d["score"])
            bg = "#F1F6FA" if i % 2 == 0 else "#FAFCFD"
            overview.set_row(i, 36)
            overview.write_string(i, 0, names[-1], fmt(bg, bold=True))
            overview.write(i, 1, weight, fmt(bg, align="center", num="0%" if round(weight, 2) == weight else "0.00%"))
            overview.write(i, 2, d["score"], fmt(bg, "#006F65", 12, True, "center", "0.00"))
            overview.write(i, 3, d["evidence_coverage"] if d["applicable_points"] else "不适用",
                           fmt(bg, align="center", num="0.00%"))
        if None not in values:
            chart = book.add_chart({"type": "radar", "subtype": "filled"})
            chart.add_series({"name": "SGEO", "categories": ["诊断概览", 8, 0, 13, 0],
                              "values": ["诊断概览", 8, 2, 13, 2],
                              "categories_data": names, "values_data": values,
                              "line": {"color": "#00776E", "width": 2},
                              "fill": {"color": "#31B9A8", "transparency": 65}})
            chart.set_legend({"none": True})
            chart.set_y_axis({"min": 0, "max": 100, "major_unit": 20, "num_font": {"size": 8}})
            chart.set_x_axis({"num_font": {"name": "Microsoft YaHei", "size": 9}})
            chart.set_chartarea({"border": {"none": True}})
            chart.set_size({"width": 570, "height": 310})
            overview.insert_chart("E8", chart, {"x_offset": 4})
        else:
            overview.merge_range("E15:I15", "维度缺分，请查看 radar.svg 的已测点。", muted)
        notes = [
            "优先复核  " + issues[0]["id"] + "　" + issues[0]["label"] if issues else "暂无已确认问题，请核对证据覆盖率。",
            "分数和权重均取自本次诊断结果，未测维度保留空白。收录、排名及 AI 引用需另行观测。",
            "先看「问题汇总」，再按规则编号核对「逐页证据」。待核验证据单列。对比复测时应保持版本、页型和网址一致。",
        ]
        if rec.get("audit_report"):
            notes.append(trace(rec))
        for i, note in enumerate(notes, 16):
            overview.set_row(i, 45 if i == 19 else 30)
            overview.merge_range(i, 0, i, 8, note, warning if i == 16 and counts["P0"] else muted)

        def grid(name, cols, records, freeze=2):
            widths = [w for _, w in cols]
            ws = sheet(name, widths)
            ws.set_row(0, 32)
            ws.merge_range(0, 0, 0, len(cols)-1, name + "    /    " + title(rec), navy)
            ws.write_row(1, 0, [k for k, _ in cols], head)
            ws.set_row(1, 30)
            ws.freeze_panes(2, freeze)
            ws.repeat_rows(0, 1)
            last = 1
            for idx, fields in enumerate(records, 2):
                last = idx
                bg = "#F2F7FA" if idx % 2 == 0 else "#FFFFFF"
                lines = 1
                for j, val in enumerate(fields):
                    if isinstance(val, str):
                        if len(val) > 3000:
                            val = val[:2980] + "…（原文见 sgeo.json）"
                        size = sum(2 if east_asian_width(ch) in ("W", "F") else 1 for ch in val)
                        lines = max(lines, ceil(size / (widths[j]-4)) + val.count("\n"))
                        ws.write_string(idx, j, val, priorities.get(val, fmt(bg)))
                    else:
                        ws.write(idx, j, val, fmt(bg))
                ws.set_row(idx, min(280, max(35, 17 * lines + 14)))
            if last == 1:
                ws.write(2, 0, "无记录", muted)
            ws.autofilter(1, 0, max(last, 2), len(cols)-1)

        def issue_data():
            for r in issues:
                page, c = r["affected"][0]
                yield [r["priority"], r["id"], r["label"], len(r["affected"]), r["tested"], len(r["pending"]),
                       fact(c), page["url"], r["check"]["recommendation"], r["owner"], r["check"]["impact"],
                       r["check"]["acceptance_criteria"], r["name"], "", ""]

        grid("问题汇总", [("优先级", 12), ("规则编号", 16), ("问题项", 33), ("影响页", 11), ("已核验页", 13),
             ("待核验页", 13), ("示例证据", 39), ("示例 URL", 43), ("整改建议", 57), ("建议责任方", 17),
             ("影响", 36), ("验收条件", 42), ("诊断维度", 26), ("计划日期", 16), ("复测结果", 30)], issue_data())
        grid("待核验", [("规则编号", 16), ("检查项", 39), ("页面类型", 19), ("URL", 50),
             ("缺失原因", 45), ("补测要求", 48)], (
            [r["id"], r["label"], p["page_type"], p["url"], fact(c),
             "对照原始 HTML 与浏览器渲染 DOM，记录正文、标题、链接和结构化数据差异。" if r["id"] == "SGEO-011"
             else "检查采集条件并重新执行该项，保留原始证据。"] for r in rows for p, c in r["pending"]))
        grid("逐页证据", [("规则编号", 16), ("状态", 15), ("URL", 47), ("页面类型", 20), ("检查项", 34),
             ("阻断", 11), ("原始系数", 14), ("HTTP", 12), ("最终 URL", 45), ("采集时间", 26),
             ("证据摘要", 42), ("原始证据节选", 83)], (
            [r["id"], LABELS[c["status"]], p["url"], p["page_type"], r["label"],
             "是" if c["blocker"] else "否", c.get("value"), p.get("status_code"), p["final_url"], p.get("fetched_at"),
             fact(c), compact(c["evidence"])] for r in rows for p, c in r["observations"]))
        grid("规则清单", [("规则编号", 16), ("维度", 34), ("检查项", 55), ("满分", 10), ("通过", 12),
             ("部分通过", 14), ("未通过", 12), ("待核验", 12), ("不适用", 12)], (
            [r["id"], r["name"], r["label"], float(r["points"]),
             *(r["counts"][k] for k in ("pass", "partial", "fail", "unknown", "na"))] for r in rows))
        grid("辅助复核", [("不计分项目", 47), ("状态", 19), ("复核说明", 95)], (
            [a["title"], LABELS.get(a["status"], a["status"]), a["note"]] for a in s.get("advisories", [])), 1)
