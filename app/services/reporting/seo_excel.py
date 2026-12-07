"""Excel export for the SEO issue backlog and task URL inventory."""
from __future__ import annotations

from datetime import datetime
from io import BytesIO
import re
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import xlsxwriter

from app.core.exceptions import AppError
from app.services.audit.seo_rules import DIMENSION_NAMES
from app.services.reporting.site_pages import task_site_pages


PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
SEVERITY_LABELS = {"critical": "紧急", "high": "高", "medium": "常规", "low": "低"}
SOURCE_LABELS = {
    "discovery": "关键页发现",
    "seo_sample": "SEO 采样",
    "full_audit": "扩展采样",
    "sitemap": "Sitemap",
    "internal_link": "站内链接",
}
CATEGORY_LABELS = {
    "Technical SEO": "技术 SEO", "International SEO": "国际 SEO", "On-Page SEO": "页面 SEO",
    "Image SEO": "图片 SEO", "Content Quality": "内容质量", "Schema": "结构化数据",
    "Performance": "性能体验", "AI Search": "AI 搜索 / GEO", "Measurement": "数据衡量",
}
DIFFICULTY_LABELS = {"low": "低", "medium": "中", "high": "高"}
STATUS_LABELS = {"todo": "待处理", "in_progress": "处理中", "done": "已完成"}
RULE_STATUS_LABELS = {
    "pass": "通过",
    "partial": "部分达标",
    "fail": "未通过",
    "unknown": "待核验",
    "incomplete": "部分待核验",
    "na": "不适用",
    "review": "人工复核",
    "needs_input": "需提供目标词",
}
INDEXABILITY_LABELS = {
    "eligible": "可收录",
    "alternate": "规范替代",
    "blocked": "已阻断",
    "unknown": "待核验",
    "na": "不适用",
}
PAGE_TYPE_LABELS = {
    "homepage": "首页", "about": "关于页", "service": "服务页", "product": "产品页",
    "article": "文章页", "blog": "博客页", "case_study": "案例页", "page": "页面",
}
CHECK_LABELS = {
    "CHK-001": "Robots", "CHK-002": "站点地图", "CHK-003": "数据追踪",
    "CHK-004": "HTTPS", "CHK-005": "主域统一", "CHK-006": "URL 规范",
    "CHK-007": "结构化数据", "CHK-008": "HTTP 状态", "CHK-009": "移动适配",
    "CHK-010": "页面性能", "CHK-011": "多语言", "CHK-012": "索引指令",
    "CHK-013": "JS 渲染", "CHK-014": "页面标题", "CHK-015": "页面描述",
    "CHK-016": "标题层级", "CHK-017": "规范链接", "CHK-018": "语言声明",
    "CHK-019": "图片文本", "CHK-020": "内部链接", "CHK-021": "页面体量",
    "CHK-022": "图片加载", "CHK-023": "内容深度", "CHK-024": "内容可信度",
    "CHK-025": "内容引用", "CHK-026": "AI 可见性",
}


def _text(value, fallback="") -> str:
    return fallback if value is None or value == "" else str(value)


def _local_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo:
            parsed = parsed.astimezone(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)
        return parsed
    except (TypeError, ValueError):
        return None


def _format_indexability(value) -> str:
    if not isinstance(value, dict) or not value.get("status"):
        return "未记录"
    label = INDEXABILITY_LABELS.get(value["status"], str(value["status"]))
    detail = value.get("preferred_url") or ", ".join(value.get("reasons") or [])
    return f"{label}（{detail}）" if detail else label


def _format_rule_evidence(row: dict) -> str:
    items = row.get("evidence") or []
    if not items:
        return _text(row.get("note"), "-")
    parts = []
    for item in items[:4]:
        if not isinstance(item, dict):
            continue
        url = item.get("url") or item.get("profile") or ""
        reason = item.get("reason") or item.get("restriction") or item.get("probe") or item.get("signal") or ""
        val = item.get("value")
        tag = f"value={val:g}" if isinstance(val, (int, float)) else ("N/A" if item.get("na") else "待核验" if "value" in item else "")
        snippet = " ".join(part for part in (url, f"[{reason}]" if reason else "", tag) if part)
        if snippet:
            parts.append(snippet)
    return "；".join(parts) or _text(row.get("note"), "-")


def _safe_filename(task) -> str:
    domain = task.domain or urlparse(task.url).hostname or "site"
    safe_domain = re.sub(r"[^A-Za-z0-9._-]+", "-", domain).strip("-.") or "site"
    return f"{safe_domain}-seo-audit.xlsx"


def _workbook_formats(workbook):
    return {
        "title": workbook.add_format({"font_name": "Arial", "font_size": 15, "bold": True, "font_color": "#183F43"}),
        "meta": workbook.add_format({"font_name": "Arial", "font_size": 9, "font_color": "#7A8E92"}),
        "header": workbook.add_format({"font_name": "Arial", "font_size": 10, "bold": True, "font_color": "#FFFFFF", "bg_color": "#183F43", "align": "center", "valign": "vcenter", "border": 0}),
        "text": workbook.add_format({"font_name": "Arial", "font_size": 10, "font_color": "#405B61", "valign": "top", "text_wrap": True, "bottom": 1, "bottom_color": "#E7EDED"}),
        "center": workbook.add_format({"font_name": "Arial", "font_size": 10, "font_color": "#405B61", "align": "center", "valign": "top", "bottom": 1, "bottom_color": "#E7EDED"}),
        "date": workbook.add_format({"font_name": "Arial", "font_size": 10, "font_color": "#405B61", "num_format": "yyyy-mm-dd hh:mm:ss", "align": "center", "valign": "top", "bottom": 1, "bottom_color": "#E7EDED"}),
        "url": workbook.add_format({"font_name": "Arial", "font_size": 9, "font_color": "#287D72", "underline": True, "valign": "top", "text_wrap": True, "bottom": 1, "bottom_color": "#E7EDED"}),
        "p0": workbook.add_format({"font_name": "Arial", "font_size": 10, "bold": True, "font_color": "#B84C38", "bg_color": "#FDEBE7", "align": "center", "valign": "top", "bottom": 1, "bottom_color": "#E7EDED"}),
        "p1": workbook.add_format({"font_name": "Arial", "font_size": 10, "bold": True, "font_color": "#A96A28", "bg_color": "#FFF2E3", "align": "center", "valign": "top", "bottom": 1, "bottom_color": "#E7EDED"}),
        "p2": workbook.add_format({"font_name": "Arial", "font_size": 10, "bold": True, "font_color": "#687E7D", "bg_color": "#EEF4F3", "align": "center", "valign": "top", "bottom": 1, "bottom_color": "#E7EDED"}),
    }


def _write_sheet_header(sheet, title: str, context: str, headers: list[str], formats):
    sheet.hide_gridlines(2)
    sheet.write(1, 0, title, formats["title"])
    sheet.write(2, 0, context, formats["meta"])
    sheet.set_row(1, 24)
    sheet.set_row(4, 28)
    for col, header in enumerate(headers):
        sheet.write(4, col, header, formats["header"])
    sheet.freeze_panes(5, 0)


def build_seo_excel_export(task) -> tuple[bytes, str]:
    if task.status != "completed" or not task.result:
        raise AppError(409, "task is not completed yet")
    if task.task_type != "site_seo_audit":
        raise AppError(409, "Excel export is only available for site SEO audits")

    seo = task.result.get("seo") or {}
    discovery = task.result.get("discovery") or {}
    issues = sorted(
        seo.get("issues_table") or [],
        key=lambda item: (
            PRIORITY_ORDER.get(item.get("priority"), 99),
            SEVERITY_ORDER.get(item.get("severity"), 99),
            item.get("issue_id", ""),
        ),
    )
    checks = seo.get("coverage_checks") or []
    pages = task_site_pages(task)
    domain = discovery.get("domain") or task.domain or urlparse(task.url).hostname or task.url
    generated_at = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
    context = f"站点：{domain}    审计地址：{task.url}    导出时间：{generated_at}"

    output = BytesIO()
    workbook = xlsxwriter.Workbook(output, {
        "in_memory": True,
        "strings_to_formulas": False,
        "strings_to_urls": False,
    })
    workbook.set_properties({"title": f"{domain} SEO 审计", "subject": "问题清单与链接清单"})
    formats = _workbook_formats(workbook)

    issue_headers = ["序号", "问题类型", "检查事项", "优先级", "重要程度", "问题描述", "影响", "问题示例 / 证据", "建议", "负责人", "工作量", "实施难度", "状态"]
    issue_sheet = workbook.add_worksheet("问题清单")
    issue_sheet.set_tab_color("#183F43")
    _write_sheet_header(issue_sheet, "SEO 审计问题清单", context, issue_headers, formats)
    issue_sheet.set_column("A:A", 7)
    issue_sheet.set_column("B:B", 15)
    issue_sheet.set_column("C:C", 15)
    issue_sheet.set_column("D:E", 10)
    issue_sheet.set_column("F:I", 32)
    issue_sheet.set_column("J:J", 18)
    issue_sheet.set_column("K:M", 13)
    for row_index, issue in enumerate(issues, start=5):
        coverage = next((item for item in checks if item.get("summary") == issue.get("description")), {})
        check_item = issue.get("check_item") or CHECK_LABELS.get(coverage.get("id"), "站点检查")
        priority = _text(issue.get("priority"), "-")
        priority_format = formats.get(priority.lower(), formats["center"])
        values = [
            row_index - 4,
            CATEGORY_LABELS.get(issue.get("category"), _text(issue.get("category"), "-")),
            check_item,
            priority,
            SEVERITY_LABELS.get(issue.get("severity"), _text(issue.get("severity"), "-")),
            _text(issue.get("description"), "-"),
            _text(issue.get("seo_impact"), "-"),
            _text(issue.get("evidence"), "未记录"),
            _text(issue.get("recommendation"), "-"),
            _text(issue.get("owner_team"), "未分配"),
            _text(issue.get("estimated_effort"), "未评估"),
            DIFFICULTY_LABELS.get(issue.get("implementation_difficulty"), _text(issue.get("implementation_difficulty"), "未评估")),
            STATUS_LABELS.get(issue.get("status"), _text(issue.get("status"), "待处理")),
        ]
        issue_sheet.set_row(row_index, 56)
        for col, value in enumerate(values):
            cell_format = priority_format if col == 3 else formats["center"] if col in {0, 4, 10, 11, 12} else formats["text"]
            issue_sheet.write(row_index, col, value, cell_format)
    issue_last_row = max(5, 4 + len(issues))
    issue_sheet.autofilter(4, 0, issue_last_row, len(issue_headers) - 1)

    link_headers = ["序号", "页面类型", "页面标题", "URL", "内容字数", "状态码", "抓取时间", "响应耗时（ms）", "最终 URL", "发现来源", "收录资格"]
    link_sheet = workbook.add_worksheet("链接清单")
    link_sheet.set_tab_color("#6FA99D")
    _write_sheet_header(link_sheet, "站点链接清单", context, link_headers, formats)
    link_sheet.set_column("A:A", 7)
    link_sheet.set_column("B:B", 15)
    link_sheet.set_column("C:C", 30)
    link_sheet.set_column("D:D", 48)
    link_sheet.set_column("E:F", 11)
    link_sheet.set_column("G:G", 20)
    link_sheet.set_column("H:H", 15)
    link_sheet.set_column("I:I", 48)
    link_sheet.set_column("J:J", 15)
    link_sheet.set_column("K:K", 26)
    for row_index, page in enumerate(pages, start=5):
        fetched_at = _local_datetime(page.get("fetched_at"))
        status_code = page.get("status_code") if page.get("status_code") else "未采样"
        word_count = page.get("word_count") if page.get("word_count") is not None else "未记录"
        values = [
            row_index - 4,
            PAGE_TYPE_LABELS.get(page.get("page_type"), _text(page.get("page_type"), "页面")),
            _text(page.get("title"), "未记录"),
            _text(page.get("url"), "-"),
            word_count,
            status_code,
            fetched_at or "未记录",
            page.get("response_time_ms") if page.get("response_time_ms") is not None else "未记录",
            _text(page.get("final_url"), "未记录"),
            SOURCE_LABELS.get(page.get("discovery_source"), _text(page.get("discovery_source"), "未记录")),
            _format_indexability(page.get("indexability")),
        ]
        link_sheet.set_row(row_index, 36)
        for col, value in enumerate(values):
            cell_format = formats["date"] if col == 6 and fetched_at else formats["center"] if col in {0, 1, 4, 5, 7, 9} else formats["text"]
            if col in {3, 8} and isinstance(value, str) and value.startswith(("http://", "https://")):
                link_sheet.write_url(row_index, col, value, formats["url"], value)
            else:
                link_sheet.write(row_index, col, value, cell_format)
    link_last_row = max(5, 4 + len(pages))
    link_sheet.autofilter(4, 0, link_last_row, len(link_headers) - 1)

    rule_scores = seo.get("rule_scores") or {}
    advisories = seo.get("advisories") or []
    if rule_scores or advisories:
        score_range = seo.get("score_range") or {}
        version = _text(seo.get("scoring_version"), "-")
        overall = seo.get("overall_score")
        if overall is None:
            overall = score_range.get("score")
        coverage = seo.get("evidence_coverage")
        if coverage is None:
            coverage = score_range.get("evidence_coverage")
        if "min" in score_range and "max" in score_range:
            if score_range.get("provisional"):
                head = f"{overall:g}/100" if isinstance(overall, (int, float)) else "待核验"
                cov_part = f"，覆盖率 {coverage * 100:.1f}%" if isinstance(coverage, (int, float)) else ""
                score_text = f"{head}（暂定，区间 {score_range['min']:g}–{score_range['max']:g}{cov_part}）"
            else:
                val = overall if isinstance(overall, (int, float)) else score_range["min"]
                score_text = f"{val:g}/100"
        else:
            score_text = f"{_text(overall, '-')}/100"
        rule_context = f"{context}    评分版本：{version}    总分：{score_text}"
        rule_headers = ["维度", "检查细项", "得分", "基础满分", "状态", "已测 / 适用", "证据 / 核验说明"]
        rule_sheet = workbook.add_worksheet("评分细则")
        rule_sheet.set_tab_color("#287D72")
        _write_sheet_header(rule_sheet, "SEO 评分细则与辅助复核", rule_context, rule_headers, formats)
        rule_sheet.set_column("A:A", 18)
        rule_sheet.set_column("B:B", 24)
        rule_sheet.set_column("C:D", 11)
        rule_sheet.set_column("E:F", 13)
        rule_sheet.set_column("G:G", 56)
        row_index = 5
        for dim_key, rows in rule_scores.items():
            dim_label = DIMENSION_NAMES.get(dim_key, dim_key)
            for row in rows:
                values = [
                    dim_label,
                    _text(row.get("title"), _text(row.get("key"), "-")),
                    row.get("earned", 0),
                    row.get("max_points", 0),
                    RULE_STATUS_LABELS.get(row.get("status"), _text(row.get("status"), "-")),
                    f"{row.get('measured', 0)} / {row.get('applicable', 0)}",
                    _format_rule_evidence(row),
                ]
                rule_sheet.set_row(row_index, 40)
                for col, value in enumerate(values):
                    cell_format = formats["center"] if col in {2, 3, 4, 5} else formats["text"]
                    rule_sheet.write(row_index, col, value, cell_format)
                row_index += 1
        for item in advisories:
            values = [
                "辅助复核（不计分）",
                _text(item.get("title"), _text(item.get("key"), "-")),
                "-",
                0,
                RULE_STATUS_LABELS.get(item.get("status"), _text(item.get("status"), "-")),
                len(item.get("evidence") or []),
                _format_rule_evidence(item),
            ]
            rule_sheet.set_row(row_index, 40)
            for col, value in enumerate(values):
                cell_format = formats["center"] if col in {2, 3, 4, 5} else formats["text"]
                rule_sheet.write(row_index, col, value, cell_format)
            row_index += 1
        rule_sheet.autofilter(4, 0, max(5, row_index - 1), len(rule_headers) - 1)

    workbook.close()
    return output.getvalue(), _safe_filename(task)
