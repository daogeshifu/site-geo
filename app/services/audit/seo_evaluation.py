"""Evidence-based site SEO checks and their contributions to the 100-point score."""
from __future__ import annotations

from collections import defaultdict
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, SoupStrainer

from app.services.audit.geo import CHALLENGE_TITLE_RE, SOFT_404_TITLE_RE, _parse_http_link_header, main_document
from app.services.audit.seo_rules import ADVISORIES, RULES, WEIGHT_PERCENT
from app.utils.robots_parser import inspect_robot_path, parse_robots_extras, parse_robots_text
from app.utils.schema_extractor import (
    ARTICLE_LIKE_TYPES,
    ORGANIZATION_LIKE_TYPES,
    PRODUCT_LIKE_TYPES,
    _normalize_type_name,
    extract_schema_summary,
)
from app.utils.text_analyzer import contains_faq, has_question_headings, has_tldr_summary, is_answer_first
from app.utils.url_utils import detect_explicit_locale, normalize_url


UTILITY_PATH = re.compile(r"/(?:checkout|cart|login|log-in|sign-in|signin|account|my-account|wp-admin)(?:/|$)", re.I)
WORDS = re.compile(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+", re.UNICODE)
DEPENDENT = re.compile(r"^(?:这也|上述|如下|如上|该方法|其(?:中|次)|它[们的]?|this (?:also|means)|these (?:are|also)|it (?:is|has)|as (?:above|mentioned))", re.I)
REPETITION = re.compile(r"\b([^\W_]{3,}(?:\s+[^\W_]{3,}){0,2})(?:[ ,，]+\1){2,}\b", re.I)
PROFILE_HOSTS = {"linkedin.com", "facebook.com", "youtube.com", "instagram.com", "x.com", "twitter.com", "wikidata.org", "github.com", "crunchbase.com"}
BCP47_RE = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8})*$")
VIEWPORT_LOCK_RE = re.compile(r"user-scalable\s*=\s*(?:no|0)|maximum-scale\s*=\s*1(?:\.0+)?(?:\D|$)", re.I)
AI_SEARCH_CRAWLERS = ("OAI-SearchBot", "PerplexityBot", "Claude-SearchBot")
AI_MATRIX_ROLES = {
    "GPTBot": "training",
    "OAI-SearchBot": "search",
    "ChatGPT-User": "search",
    "ClaudeBot": "training",
    "Claude-SearchBot": "search",
    "PerplexityBot": "search",
    "Google-Extended": "training",
    "Applebot-Extended": "training",
}
AI_DIRECTIVE_AGENTS = {"oai-searchbot", "perplexitybot", "claude-searchbot", "chatgpt-user"}
AI_RESTRICTION_TOKENS = {"noai", "noimageai", "nosnippet"}


def absolute(base, href):
    if not href:
        return ""
    try:
        value = urljoin(base, href.strip())
        parsed = urlparse(value)
        if parsed.scheme in {"http", "https"} and parsed.hostname:
            return normalize_url(value)
    except (AttributeError, ValueError):
        pass
    return ""


def index_directives(soup, header):
    values = [tag.get("content", "") for tag in soup.select("meta[name]")
              if tag["name"].lower() in {"robots", "googlebot"}]
    agent = ""
    for piece in header.split(","):
        scoped = re.match(r"^\s*([\w*-]+):\s*(.*)", piece)
        if scoped and scoped[1].lower() not in {"max-snippet", "max-video-preview", "max-image-preview", "unavailable_after"}:
            agent, piece = scoped[1].lower(), scoped[2]
        if agent in {"", "*", "googlebot"}:
            values.append(piece)
    return {token for token in re.split(r"[,\s]+", " ".join(values).lower()) if token}


def _ai_index_restrictions(soup, header):
    """Detect AI indexing/snippet restrictions (noai, noimageai, nosnippet, max-snippet:0, AI-bot noindex)."""
    found = set()

    def scan(agent_name, raw_text):
        for token in re.split(r"[,\s]+", (raw_text or "").lower()):
            if not token:
                continue
            if token in AI_RESTRICTION_TOKENS or token == "max-snippet:0":
                found.add(f"{agent_name}:{token}" if agent_name not in {"", "*", "robots"} else token)
            elif agent_name in AI_DIRECTIVE_AGENTS and token in {"noindex", "none"}:
                found.add(f"{agent_name}:{token}")

    for tag in soup.select("meta[name]"):
        name = tag["name"].lower()
        if name in {"robots", "googlebot"} | AI_DIRECTIVE_AGENTS:
            scan(name, tag.get("content", ""))

    agent = ""
    for piece in (header or "").split(","):
        scoped = re.match(r"^\s*([\w*-]+):\s*(.*)", piece)
        if scoped and scoped[1].lower() not in {"max-snippet", "max-video-preview", "max-image-preview", "unavailable_after"}:
            agent, piece = scoped[1].lower(), scoped[2]
        if agent in {"", "*", "googlebot"} | AI_DIRECTIVE_AGENTS:
            scan(agent, piece)
    return found


class Page:
    def __init__(self, item, html=None):
        self.item = item
        self.url = normalize_url(item.final_url)
        raw_html = item.html if html is None else html
        self.soup, self.root, self.text = main_document(raw_html)
        soup = self.soup
        self.title = soup.title.get_text(" ", strip=True) if soup.title else ""
        meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
        self.description = (meta.get("content") or "").strip() if meta else ""
        viewport = soup.find("meta", attrs={"name": re.compile("^viewport$", re.I)})
        self.viewport = (viewport.get("content") or "").strip() if viewport else ""
        og_locale = soup.find("meta", attrs={"property": re.compile("^og:locale$", re.I)})
        self.og_locale = (og_locale.get("content") or "").strip().lower() if og_locale else ""
        self.all_headings = [(int(h.name[1]), h.get_text(" ", strip=True)) for h in self.root.select("h1, h2, h3, h4, h5, h6")]
        self.headings = [text for level, text in self.all_headings if level == 1]
        self.lang = (soup.html.get("lang") or "").strip().lower() if soup.html else ""
        self.kind = item.page_type
        self.words = WORDS.findall(self.text.casefold())[:16000]
        sample = self.words[:1200]
        self.shingles = set(zip(*(sample[i:] for i in range(5))))
        headers = {k.lower(): str(v) for k, v in item.response_headers.items()}
        self.directives = index_directives(soup, headers.get("x-robots-tag", ""))
        self.ai_restrictions = _ai_index_restrictions(soup, headers.get("x-robots-tag", ""))
        self.indexable = not ({"noindex", "none"} & self.directives)
        links = [dict(rel=" ".join(t.get("rel", [])), href=t.get("href"), hreflang=t.get("hreflang"))
                 for t in soup.select("link[rel]")]
        try:
            links.extend(_parse_http_link_header(headers.get("link", ""), self.url))
        except ValueError:
            pass
        self.canonicals = {absolute(self.url, t.get("href")) for t in links if "canonical" in (t.get("rel") or "").lower().split()}
        self.canonical = next(iter(self.canonicals)) if len(self.canonicals) == 1 else ""
        self.alternates = [(str(t["hreflang"]).lower(), absolute(self.url, t.get("href"))) for t in links
                           if t.get("hreflang") and "alternate" in (t.get("rel") or "").lower().split()]
        json_ld_blocks = [t.get_text(" ", strip=True) for t in soup.select('script[type="application/ld+json"]') if t.get_text(strip=True)]
        self.schema_types = {t.lower() for t in extract_schema_summary(json_ld_blocks)["types"]}
        microdata = set()
        for tag in soup.select("[itemscope][itemtype]"):
            for raw_type in str(tag.get("itemtype") or "").split():
                normalized_type = _normalize_type_name(raw_type).lower()
                if normalized_type:
                    microdata.add(normalized_type)
        for tag in soup.select("[typeof]"):
            for raw_type in str(tag.get("typeof") or "").split():
                normalized_type = _normalize_type_name(raw_type).lower()
                if normalized_type:
                    microdata.add(normalized_type)
        self.microdata_types = microdata
        self.mixed_content = []
        self.render_assets = []
        self.internal_anchors = []
        if raw_html:
            host = urlparse(self.url).netloc
            is_https = self.url.startswith("https://")
            raw_tags = BeautifulSoup(raw_html, "lxml", parse_only=SoupStrainer(["a", "script", "link", "img", "iframe", "video", "audio", "source"]))
            seen_mixed, seen_assets = set(), set()
            for tag in raw_tags:
                name = getattr(tag, "name", None)
                if not name:
                    continue
                if name == "a" and tag.get("href"):
                    href = str(tag.get("href") or "").strip()
                    if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                        continue
                    target = absolute(self.url, href)
                    if target and urlparse(target).netloc == host and not UTILITY_PATH.search(urlparse(target).path):
                        rel_tokens = {r.lower() for r in (tag.get("rel") or [])} if isinstance(tag.get("rel"), list) else {r.lower() for r in str(tag.get("rel") or "").split()}
                        self.internal_anchors.append((target, "nofollow" in rel_tokens))
                    continue
                if name == "link":
                    rels = {r.lower() for r in (tag.get("rel") or [])} if isinstance(tag.get("rel"), list) else {r.lower() for r in str(tag.get("rel") or "").split()}
                    if "stylesheet" not in rels:
                        continue
                    raw_ref = (tag.get("href") or "").strip()
                else:
                    raw_ref = (tag.get("src") or "").strip()
                if not raw_ref or raw_ref.startswith("data:"):
                    continue
                if is_https and raw_ref.lower().startswith("http://") and raw_ref not in seen_mixed and len(seen_mixed) < 10:
                    seen_mixed.add(raw_ref)
                    self.mixed_content.append(raw_ref)
                if name in {"link", "script", "img"} and len(seen_assets) < 12:
                    resolved = absolute(self.url, raw_ref)
                    if resolved and urlparse(resolved).netloc == host and resolved not in seen_assets:
                        seen_assets.add(resolved)
                        self.render_assets.append(resolved)
        self.soft_error = bool(CHALLENGE_TITLE_RE.search(self.title)
                               or (len(self.text) < 800 and SOFT_404_TITLE_RE.search(self.title))
                               or (len(self.text) < 400 and SOFT_404_TITLE_RE.search(" ".join(self.headings))))
        content_type = headers.get("content-type", "").lower()
        self.readable = bool(item.status_code == 200 and item.html and not item.error and not item.source_truncated
                             and (not content_type or "html" in content_type) and not self.soft_error)
        self.identity = self.canonical or self.url


def _put(results, key, url, value=None, *, na=False, **details):
    results[key].append({"url": url, "value": None if value is None else float(value), **({"na": True} if na else {}), **details})


def aggregate(observations, lang):
    cards, weighted = {}, {}
    dim_stats = []
    for dimension, rules in RULES.items():
        rows = []
        dim_earned = dim_measured = dim_applicable = 0.0
        for rule in rules:
            evidence = observations.get(rule.key, [])
            eligible = [item for item in evidence if not item.get("na")]
            known = [item["value"] for item in eligible if item["value"] is not None]
            na = bool(evidence) and not eligible
            count = max(1, len(eligible))
            if na:
                rule_applicable = rule_measured = rule_earned = rule_high = 0.0
            else:
                rule_applicable = float(rule.points)
                rule_measured = rule.points * len(known) / count
                rule_earned = rule.points * sum(known) / count
                rule_high = rule_earned + (rule_applicable - rule_measured)
            dim_applicable += rule_applicable
            dim_measured += rule_measured
            dim_earned += rule_earned
            status = (
                "na" if na
                else "unknown" if not known
                else "incomplete" if len(known) < count
                else "pass" if abs(rule_earned - rule_applicable) <= 1e-9
                else "fail" if rule_earned <= 1e-9
                else "partial"
            )
            # Preserve counterexamples first when a full audit has thousands of URLs.
            examples = sorted(evidence, key=lambda x: (x.get("na", False), x["value"] == 1, x["value"] is None))
            rows.append(dict(
                key=rule.key,
                title=rule.title if lang == "zh" else rule.english,
                max_points=rule.points,
                earned=round(rule_earned, 3),
                measured_points=round(rule_measured, 3),
                possible=round(rule_high, 3),
                status=status,
                measured=len(known),
                applicable=len(eligible),
                evidence=examples[:12],
            ))
        dim_stats.append(dict(
            dimension=dimension,
            weight=WEIGHT_PERCENT[dimension],
            earned=dim_earned,
            measured=dim_measured,
            applicable=dim_applicable,
        ))
        cards[dimension] = rows

    # Align total scoring with GEO / SGEO:
    # - Dimension score = earned_points / measured_points * 100 (None when unmeasured).
    # - Overall score = sum(dim_score * weight for measured dims) / sum(measured weights).
    # - Evidence coverage and score_range [lower, upper] expose any unverified gap.
    applicable_dims = [item for item in dim_stats if item["applicable"] > 0]
    total_weight = sum(item["weight"] for item in applicable_dims)
    measured_dims = [item for item in applicable_dims if item["measured"] > 0]
    measured_weight = sum(item["weight"] for item in measured_dims)

    if measured_weight > 0:
        estimated_score = round(
            sum((item["earned"] / item["measured"]) * item["weight"] for item in measured_dims) / measured_weight * 100,
            2,
        )
    else:
        estimated_score = None

    if total_weight > 0:
        coverage = round(
            sum(item["weight"] * item["measured"] / item["applicable"] for item in applicable_dims) / total_weight,
            4,
        )
        total_low = sum(
            item["weight"] * item["earned"] / item["applicable"] for item in applicable_dims
        ) / total_weight * 100
        total_high = sum(
            item["weight"] * (item["earned"] + item["applicable"] - item["measured"]) / item["applicable"]
            for item in applicable_dims
        ) / total_weight * 100
    else:
        coverage = 0.0
        total_low = 0.0
        total_high = 100.0

    for item in dim_stats:
        dim = item["dimension"]
        weight = item["weight"]
        dim_applicable = item["applicable"]
        dim_measured = item["measured"]
        dim_earned = item["earned"]
        is_measured = dim_applicable > 0 and dim_measured > 0
        raw_score = round(100 * dim_earned / dim_measured, 2) if is_measured else None
        effective_weight = round(weight / measured_weight, 4) if (is_measured and measured_weight > 0) else 0.0
        weighted_value = (
            round((dim_earned / dim_measured) * (weight / measured_weight) * 100, 3)
            if (is_measured and measured_weight > 0)
            else None
        )
        low_contrib = dim_earned * weight / dim_applicable if dim_applicable else 0.0
        high_contrib = (dim_earned + dim_applicable - dim_measured) * weight / dim_applicable if dim_applicable else float(weight)
        weighted[dim] = dict(
            raw_score=raw_score,
            raw_weight=weight / 100,
            normalized_weight=weight / 100,
            effective_weight=effective_weight,
            weighted_value=weighted_value,
            earned_points=round(dim_earned, 3),
            measured_points=round(dim_measured, 3),
            applicable_points=round(dim_applicable, 3),
            evidence_coverage=round(dim_measured / dim_applicable, 4) if dim_applicable else 1.0,
            lower_value=round(low_contrib, 3),
            possible_value=round(high_contrib, 3),
        )

    provisional = (total_high - total_low > 1e-8) or (measured_weight == 0)
    bounds = {
        "score": estimated_score,
        "min": round(total_low, 2),
        "max": round(total_high, 2),
        "provisional": provisional,
        "evidence_coverage": coverage,
    }
    return cards, weighted, bounds


def indexability(page, discovery):
    """Describe observed eligibility for the requested URL, independently of index inclusion."""
    if UTILITY_PATH.search(urlparse(page.item.url).path):
        return {"status": "na", "reasons": ["utility_page"]}
    paths = {page.item.url, page.url}
    access = [inspect_robot_path(discovery.robots, url, crawlers=["Googlebot"])["Googlebot"]
              if urlparse(url).netloc == urlparse(discovery.final_url).netloc else None for url in paths]
    reasons = []
    if False in access:
        reasons.append("robots_disallow")
    if page.item.status_code is not None and page.item.status_code != 200:
        reasons.append(f"http_{page.item.status_code}")
    if page.soft_error:
        reasons.append("soft_404_or_challenge")
    if page.readable and not page.indexable:
        reasons.append("noindex")
    if reasons:
        return {"status": "blocked", "reasons": reasons}
    if not page.readable or None in access or len(page.canonicals) > 1:
        return {"status": "unknown", "reasons": ["incomplete_or_conflicting_evidence"]}
    if page.url != normalize_url(page.item.url) or (page.canonical and page.canonical != page.url):
        return {"status": "alternate", "preferred_url": page.canonical or page.url}
    return {"status": "eligible", "reasons": []}


def _destination(url, lookup, discovery, *, require_self=True):
    target = lookup.get(url)
    same_host = urlparse(url).netloc == urlparse(discovery.final_url).netloc
    allowed = inspect_robot_path(discovery.robots, url, crawlers=["Googlebot"])["Googlebot"] if same_host else None
    if allowed is False:
        return False
    if not target:
        return None
    if target.item.status_code is not None and (target.item.status_code != 200 or target.soft_error or target.url != url or target.item.redirect_count):
        return False
    if not target.readable:
        return None
    if not target.indexable or (require_self and target.canonical != url):
        return False
    return allowed


def _profile(url):
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        path = parsed.path.strip("/")
        if host not in PROFILE_HOSTS or parsed.scheme not in {"http", "https"} or not path:
            return False
        if re.search(r"(?:^|/)(?:share|sharer|intent|watch|login|posts?|status|groups?|shorts|videos?|reel|company-login)(?:[./]|$)", path, re.I):
            return False
        if host == "linkedin.com":
            return bool(re.fullmatch(r"(?:company|school|showcase)/[^/]+", path))
        if host == "youtube.com":
            return bool(re.fullmatch(r"(?:@[^/]+|(?:channel|user|c)/[^/]+)", path))
        return len(path.split("/")) <= (2 if host in {"wikidata.org", "crunchbase.com"} else 1)
    except ValueError:
        return False


def _render_agreement(raw, rendered):
    def internal(page):
        urls = {absolute(page.url, t["href"]) for t in page.root.select("a[href]")}
        return {u for u in urls if u and urlparse(u).netloc == urlparse(page.url).netloc}

    left, right = set(raw.words), set(rendered.words)
    links, dom_links = internal(raw), internal(rendered)
    checks = {
        "title": raw.title == rendered.title, "description": raw.description == rendered.description,
        "canonical": raw.canonicals == rendered.canonicals, "indexable": raw.indexable == rendered.indexable,
        "schema": raw.schema_types == rendered.schema_types,
        "body": bool(left and right) and len(left & right) >= .8 * max(len(left), len(right)),
        "links": len(links & dom_links) >= .8 * max(len(links), len(dom_links)),
    }
    return sum(checks.values()) / len(checks), checks


def _page_checks(page, lookup, multilingual, discovery, results):
    item, url = page.item, page.url
    robots = discovery.robots
    allow = inspect_robot_path(robots, url, crawlers=["Googlebot", *AI_SEARCH_CRAWLERS])
    googlebot_allowed = allow.pop("Googlebot")
    has_sitemap_directive = bool(
        getattr(robots, "has_sitemap_directive", False)
        or (robots.raw_text and parse_robots_text(robots.raw_text)[1])
    )
    if googlebot_allowed is False:
        _put(results, "robots", url, False, blocked=True)
    elif googlebot_allowed is None:
        _put(results, "robots", url, None, reason="robots_unavailable")
    elif not robots.exists:
        if robots.status_code in (404, 410):
            _put(results, "robots", url, 0.5, robots_missing=True, status_code=robots.status_code)
        else:
            _put(results, "robots", url, None, reason="robots_unavailable", status_code=robots.status_code)
    else:
        blocked_assets = [
            asset for asset in page.render_assets
            if inspect_robot_path(robots, asset, crawlers=["Googlebot"])["Googlebot"] is False
        ]
        if blocked_assets:
            _put(results, "robots", url, 0.5, blocked_assets=blocked_assets[:5])
        elif not has_sitemap_directive:
            _put(results, "robots", url, 0.75, missing_sitemap_directive=True)
        else:
            _put(results, "robots", url, 1.0)
    for agent, access in allow.items():
        _put(results, "ai_fetch", url, access, crawler=agent)
    status = item.status_code
    http = None if status is None else 0 if status != 200 or page.soft_error else (1 if (item.redirect_count or 0) <= 1 else .5)
    _put(results, "http", item.url, http, status_code=status, redirects=item.redirect_count, soft_error=page.soft_error)
    if not page.readable:
        for key in ("index", "canonical", "mobile", "lang", "h1", "title", "description", "alt", "depth", "unique", "passages", "size", "image_load", "answer"):
            _put(results, key, url, reason="source_unavailable")
        if multilingual:
            _put(results, "hreflang", url, reason="source_unavailable")
        return
    _put(results, "index", url, page.indexable, directives=sorted(page.directives))
    if page.ai_restrictions:
        _put(results, "ai_fetch", url, False, restriction="ai_index_directive", directives=sorted(page.ai_restrictions))
    canonical_ok = _destination(page.canonical, lookup, discovery) if page.canonical else False
    if canonical_ok and page.canonical != url:
        target = lookup[page.canonical]
        canonical_ok = bool(page.shingles and target.shingles and
                            len(page.shingles & target.shingles) >= .85 * len(page.shingles | target.shingles))
    _put(results, "canonical", url, canonical_ok, declared=sorted(page.canonicals))
    viewport_ok = bool(page.viewport and "width=device-width" in page.viewport.lower())
    zoom_blocked = bool(page.viewport and VIEWPORT_LOCK_RE.search(page.viewport))
    _put(results, "mobile", url, 1.0 if (viewport_ok and not zoom_blocked) else 0.5 if viewport_ok else 0.0,
         signal="viewport", viewport=page.viewport or None, zoom_blocked=zoom_blocked)
    valid_lang = bool(page.lang and BCP47_RE.fullmatch(page.lang))
    self_hreflangs = {code for code, target in page.alternates if target == url and code != "x-default"}
    lang_conflicts = []
    if valid_lang:
        base_page_lang = page.lang.split("-")[0]
        if any(code.split("-")[0] != base_page_lang for code in self_hreflangs):
            lang_conflicts.append("hreflang_mismatch")
        if page.og_locale and page.og_locale.replace("_", "-").split("-")[0] != base_page_lang:
            lang_conflicts.append("og_locale_mismatch")
    _put(results, "lang", url, 1.0 if (valid_lang and not lang_conflicts) else 0.5 if valid_lang else 0.0,
         lang=page.lang or None, conflicts=lang_conflicts)
    if multilingual:
        languages = set()
        alternatives = page.alternates
        self_tags = {code for code, target in alternatives if target == url and code != "x-default"}
        has_x_default = any(c == "x-default" and t for c, t in alternatives)
        _put(results, "hreflang", url, bool(self_tags and any(t and t != url and c != "x-default" for c, t in alternatives)),
             self_tags=sorted(self_tags), has_x_default=has_x_default)
        for code, target in alternatives:
            valid = bool(re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*|x-default", code) and target and code not in languages)
            languages.add(code)
            reachable = _destination(target, lookup, discovery)
            value = False if not valid else reachable
            if value:
                language = lookup[target].lang.split("-")[0]
                if code != "x-default" and language and code.split("-")[0] != language:
                    value = False
                elif target != url:
                    value = any((lang, url) in lookup[target].alternates for lang in self_tags)
            _put(results, "hreflang", url, value, language=code, target=target)
    else:
        _put(results, "hreflang", url, na=True, reason="single_language_sample")
    non_empty_h1 = [text for text in page.headings if text]
    empty_headings = sum(1 for _, text in page.all_headings if not text)
    heading_levels = [level for level, text in page.all_headings if text]
    skipped_levels = [f"h{prev}->h{curr}" for prev, curr in zip(heading_levels, heading_levels[1:]) if curr - prev > 1]
    h1_valid = len(page.headings) == 1 and len(non_empty_h1) == 1
    h_score = 0.0 if not h1_valid else (0.5 if skipped_levels or empty_headings else 1.0)
    _put(results, "h1", url, h_score, count=len(page.headings), skipped_levels=skipped_levels[:3], empty_headings=empty_headings)
    images = [tag for tag in page.root.select("img") if tag.get("role") not in {"presentation", "none"}
              and not (str(tag.get("width") or "").strip() == "1" and str(tag.get("height") or "").strip() == "1")]
    missing_link_image_alt = 0
    for anchor in page.root.select("a[href]"):
        if anchor.get_text(strip=True) or (anchor.get("aria-label") or "").strip() or (anchor.get("title") or "").strip():
            continue
        linked_imgs = anchor.select("img")
        if linked_imgs and not any((img.get("alt") or "").strip() for img in linked_imgs):
            missing_link_image_alt += 1
    covered = sum(bool((tag.get("alt") or "").strip()) for tag in images)
    if images:
        alt_ratio = covered / len(images)
        if missing_link_image_alt:
            alt_ratio = min(alt_ratio, 0.5) if covered else 0.0
        _put(results, "alt", url, alt_ratio, covered=covered, images=len(images), missing_link_image_alt=missing_link_image_alt)
    elif missing_link_image_alt:
        _put(results, "alt", url, 0.0, covered=0, images=0, missing_link_image_alt=missing_link_image_alt)
    else:
        _put(results, "alt", url, na=True, covered=0, images=0)
    if images:
        dim_count = sum(
            bool((tag.get("width") and tag.get("height")) or ("aspect-ratio" in (tag.get("style") or "").lower()))
            for tag in images
        )
        dim_ratio = dim_count / len(images)
        hero_indices = {idx for idx, tag in enumerate(images) if (tag.get("fetchpriority") or "").lower() == "high"} or {0}
        hero_imgs = [images[idx] for idx in sorted(hero_indices)]
        below_fold = [images[idx] for idx in range(len(images)) if idx not in hero_indices]
        hero_lazy_misused = sum((tag.get("loading") or "").lower() == "lazy" for tag in hero_imgs)
        if below_fold:
            below_lazy_ratio = sum((tag.get("loading") or "").lower() == "lazy" for tag in below_fold) / len(below_fold)
            lazy_score = below_lazy_ratio * (0.5 if hero_lazy_misused else 1.0)
        else:
            below_lazy_ratio = None
            lazy_score = 0.0 if hero_lazy_misused else 1.0
        _put(results, "image_load", url, round((lazy_score + dim_ratio) / 2, 3), images=len(images),
             dimension_ratio=round(dim_ratio, 2),
             below_fold_lazy_ratio=None if below_lazy_ratio is None else round(below_lazy_ratio, 2),
             hero_lazy_misused=hero_lazy_misused)
    else:
        _put(results, "image_load", url, na=True, images=0)
    paragraphs = [t.get_text(" ", strip=True) for t in page.root.select("p") if t.get_text(strip=True)]
    eligible = [p for p in paragraphs if len(WORDS.findall(p)) >= 8]
    dependent = [p for p in eligible if DEPENDENT.search(p)]
    independent = len(eligible) - len(dependent)
    narrative = page.kind in {"article", "service", "case_study", "documentation", "blog"}
    _put(results, "passages", url, independent / len(eligible) if eligible else 0 if narrative else None,
         na=not eligible and not narrative, paragraphs=len(eligible), independent=independent,
         examples=[p[:150] for p in dependent[:2]])
    if page.kind == "contact":
        _put(results, "answer", url, na=True, reason="contact_page")
    else:
        heading_dicts = [{"level": f"h{level}", "text": text} for level, text in page.all_headings if text]
        ans_first = is_answer_first(page.text, locale=page.lang)
        qa_signal = contains_faq(page.text, heading_dicts, locale=page.lang) or has_question_headings(heading_dicts)
        tldr_signal = has_tldr_summary(page.text, heading_dicts, locale=page.lang)
        ans_score = (1.0 if ans_first and (qa_signal or tldr_signal)
                     else 0.75 if ans_first or (qa_signal and tldr_signal)
                     else 0.5 if qa_signal or tldr_signal else 0.0)
        _put(results, "answer", url, ans_score, answer_first=ans_first, qa_or_faq=qa_signal, tldr=tldr_signal)
    target_length = {"article": 400, "service": 200, "product": 100, "contact": 30}.get(page.kind, 100)
    has_specs = page.kind == "product" and bool(page.root.select_one("table tr, dl dd, ul li"))
    depth = min(1, len(page.words) / target_length)
    _put(results, "depth", url, max(depth, .75 if has_specs else 0), words=len(page.words), template=page.kind, specifications=has_specs)
    _put(results, "size", url, len(item.html) <= 250000, characters=len(item.html))


def _cross_page(pages, results):
    labels = defaultdict(set)
    groups = defaultdict(list)
    for p in pages:
        if p.readable:
            for key in ("title", "description"):
                labels[key, p.lang, getattr(p, key).casefold()].add(p.identity)
            groups[p.lang, p.kind].append(p)
    for group in groups.values():
        # Use exact matches across the entire group and a bounded peer set for fuzzy matching.
        exact = defaultdict(set)
        for p in group:
            exact[tuple(p.words)].add(p.identity)
        for p in group:
            for key in ("title", "description"):
                value = getattr(p, key).casefold()
                peers = labels[key, p.lang, value] - {p.identity}
                _put(results, key, p.url, bool(value and not peers), text=getattr(p, key)[:180], duplicate_urls=sorted(peers)[:3])
            matches = exact[tuple(p.words)] - {p.identity} if p.words else set()
            peers = [other for other in group[:32] if p.identity != other.identity]
            for other in peers:
                if not p.shingles or not other.shingles:
                    continue
                similarity = len(p.shingles & other.shingles) / len(p.shingles | other.shingles)
                if similarity >= .85:
                    matches.add(other.url)
            value = False if matches else True if peers and p.words else None
            _put(results, "unique", p.url, value, matched_urls=sorted(matches)[:3], peers_compared=len(peers))


def _advisories(pages, measurement, discovery, schema, keywords, lang):
    findings = defaultdict(list)
    for p in pages:
        if not p.readable:
            continue
        terms = keywords.get(p.item.url) or keywords.get(p.url) or keywords.get(urlparse(p.url).path) or []
        frequent = []
        for term in terms:
            query = term.strip().casefold()
            if not query:
                continue
            # Word boundaries for Latin text, substrings for CJK.
            pattern = re.escape(query) if re.search(r"[\u3400-\u9fff]", query) else r"(?<!\w)" + re.escape(query) + r"(?!\w)"
            count = len(re.findall(pattern, p.text.casefold()))
            findings["keywords"].append(dict(url=p.url, term=term, title=bool(re.search(pattern, p.title.casefold())),
                                             h1=bool(re.search(pattern, " ".join(p.headings).casefold())), body_count=count))
            if count >= 4 and count * max(1, len(WORDS.findall(query))) >= .08 * len(p.words):
                frequent.append(term)
        repeat = REPETITION.search(p.text[:50000])
        findings["stuffing"].append(dict(url=p.url, repeated_phrase=repeat[1] if repeat else None, frequent_targets=frequent))
        # Check footer and navigation links as well as main content.
        raw = BeautifulSoup(p.item.html, "lxml", parse_only=SoupStrainer("a"))
        profiles = {absolute(p.url, tag.get("href")) for tag in raw.select("a[href]")}
        for link in sorted(filter(_profile, profiles))[:10]:
            findings["profiles"].append(dict(url=p.url, profile=link, source="link"))
    for link in filter(_profile, schema.same_as):
        findings["profiles"].append(dict(url=discovery.final_url, profile=link, source="sameAs"))
    for url, data in measurement.items():
        overlay = data.get("overlay")
        if overlay and overlay.get("samples"):
            ratio = overlay.get("peak_ratio", 0)
            findings["overlay"].append(dict(url=url, large_overlay=ratio > .30, window_seconds=3, **overlay))
    if discovery.llms.status_code is not None:
        findings["llms"].append(dict(url=discovery.llms.url, found=discovery.llms.exists, status_code=discovery.llms.status_code))
    repetition_count = sum(bool(v["repeated_phrase"] or v["frequent_targets"]) for v in findings["stuffing"])
    overlay_count = sum(v["large_overlay"] for v in findings["overlay"])
    profile_count = len({v["profile"] for v in findings["profiles"]})
    summaries = {
        "keywords": (f"共核对 {len(findings['keywords'])} 个页面与目标词组合。", f"{len(findings['keywords'])} page/keyword pairs checked."),
        "stuffing": (f"发现 {repetition_count} 个样本存在重复词线索。",
                     f"{repetition_count} sampled pages contain repetition signals."),
        "overlay": (f"首屏前三秒内，{overlay_count} 个样本出现超过视口 30% 的遮挡。",
                    f"{overlay_count} samples had an overlay covering over 30% of the viewport in the first three seconds."),
        "profiles": (f"发现 {profile_count} 个候选主页，平台归属需人工核验。",
                     f"{profile_count} candidate profiles; verify ownership manually."),
        "llms": ("已记录该可选文件的 HTTP 状态。", "HTTP status recorded for this optional file."),
    }
    output = []
    for rule in ADVISORIES:
        evidence = findings[rule.key]
        status = "review" if evidence else "unknown"
        if rule.key == "keywords" and not keywords:
            status = "needs_input"
        if rule.key == "stuffing":
            evidence.sort(key=lambda v: not (v["repeated_phrase"] or v["frequent_targets"]))
        if rule.key == "overlay":
            evidence.sort(key=lambda v: -v["peak_ratio"])
        if not evidence and rule.key != "profiles":
            note = rule.description if lang == "zh" else rule.english
        else:
            note = summaries[rule.key][0 if lang == "zh" else 1]
        output.append(dict(key=rule.key, title=rule.title if lang == "zh" else rule.english, note=note, status=status, evidence=evidence[:15]))
    return output


def evaluate(pages, measurement, discovery, technical, content, schema, variants, keywords, lang, target_pages=()):
    results = defaultdict(list)
    lookup = {}
    for p in [*target_pages, *pages]:
        lookup[p.url] = p
        lookup[normalize_url(p.item.url)] = p
    pages = [p for p in pages if not UTILITY_PATH.search(urlparse(p.item.url).path)]
    languages = {p.lang for p in pages if p.lang}
    locale_paths = {detect_explicit_locale(target) for u in discovery.sitemap.discovered_urls
                    if (target := absolute(discovery.final_url, u))}
    locale_paths.discard(None)
    multilingual = bool(any(p.alternates for p in pages) or discovery.homepage.hreflang or len(languages) > 1 or len(locale_paths) > 1)
    for p in pages:
        _page_checks(p, lookup, multilingual, discovery, results)
        ms = p.item.response_time_ms
        latency = None if ms is None or ms < 0 or not p.readable else next((v for t, v in [(300, 1), (800, .75), (1500, .5)] if ms <= t), .25)
        _put(results, "latency", p.url, latency, response_time_ms=ms)
        if p.item.url in measurement:
            data = measurement[p.item.url]
            rendered = data.get("rendered")
            if rendered and p.readable:
                dom = Page(p.item, rendered)
                if not dom.soft_error and dom.text:
                    value, comparison = _render_agreement(p, dom)
                    _put(results, "render", p.url, value, matches=comparison)
                else:
                    _put(results, "render", p.url, reason="rendered_target_unverified")
            else:
                _put(results, "render", p.url, reason=data.get("render_note", "browser_evidence_unavailable"))
            if p.readable:
                usability = data.get("mobile_usability")
                if isinstance(usability, dict):
                    no_overflow = not usability.get("horizontal_overflow")
                    font_px = usability.get("body_font_px")
                    font_ok = 1.0 if font_px is None or font_px >= 14 else 0.5 if font_px >= 12 else 0.0
                    tap_checked = usability.get("tap_targets_checked") or 0
                    tap_small = usability.get("small_tap_targets") or 0
                    tap_ok = 1.0 if not tap_checked else max(0.0, 1.0 - tap_small / tap_checked)
                    _put(results, "mobile", p.url, round((float(no_overflow) + font_ok + tap_ok) / 3, 3),
                         signal="mobile_layout", **usability)
                else:
                    _put(results, "mobile", p.url, None, signal="mobile_layout",
                         reason=data.get("render_note", "browser_evidence_unavailable"))
            for strategy in ("mobile", "desktop"):
                value, details = data.get(strategy, (None, {"reason": "field_data_unavailable"}))
                _put(results, "cwv_" + strategy, p.url, value, **details)
    _cross_page(pages, results)
    site = discovery.final_url
    sitemap = discovery.sitemap
    if not sitemap.exists or sitemap.invalid_xml:
        value = False if sitemap.invalid_xml or sitemap.status_code in (404, 410) else None
        _put(results, "sitemap", sitemap.url or site, value, status_code=sitemap.status_code, invalid_xml=sitemap.invalid_xml)
    else:
        sampled = [u for u in dict.fromkeys(sitemap.discovered_urls) if u in lookup]
        for url in sampled:
            _put(results, "sitemap", url, _destination(url, lookup, discovery))
        dirty_urls = [
            u for u in sitemap.discovered_urls[:50]
            if not u.startswith("https://") or "?" in u or "#" in u or u.lower() != u
        ]
        if dirty_urls:
            _put(results, "sitemap", sitemap.url or site, False, reason="dirty_or_non_https_urls", sample_urls=dirty_urls[:5])
        if not sampled:
            _put(results, "sitemap", sitemap.url or site, None if sitemap.discovered_urls else False, reason="no_sampled_entries")
    _put(results, "transport", site, site.startswith("https://"))
    for key, value in variants.items():
        if isinstance(value, dict):
            _put(results, "transport", site, value.get("value"), probe=key,
                 **{k: v for k, v in value.items() if k != "value"})
        else:
            _put(results, "transport", site, value, probe=key)
    https_pages = [p for p in pages if p.readable and p.url.startswith("https://")]
    if https_pages:
        mixed_hits = [(p.url, p.mixed_content[:3]) for p in https_pages if p.mixed_content]
        if mixed_hits:
            for page_url, assets in mixed_hits[:5]:
                _put(results, "transport", page_url, False, probe="mixed_content", mixed_urls=assets)
        else:
            _put(results, "transport", site, True, probe="mixed_content")

    # Full AI crawler access matrix (transparent evidence; training bots are never scored).
    robots_signals = dict(getattr(discovery.robots, "content_signals", None) or {})
    if not robots_signals and discovery.robots.raw_text:
        robots_signals, _ = parse_robots_extras(discovery.robots.raw_text)
    if robots_signals.get("search") == "no" or robots_signals.get("ai-input") == "no":
        _put(results, "ai_fetch", discovery.robots.url or site, False,
             restriction="content_signal", content_signals=robots_signals)
    matrix_access = inspect_robot_path(discovery.robots, site, crawlers=list(AI_MATRIX_ROLES))
    _put(results, "ai_fetch", discovery.robots.url or site, na=True, signal="crawler_matrix",
         matrix={bot: {"allowed": matrix_access.get(bot), "role": role} for bot, role in AI_MATRIX_ROLES.items()},
         content_signals=robots_signals)

    # These components already have their own evidence extraction in the shared modules.
    readable_pages = [p for p in pages if p.readable]
    if readable_pages:
        for key, score in (("editorial", content.content_score), ("experience", content.experience_score),
                           ("expertise", content.expertise_score), ("authority", content.authoritativeness_score),
                           ("trust", content.trustworthiness_score)):
            _put(results, key, site, score / 100, component_score=score)
        cf = content.findings
        _put(results, "links", site, cf["average_link_context_score"] / 100 if "average_link_context_score" in cf else None,
             signal="anchor_context")
        all_internal = [(p.url, target, is_nf) for p in readable_pages for target, is_nf in p.internal_anchors]
        if all_internal:
            nf_pages = sorted({src for src, _, is_nf in all_internal if is_nf})
            _put(results, "links", site, 1.0 if not nf_pages else 0.0, signal="internal_nofollow", pages=nf_pages[:5])
            checked_targets = [(src, target) for src, target, _ in all_internal if target in lookup]
            if checked_targets:
                broken_links = sorted({
                    target for _, target in checked_targets
                    if (lookup[target].item.status_code is not None and lookup[target].item.status_code >= 400)
                    or lookup[target].soft_error
                })
                _put(results, "links", site, 1.0 if not broken_links else 0.0,
                     signal="broken_internal_links", broken_links=broken_links[:5], checked=len(checked_targets))
        _put(results, "citations", site, bool(cf.get("has_inline_citations_any") or cf.get("has_reference_section_any")))
        brand = discovery.site_signals
        for name, flag in (("company", brand.company_name_detected), ("about", bool(discovery.key_pages.about)),
                           ("contact", bool(discovery.key_pages.contact or brand.email_detected or brand.phone_detected))):
            _put(results, "brand", site, flag, signal=name)
        checks = schema.checks
        kinds = {p.kind for p in readable_pages}
        microdata_types = {t for p in readable_pages for t in p.microdata_types}
        has_faq_content = bool(cf.get("has_faq_any")) or any(
            contains_faq(p.text, [{"level": f"h{lvl}", "text": txt} for lvl, txt in p.all_headings if txt], locale=p.lang)
            for p in readable_pages
        )
        applicable_types = {
            "article": bool(kinds & {"article", "blog"}), "service": "service" in kinds,
            "product": "product" in kinds, "faq_page": ("faq" in kinds) or has_faq_content,
            "defined_term": bool(kinds & {"glossary", "definition"}),
        }
        microdata_matches = {
            "json_ld_present": bool(microdata_types),
            "organization": bool(ORGANIZATION_LIKE_TYPES & microdata_types),
            "website": "website" in microdata_types,
            "article": bool(ARTICLE_LIKE_TYPES & microdata_types),
            "service": "service" in microdata_types,
            "product": bool(PRODUCT_LIKE_TYPES & microdata_types),
            "faq_page": "faqpage" in microdata_types,
            "defined_term": "definedterm" in microdata_types,
        }
        for key, fields in [("schema_base", ["json_ld_present", "organization", "website"]),
                            ("schema_type", ["article", "service", "product", "faq_page", "defined_term"]),
                            ("schema_entity", ["same_as_count", "entity_id_count", "relation_count", "breadcrumb_list", "has_date_published", "has_date_modified"])]:
            for field in fields:
                if key == "schema_type" and not (applicable_types[field] or checks.get(field) or microdata_matches.get(field)):
                    _put(results, key, site, na=True, signal=field)
                    continue
                minimum = {"entity_id_count": 2, "relation_count": 3}.get(field, 1)
                if field in checks:
                    passed = checks[field] >= minimum
                    if not passed and microdata_matches.get(field):
                        _put(results, key, site, 0.5, signal=field, format="microdata_or_rdfa",
                             detected_types=sorted(microdata_types)[:6])
                    else:
                        _put(results, key, site, passed, signal=field)
                elif microdata_matches.get(field):
                    _put(results, key, site, 0.5, signal=field, format="microdata_or_rdfa",
                         detected_types=sorted(microdata_types)[:6])
                else:
                    _put(results, key, site, None, signal=field)
        alignment = checks.get("visible_alignment_score")
        _put(results, "alignment", site, None if alignment is None else 1 if alignment >= 60 else .5 if alignment >= 30 else 0)
        blocking = technical.render_blocking_risk.get("score")
        _put(results, "blocking", site, None if blocking is None else blocking / 100)
    rules, weighted, bounds = aggregate(results, lang)
    return rules, weighted, bounds, _advisories(pages, measurement, discovery, schema, keywords, lang)
