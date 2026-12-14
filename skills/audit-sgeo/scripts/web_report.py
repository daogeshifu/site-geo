"""Self-contained SGEO report. All scores and issue classifications come from the verified task."""
from collections import Counter
from datetime import datetime
from html import escape
from math import cos, pi, sin
from string import Template
from urllib.parse import urlsplit

from report import LABELS, OWNERS, SKILL, fact, score, status, title, trace

COLORS = dict(zip(OWNERS, ("#6693ed", "#52b98e", "#dba632", "#9975de", "#db697d", "#4faab6")))
AXIS_LABELS = {"技术SEO": "技术", "索引与站内架构": "索引", "渲染与内容提取": "渲染",
               "结构化数据与TDK": "结构化", "内容SEO与答案适配": "内容", "E-E-A-T与时效": "信任"}
KINDS = {"homepage": "首页", "product": "产品页", "service": "服务页", "category": "品类页",
         "documentation": "文档页", "article": "文章页", "case_study": "案例页", "contact": "联系页",
         "about": "关于我们", "faq": "常见问题", "comparison": "对比页", "other": "普通页面"}
NAMES = {
    "001": "HTTP 与 HTTPS", "002": "检索爬虫放行", "003": "访问挑战", "025": "服务器响应",
    "027": "移动端适配", "028": "HTML 体量", "029": "图片加载策略", "005": "导航与内链",
    "006": "站点地图", "007": "规范网址", "008": "索引与摘要", "024": "llms.txt",
    "026": "URL 规范", "009": "正文直出", "010": "关键信息载体", "031": "图片 Alt",
    "011": "渲染一致性", "021": "标题与描述", "022": "实体标识", "023": "结构化数据",
    "030": "多语言回指", "012": "主题与 H1", "013": "首段答案", "014": "标题层级",
    "015": "页面任务", "032": "正文去重", "016": "具体表达", "017": "发布主体",
    "018": "主张依据", "019": "时效与报价", "020": "跨页事实",
}


def h(value):
    return escape(str(value if value is not None else "—"))


def web_url(url):
    try:
        parsed = urlsplit(url)
        return parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None
    except (ValueError, TypeError):
        return False


def link(url):
    if web_url(url):
        return f'<a href="{h(url)}" rel="noopener noreferrer" target="_blank">{h(url)}</a>'
    return h(url)


def short(r):
    if "snapshot" in r:
        return r["label"].split("、")[0]
    return NAMES.get(r["id"].removeprefix("SGEO-"), r["label"])


def pct(n):
    return f"{n * 100:.2f}".rstrip("0").rstrip(".") + "%"


def dim_name(specs, key):
    return specs[key][0].split("：")[-1]


def kind(p):
    return KINDS.get(p["page_type"], p["page_type"])


def bar(value):
    return (f'<span class="track"><span style="width:{value}%"></span></span>'
            if value is not None else '<small>未计分</small>')


def tr(*values, attrs=""):
    return f'<tr {attrs}>' + "".join(f"<td>{v}</td>" for v in values) + "</tr>"


def radar(record, specs, *, inline=False):
    """Compact labels in the overview, full dimension names in the standalone SVG."""
    dims = record["sgeo"]["dimensions"]
    values = [dims[k]["score"] for k in specs]
    names = [dim_name(specs, k) for k in specs]
    cx, cy, radius = (150, 153, 91) if inline else (280, 201, 134)
    width, height = cx * 2, cy * 2
    positions = ([(150, 21), (262, 86), (262, 213), (150, 276), (38, 213), (38, 86)]
                 if inline else [(280, 23), (477, 119), (477, 268), (280, 369), (83, 268), (83, 119)])

    def point(i, n):
        angle = pi * i / 3
        return f"{cx+radius*n/100*sin(angle):.2f},{cy-radius*n/100*cos(angle):.2f}"

    def poly(nums):
        return " ".join(point(i, n) for i, n in enumerate(nums))

    desc = "，".join(f"{name} {score(value)}" for name, value in zip(names, values))
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}" role="img" aria-label="{h(desc)}" '
             'font-family="PingFang SC, Microsoft YaHei, sans-serif" text-anchor="middle">'
             f'<title>{h(title(record))} · SGEO {score(record["sgeo"]["score"])}</title><desc>{h(desc)}</desc>']
    if not inline:
        parts.append('<rect width="100%" height="100%" fill="white"/>')
    for n in range(100, 0, -20):
        parts.append(f'<polygon points="{poly([n]*6)}" stroke="#d6dfe9" fill="none"/>')
    for i in range(6):
        parts.append(f'<path d="M{cx},{cy} L{point(i,100)}" stroke="#d6dfe9"/>')
    if None not in values:
        parts.append(f'<polygon points="{poly(values)}" fill="#5084ea" fill-opacity=".12" '
                     'stroke="#487ae0" stroke-width="2.7" stroke-linejoin="round"/>')
    for i, (key, name, (x, y), value) in enumerate(zip(specs, names, positions, values)):
        if value is not None:
            a, b = point(i, value).split(",")
            parts.append(f'<circle cx="{a}" cy="{b}" r="4" fill="#487ae0" stroke="white" stroke-width="2"/>')
        label = score(value) if value is not None else ("待核验" if dims[key]["applicable_points"] else "不适用")
        limit = 4 if inline else 11
        caption = AXIS_LABELS.get(name, name) if inline else name
        if len(caption) > limit:
            caption = caption[:limit-1] + "…"
        parts.append(f'<text x="{x}" y="{y}" font-size="14" fill="#32445b">{h(caption)}<title>{h(name)}</title></text>'
                     f'<text x="{x}" y="{y+19}" font-size="{15 if inline else 18}" font-weight="700" fill="#172942">{label}</text>')
    if not inline and record.get("demo"):
        parts.append('<text x="55" y="388" font-size="12" fill="#935522">模拟示例</text>')
    return "".join(parts) + "</svg>"


def examples(observations, page_ids):
    parts = []
    for p, c in observations:
        anchor = page_ids[id(p)]
        parts.append(f'<div class="example"><a href="#page-{anchor}">第 {anchor} 页 · {h(kind(p))}</a>'
                     f'<small>{link(p["url"])}</small>{h(fact(c))}</div>')
    return "".join(parts)


def issue_row(r, page_ids):
    c, pri, pairs = r["check"], r["priority"], r["affected"]
    count = r["counts"]
    blocked = sum(bool(check["blocker"]) for _, check in pairs)
    label = {"P0": "阻断", "P1": "高", "P2": "常规"}[pri]
    detail = f'未通过 {count["fail"]} 页 · 部分通过 {count["partial"]} 页'
    if blocked:
        detail += f" · 阻断 {blocked} 页"
    return tr(f'<b>{h(r["label"])}</b><small>{h(r["name"])}</small><code>{r["id"]}</code>',
              f'<span class="priority {pri}">{pri}</span><small>重要程度 · {label}</small>',
              f'<b>影响 {len(pairs)} 页</b> / 已测 {r["tested"]} 页<small>{detail}</small>'
              f'<details><summary>查看逐页证据</summary>{examples(pairs, page_ids)}</details>',
              h(c["impact"]), h(c["recommendation"]) +
              f'<details><summary>验收 · {r["owner"]}</summary>{h(c["acceptance_criteria"])}</details>',
              attrs=f'id="issue-{r["id"]}" data-priority="{pri}" data-dimension="{r["dimension"]}"')


def rule_state(r):
    if "snapshot" in r:
        return r["snapshot"]["status"]
    if r["affected"]:
        return r["check"]["status"]
    if r["pending"]:
        return "unknown"
    return "pass" if r["tested"] else "na"


def rule_info(r):
    state = rule_state(r)
    counts = " · ".join(f"{LABELS[k]} {r['counts'][k]}" for k in ("pass", "partial", "fail", "unknown", "na")
                        if r["counts"][k])
    details = (r["affected"] or r["pending"] or
               [pair for pair in r["observations"] if pair[1]["status"] == "pass"])
    proof = h(fact(details[0][1])) if details and state != "na" else "—"
    jump = f'<a href="#issue-{r["id"]}">问题详情 ↗</a>' if r["affected"] else ""
    if r["pending"]:
        jump += ' <a href="#pending">待核验 ↗</a>'
    flag = '<small class="fail">涉及阻断</small>' if r["priority"] == "P0" else ""
    return tr(f'<code>{r["id"]}</code><small>{float(r["points"]):g} 分</small>', h(r["name"]), h(r["label"]),
              f'<span class="tag {state}">{LABELS[state]}</span>{flag}', counts + f"<small>{jump}</small>",
              proof, attrs=f'id="check-{r["id"]}"')


def cloud(rules):
    words = []
    for i, r in enumerate(rules):
        size = (14, 18, 22, 15, 21, 17, 13)[i % 7]
        wait = "wait" if rule_state(r) == "unknown" else ""
        words.append(f'<a class="{wait}" href="#check-{r["id"]}" style="--size:{size}px" '
                     f'title="{h(r["label"])} · {LABELS[rule_state(r)]}">{h(short(r))}</a>')
    return '<div class="cloud">' + ("".join(words) or "<small>暂无对应信号</small>") + "</div>"


def dimensions(s, specs, rows):
    chips, bars, cards, snapshots = [], [], [], []
    for key, (name, weight) in specs.items():
        d = s["dimensions"][key]
        v = d["score"]
        value = score(v)
        coverage = pct(d["evidence_coverage"]) if d["applicable_points"] else "不适用"
        tone = f'style="--tone:{COLORS[key]}"'
        caption = h(dim_name(specs, key))
        chips.append(f'<a href="#dim-{key}" {tone}><span class="dot">{caption}</span><b>{value}</b></a>')
        bars.append(tr(f'<span class="dot">{caption}</span>', pct(weight), bar(v), value, attrs=tone))
        points = " / ".join(f'{d[field]:g}' for field in ("earned_points", "measured_points", "applicable_points"))
        cards.append(f'<article class="card" id="dim-{key}" {tone}><div class="between"><b>{h(name)}</b>'
                     f'<span class="tag">{pct(weight)}</span></div><div class="scoreline"><b>{value}</b> / 100</div>'
                     f'<div class="mini"><div>检查项<b>{len(d["checks"])}</b></div>'
                     f'<div>证据覆盖<b>{coverage}</b></div></div><small>已获 / 已测 / 适用积分　{points}</small>'
                     f'<a href="#snapshot-{key}">查看本维度检查项 ↗</a></article>')
        checks = "".join(f'<div class="between"><a href="#check-{r["id"]}">{h(short(r))}</a>'
                         f'<span class="tag {rule_state(r)}">{LABELS[rule_state(r)]}</span></div>'
                         for r in rows if r["dimension"] == key)
        snapshots.append(f'<article class="card" id="snapshot-{key}"><h4>{h(name)}</h4>'
                         f'<small>维度分 {value} · 权重 {pct(weight)}</small>{checks}</article>')
    return dict(chips="".join(chips), bars="".join(bars), dimensions="".join(cards), snapshots="".join(snapshots))

def page_card(index, page, specs, lookup):
    metrics, body, findings, pending = [], [], 0, 0
    for key in specs:
        d = page["dimensions"][key]
        v = d["score"]
        caption = h(dim_name(specs, key))
        metrics.append(f'<div class="page-metric" style="--tone:{COLORS[key]}"><div class="between">'
                       f'{caption}<b>{score(v)}</b></div>{bar(v)}</div>')
        pairs = []
        for c in d["checks"]:
            if c.get("blocker") or c["status"] in ("fail", "partial"):
                findings += 1
                pairs.append((c, lookup[c["id"]]))
            elif c["status"] == "unknown":
                pending += 1
                pairs.append((c, lookup[c["id"]]))
        if pairs:
            left, right = [], []
            for c, r in pairs:
                text = "阻断" if c["blocker"] else LABELS[c["status"]]
                left.append(f'<p><a href="#check-{r["id"]}">{h(short(r))}</a> · {text}</p><small>{h(fact(c))}</small>')
                action = ("在相同地区和渲染条件下补测，保留原始证据。" if c["status"] == "unknown"
                          else c.get("recommendation") or r["check"]["recommendation"])
                right.append(f'<p><code>{r["id"]}</code> {h(action)}</p>')
            body.append(f'<div><b>{caption}</b>{"".join(left)}</div><div>{"".join(right)}</div>')
    state = "有阻断" if page.get("blockers") else "暂定评分" if page.get("status") == "provisional" else "页面总分"
    content = ('<div class="page-body"><h5>发现的问题与待核验记录</h5><h5>修复建议</h5>' + "".join(body) + '</div>'
               if body else '<p>未记录问题或待核验项。</p>')
    opened = " open" if index == 1 else ""
    return (f'<details class="page" id="page-{index}"{opened}><summary><div class="page-heading"><i>{index:02}</i>'
            f'<div class="label"><b>{h(kind(page))}</b>　<span class="tag">问题 {findings}</span> '
            f'<span class="tag">待核验 {pending}</span><small>{h(page["url"])}</small>'
            f'<small>{h(page.get("title") or "")}</small></div>'
            f'<div class="page-total"><small>{state}</small><b>{score(page["score"])}</b> / 100</div>'
            f'</div></summary><div class="page-metrics">{"".join(metrics)}</div>{content}</details>')


def inventory(pages, links):
    records = {}
    for i, p in enumerate(pages, 1):
        records.setdefault(p["url"].split("#")[0], (p, i, "SGEO 采样"))
    sampled = len(records)
    for item in links:
        records.setdefault(item["url"], (None, None, item["source"]))
    urls, ok = [], 0
    for url, (p, index, source) in records.items():
        if p is None:
            urls.append(tr(link(url), h(source), "未采样", "—", "—", "—", attrs='data-kind="pending"'))
            continue
        http = p.get("status_code")
        cls = "normal" if isinstance(http, int) and 200 <= http < 300 else (
            "error" if isinstance(http, int) and http >= 400 else "")
        ok += cls == "normal"
        meta = " · ".join(f'{label} {h(p[k])}' for k, label in
                          [("lang", "语言"), ("h1_count", "H1"), ("image_count", "图片"),
                           ("response_time_ms", "耗时 ms"), ("ttfb_ms", "TTFB ms"),
                           ("canonical", "Canonical"), ("final_url", "最终网址")]
                          if p.get(k) is not None)
        urls.append(tr(f'<b>{h(p.get("title") or kind(p))}</b><small>{link(url)}</small>'
                       f'<details><summary>抓取信息</summary>{meta or "未记录"}</details>',
                       h(source), h(http), h(p.get("word_count")), h(p.get("fetched_at")),
                       f'<a href="#page-{index}">{score(p["score"])} ↗</a>', attrs=f'data-kind="sampled {cls}"'))
    stats = "".join(f'<div>{name}<b>{n}</b></div>' for name, n in [
        ("链接总数", len(records)), ("已采样", sampled), ("HTTP 2xx", ok), ("未采样", len(records)-sampled)])
    note = ("本次任务提供的采样与发现链接，按网址去重。仅发现的页面不计入 SGEO 分数。" if links else
            "本次输入只提供采样记录。列表不代表站点的全部链接。")
    return dict(links="".join(urls), nlinks=len(records), link_stats=stats, link_note=note)


def platforms(rows):
    checks = next((r["observations"] for r in rows if r["id"] == "SGEO-002"), [])
    policies = [c["evidence"].get("policies") or {} for _, c in checks]
    names = sorted(set().union(*(p.keys() for p in policies if isinstance(p, dict))))
    blocks = []
    for name in names:
        yes = sum(p.get(name) is True for p in policies if isinstance(p, dict))
        no = sum(p.get(name) is False for p in policies if isinstance(p, dict))
        blocks.append(f'<div class="card"><b>{h(name)}</b><small>允许 {yes} 页 · 禁止 {no} 页 · '
                      f'未知 {len(checks)-yes-no} 页</small></div>')
    return "".join(blocks) or "本次未提供独立的爬虫策略证据。"


def actions(issues):
    risks, wins = [], []
    for i, r in enumerate(issues[:5], 1):
        pri = r["priority"]
        risks.append(f'<div class="action"><i>{i:02}</i><div><b><a href="#issue-{r["id"]}">{h(r["label"])}</a></b>'
                     f'影响 {len(r["affected"])} 页。{h(r["check"]["impact"])}</div><span class="tag {pri}">{pri}</span></div>')
        wins.append(f'<div class="action"><i>{i:02}</i><div><b>{r["owner"]} · {h(short(r))}</b>'
                    f'{h(r["check"]["recommendation"])}</div></div>')
    empty = '<p class="empty">本次没有已确认的整改项。</p>'
    return dict(risks="".join(risks) or empty, wins="".join(wins) or empty)


def overview(record, specs, issues, counts):
    s = record["sgeo"]
    cov = s["coverage"]
    scored = [(s["dimensions"][k]["score"], dim_name(specs, k)) for k in specs if s["dimensions"][k]["score"] is not None]
    summary = f'本次抽样 {len(s["pages"])} 页，覆盖 {len(cov["page_type_counts"])} 种页型。'
    if s["score"] is None:
        summary += "暂无可评分证据。"
    else:
        summary += f'站内就绪度为 {score(s["score"])} 分。'
        if len(scored) > 1 and max(scored)[0] != min(scored)[0]:
            best, low = max(scored), min(scored)
            summary += f'{best[1]}得分最高（{score(best[0])}），{low[1]}得分最低（{score(low[0])}）。'
    if s["pages"]:
        summary += f'已确认 {len(issues)} 类问题，涉及阻断的页面有 {cov["blocked_pages"]} 个。'
    if record.get("demo"):
        summary = "模拟示例使用合成页面，仅供查看报告样式。" + summary
    extra = record.get("report_context", {}).get("summary", {})
    if extra.get("llm_enhanced") and extra.get("summary"):
        return dict(summary=h(summary), mode="AI 增强版", interpret_title="AI 增强解读",
                    interpret=h(extra["summary"]))
    if issues:
        top = issues[0]
        note = (f'先处理「{short(top)}」，涉及 {len(top["affected"])} 个页面。'
                + top["check"]["recommendation"])
        if counts["P0"]:
            note = f'共有 {counts["P0"]} 项阻断。' + note
    else:
        note = "请先补充可用页面和逐页证据。" if not scored else "保持当前通过项，发布新版本后按相同范围复测。"
    if cov["unknown_checks"]:
        note += " 待核验项单独列出，补测后再确认分数。"
    return dict(summary=h(summary), mode="规则版", interpret_title="优先建议", interpret=h(note))


def html_report(record, specs, rows, issues):
    s = record["sgeo"]
    cov, pages = s["coverage"], s["pages"]
    context = record.get("report_context", {})
    ids = {id(p): i for i, p in enumerate(pages, 1)}
    lookup = {r["id"]: r for r in rows}
    priorities = Counter(r["priority"] for r in issues)
    pending = [r for r in rows if r["pending"]]
    passed = [r for r in rows if rule_state(r) == "pass"]
    risk = [r for r in rows if r["affected"] or r["pending"]]
    na = len(rows) - len(risk) - len(passed)
    queue = "".join(tr(r["id"], h(r["label"]), len(r["pending"]), examples(r["pending"], ids)) for r in pending)
    advisory = "".join(tr(h(a["title"]), h(LABELS.get(a["status"], a["status"])), h(a["note"]))
                       for a in s.get("advisories", []))
    monitoring = (s.get("auxiliary") or {}).get("continuous_monitoring")
    if monitoring:
        advisory += tr("持续观测", "不计分", h(monitoring))
    options = "".join(f'<option value="{k}">{h(v[0])}</option>' for k, v in specs.items())
    controls = "".join(f'<option value="{p}">{p}（{priorities[p]}）</option>' for p in ("P0", "P1", "P2"))
    site = urlsplit(record["url"]).hostname if web_url(record["url"]) else record["url"]
    stamp = record.get("completed_at")
    if stamp:
        try:
            stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00")).isoformat(" ", timespec="minutes")
        except (ValueError, AttributeError, TypeError):
            pass
    region = "　·　".join(str(v) for v in [site, record["country"], record["target_locale"],
                          stamp, "缓存结果" if record["cached"] else ""] if v)
    badges = "".join(f'<button class="tag {p}" data-filter="{p}">{p}　{priorities[p]}</button>'
                     for p in ("P0", "P1", "P2") if priorities[p])
    types = "　·　".join(f"{KINDS.get(k,k)} {v} 页" for k, v in cov["page_type_counts"].items())
    assets = SKILL / "assets"
    return Template((assets / "report.html").read_text(encoding="utf-8")).substitute(
        css=(assets / "report.css").read_text(encoding="utf-8"),
        javascript=(assets / "report.js").read_text(encoding="utf-8"),
        title=h(title(record)), site=h(site), version=h(s["scoring_version"]), score=score(s["score"]), status=h(status(s)),
        sample='<span class="tag demo">模拟示例</span>' if record.get("demo") else "",
        region=h(region), pages=len(pages), ntypes=len(cov["page_type_counts"]),
        coverage=pct(cov["evidence_coverage"]), bounds=" – ".join(map(score, s["score_range"])),
        blocked=h(cov["blocked_pages"]), pending=h(cov["unknown_checks"]),
        chart=radar(record, specs, inline=True),
        nrules_pending=len(pending), nissues=len(issues), controls=controls, options=options, badges=badges,
        issues="".join(issue_row(r, ids) for r in issues), empty="hidden" if issues else "",
        good=cloud(passed), risk=cloud(risk), scope=link(cov.get("scope") or record["url"]), types=h(types),
        rule_count=len(rows), checklist="".join(rule_info(r) for r in rows), trace=h(trace(record)),
        coverage_stats=f"{len(passed)} 项通过 · {len(issues)} 项待优化 · {len(pending)} 项含待核验页面 · {na} 项不适用",
        queue=queue or '<tr><td colspan="4">无待核验记录</td></tr>', advisory=advisory,
        bots=platforms(rows), has_pages="hidden" if pages else "",
        page_cards="".join(page_card(i, p, specs, lookup) for i, p in enumerate(pages, 1)),
        **inventory(pages, context.get("links", [])), **overview(record, specs, issues, priorities),
        **dimensions(s, specs, rows), **actions(issues),
    )
