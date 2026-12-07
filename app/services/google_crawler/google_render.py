from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

from app.core.config import settings
from app.services.crawlers.http import visible_request_headers, visible_response_headers
from app.services.google_crawler.common import (
    inspect_html,
    issue,
    request_http_metadata,
    status_from_issues,
)
from app.services.google_crawler.googlebot import GOOGLEBOT_SMARTPHONE_UA
from app.utils.public_url import normalize_public_url


MAX_RENDERED_HTML_BYTES = 2_000_000


def _rendered_html_snapshot(html: str) -> dict[str, Any]:
    raw = html.encode("utf-8", errors="ignore")
    truncated = len(raw) > MAX_RENDERED_HTML_BYTES
    displayed = raw[:MAX_RENDERED_HTML_BYTES].decode("utf-8", errors="ignore")
    return {
        "label": "JavaScript 渲染后 HTML",
        "html": displayed,
        "html_bytes": len(raw),
        "truncated": truncated,
    }


# Sample the topmost visible fixed/dialog elements during the first three seconds.
_MOBILE_OVERLAY_OBSERVER = """(() => {
    const audit = window.__seoOverlay = {samples: 0, peak_ratio: 0, close_size: null, first_ms: null, appearances: 0};
    let visible = false;
    const timer = setInterval(() => {
        const now = performance.now();
        if (now > 3000) { clearInterval(timer); return; }
        const w = innerWidth, h = innerHeight;
        if (!document.body || !w || !h) return;
        audit.samples++;
        let largest = 0, close = null;
        for (const x of [0.25, 0.5, 0.75]) for (const y of [0.25, 0.5, 0.75]) {
            let el = document.elementFromPoint(w*x, h*y);
            while (el && el !== document.body) {
                if (el.matches('dialog[open],[aria-modal="true"]') || getComputedStyle(el).position === 'fixed') {
                    const r = el.getBoundingClientRect();
                    const area = Math.max(0,Math.min(w,r.right)-Math.max(0,r.left))
                               * Math.max(0,Math.min(h,r.bottom)-Math.max(0,r.top)) / (w*h);
                    if (area > largest) {
                        largest = area;
                        const button = el.querySelector('[aria-label*="close" i],[aria-label*="关闭"],button.close,[data-dismiss]');
                        const b = button?.getBoundingClientRect();
                        close = b ? Math.round(Math.min(b.width,b.height)) : null;
                    }
                }
                el = el.parentElement;
            }
        }
        if (largest > 0.30 && !visible) { audit.appearances++; audit.first_ms ??= Math.round(now); }
        visible = largest > 0.30;
        if (largest >= audit.peak_ratio) { audit.peak_ratio=largest; audit.close_size=close; }
    }, 250);
})();"""


_MOBILE_USABILITY_PROBE = """(() => {
    const innerWidth = window.innerWidth || 0;
    const scrollWidth = Math.max(document.documentElement?.scrollWidth || 0, document.body?.scrollWidth || 0);
    const sizes = [];
    for (const p of document.querySelectorAll('main p, article p, p')) {
        const text = (p.innerText || '').trim();
        if (text.length < 20) continue;
        const r = p.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) continue;
        const px = parseFloat(getComputedStyle(p).fontSize);
        if (Number.isFinite(px) && px > 0) sizes.push(px);
        if (sizes.length >= 25) break;
    }
    sizes.sort((a, b) => a - b);
    let bodyFontPx = sizes.length ? sizes[Math.floor(sizes.length / 2)] : null;
    if (bodyFontPx == null && document.body) {
        const px = parseFloat(getComputedStyle(document.body).fontSize);
        if (Number.isFinite(px) && px > 0) bodyFontPx = px;
    }
    let checked = 0, small = 0;
    for (const el of document.querySelectorAll('button,[role="button"],input:not([type="hidden"]),select,nav a,header a')) {
        const style = getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) continue;
        const r = el.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) continue;
        checked++;
        if (Math.min(r.width, r.height) < 44) small++;
        if (checked >= 40) break;
    }
    return {
        inner_width: Math.round(innerWidth),
        scroll_width: Math.round(scrollWidth),
        horizontal_overflow: innerWidth > 0 && scrollWidth > innerWidth + 2,
        body_font_px: bodyFontPx != null ? Math.round(bodyFontPx * 10) / 10 : null,
        tap_targets_checked: checked,
        small_tap_targets: small,
    };
})()"""


class GoogleRenderService:
    """Approximate Google's Web Rendering Service with headless Chromium."""

    @staticmethod
    async def _navigation_details(response: Any) -> tuple[dict[str, str], list[dict[str, Any]]]:
        if response is None:
            return {}, []
        try:
            headers = {
                str(key).lower(): str(value)
                for key, value in (await response.all_headers()).items()
            }
        except Exception:
            headers = {
                str(key).lower(): str(value)
                for key, value in getattr(response, "headers", {}).items()
            }

        requests: list[Any] = []
        current = response.request
        while current is not None and len(requests) < 7:
            requests.append(current)
            current = current.redirected_from
        requests.reverse()

        redirects: list[dict[str, Any]] = []
        for index, request in enumerate(requests[:-1]):
            try:
                redirect_response = await request.response()
            except Exception:
                redirect_response = None
            if redirect_response is None:
                continue
            redirects.append(
                {
                    "status_code": redirect_response.status,
                    "from": request.url,
                    "to": requests[index + 1].url,
                }
            )
        return headers, redirects

    async def capture(
        self,
        url: str,
        *,
        user_agent: str,
        initial_html: str = "",
        agent_token: str = "Googlebot",
        mobile: bool = True,
        measure_overlay: bool = False,
        allow_resource: Callable[[str], Awaitable[bool]] | None = None,
    ) -> dict[str, Any]:
        """Capture actual Chromium evidence without running an SEO assessment."""
        normalized = await normalize_public_url(url)
        if not settings.allow_playwright:
            return {"status": "skipped", "code": "renderer_disabled", "reason": "服务器未启用 Playwright 渲染。请设置 ALLOW_PLAYWRIGHT=true 并安装 Chromium。"}
        try:
            from playwright.async_api import Error as PlaywrightError
            from playwright.async_api import TimeoutError as PlaywrightTimeoutError
            from playwright.async_api import async_playwright
        except ImportError:
            return {"status": "skipped", "code": "renderer_unavailable", "reason": "Playwright 未安装。请安装项目渲染依赖和 Chromium。"}

        console_errors: list[str] = []
        page_errors: list[str] = []
        failed_resources: list[dict[str, str]] = []
        http_errors: list[dict[str, Any]] = []
        blocked_private_resources: list[str] = []
        started_at = time.perf_counter()
        final_url = normalized
        status_code: int | None = None
        response_headers: dict[str, str] = {}
        request_headers: dict[str, str] = {}
        redirect_chain: list[dict[str, Any]] = []
        mobile_overlay = None
        mobile_usability = None
        timed_out = False

        async with async_playwright() as playwright:
            try:
                browser = await playwright.chromium.launch(
                    headless=True,
                    args=["--disable-dev-shm-usage", "--no-sandbox"],
                )
            except PlaywrightError:
                return {"status": "skipped", "code": "renderer_launch_failed", "reason": "Chromium 无法启动。请安装与 Playwright 版本匹配的浏览器运行时。"}
            context = await browser.new_context(
                user_agent=user_agent,
                viewport={"width": 412, "height": 915} if mobile else {"width": 1280, "height": 800},
                device_scale_factor=2 if mobile else 1,
                is_mobile=mobile,
                has_touch=mobile,
                service_workers="block",
                locale="en-US",
                timezone_id="America/Los_Angeles",
            )
            page = await context.new_page()
            if measure_overlay:
                await page.add_init_script(_MOBILE_OVERLAY_OBSERVER)
            validated_origins = {
                f"{urlparse(normalized).scheme}://{urlparse(normalized).netloc}"
            }

            async def resource_allowed(request_url: str) -> bool:
                if not request_url.startswith(("http://", "https://")):
                    return False
                parsed_request = urlparse(request_url)
                origin = f"{parsed_request.scheme}://{parsed_request.netloc}"
                if origin not in validated_origins:
                    try:
                        await normalize_public_url(request_url)
                    except Exception:
                        if len(blocked_private_resources) < 20:
                            blocked_private_resources.append(request_url)
                        return False
                    validated_origins.add(origin)
                return allow_resource is None or await allow_resource(request_url)

            async def guard_route(route: Any) -> None:
                request_url = route.request.url
                if request_url.startswith(("data:", "about:", "blob:")) or await resource_allowed(request_url):
                    await route.continue_()
                else:
                    await route.abort("blockedbyclient")

            await context.route("**/*", guard_route)
            if allow_resource:
                # Playwright only routes the first request of a server redirect.
                # Chromium exposes each subsequent hop before it leaves the browser.
                session = await context.new_cdp_session(page)

                async def guard_browser_request(event: dict) -> None:
                    params: dict[str, Any] = {"requestId": event["requestId"]}
                    command = "Fetch.continueRequest"
                    if event.get("redirectedRequestId") and not await resource_allowed(event["request"]["url"]):
                        command = "Fetch.failRequest"
                        params["errorReason"] = "BlockedByClient"
                    elif agent_token == "Googlebot":
                        # Googlebot normally omits Accept-Language, unlike a desktop browser.
                        params["headers"] = [
                            {"name": name, "value": value}
                            for name, value in event["request"]["headers"].items()
                            if name.lower() != "accept-language"
                        ]
                    try:
                        await session.send(command, params)
                    except PlaywrightError:
                        if not page.is_closed():
                            raise

                session.on("Fetch.requestPaused", guard_browser_request)
                await session.send("Fetch.enable", {"patterns": [
                    {"urlPattern": "http://*"}, {"urlPattern": "https://*"},
                ]})

                async def guard_socket(route: Any) -> None:
                    target = route.url.replace("wss://", "https://", 1).replace("ws://", "http://", 1)
                    if await resource_allowed(target):
                        route.connect_to_server()
                    else:
                        await route.close()

                await context.route_web_socket("**/*", guard_socket)
            page.on(
                "console",
                lambda message: console_errors.append(message.text[:500])
                if message.type == "error" and len(console_errors) < 20
                else None,
            )
            page.on(
                "pageerror",
                lambda error: page_errors.append(str(error)[:500])
                if len(page_errors) < 20
                else None,
            )
            page.on(
                "requestfailed",
                lambda request: failed_resources.append(
                    {
                        "url": request.url,
                        "reason": (request.failure or "request failed")[:300],
                    }
                )
                if len(failed_resources) < 30
                else None,
            )
            page.on(
                "response",
                lambda response: http_errors.append(
                    {"url": response.url, "status_code": response.status}
                )
                if response.status >= 400 and len(http_errors) < 30
                else None,
            )

            try:
                response = await page.goto(
                    normalized,
                    wait_until="domcontentloaded",
                    timeout=int(settings.google_render_timeout_seconds * 1000),
                )
                status_code = response.status if response else None
                response_headers, redirect_chain = await self._navigation_details(response)
                if response is not None:
                    request_headers = visible_request_headers(await response.request.all_headers())
                try:
                    await page.wait_for_load_state(
                        "networkidle",
                        timeout=int(settings.google_render_network_idle_seconds * 1000),
                    )
                except PlaywrightTimeoutError:
                    timed_out = True
                if measure_overlay:
                    await page.wait_for_function("performance.now() >= 3100", timeout=4000)
                    mobile_overlay = await page.evaluate("window.__seoOverlay || null")
                if mobile and measure_overlay:
                    mobile_usability = await page.evaluate(_MOBILE_USABILITY_PROBE)
                final_url = page.url
                rendered_html = await page.content()
            except PlaywrightTimeoutError:
                timed_out = True
                final_url = page.url
                rendered_html = await page.content()
            except PlaywrightError as exc:
                page_errors.append(str(exc)[:500])
                final_url = page.url
                rendered_html = await page.content()
            finally:
                await context.close()
                await browser.close()

        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        initial = inspect_html(initial_html, normalized, agent_token=agent_token)
        rendered = inspect_html(rendered_html, final_url, agent_token=agent_token)
        rendered_html_result = _rendered_html_snapshot(rendered_html)
        word_delta = rendered["word_count"] - initial["word_count"]
        link_delta = rendered["internal_link_count"] - initial["internal_link_count"]
        content_retention = (
            round(rendered["word_count"] / initial["word_count"] * 100)
            if initial["word_count"]
            else None
        )
        http_metadata = request_http_metadata(
            status_code=status_code,
            headers=response_headers,
            redirect_chain=redirect_chain,
        )
        navigation_succeeded = status_code == 200
        return {
            "status": "failed" if not navigation_succeeded else "warning" if timed_out else "passed",
            "engine": "Playwright Chromium",
            **({"mobile_overlay": mobile_overlay} if measure_overlay else {}),
            **({"mobile_usability": mobile_usability} if mobile and measure_overlay else {}),
            "user_agent": user_agent,
            "request": {
                "requested_url": normalized,
                "final_url": final_url,
                "status_code": status_code,
                **http_metadata,
                "headers": request_headers,
                "response_headers": visible_response_headers(response_headers),
                "content_type": response_headers.get("content-type", ""),
                "redirect_count": len(redirect_chain),
                "redirect_chain": redirect_chain,
                "render_time_ms": elapsed_ms,
                "network_idle_timed_out": timed_out,
            },
            "comparison": {
                "initial_word_count": initial["word_count"],
                "rendered_word_count": rendered["word_count"],
                "word_delta": word_delta,
                "body_text_delta": rendered["body_text_length"] - initial["body_text_length"],
                "initial_internal_links": initial["internal_link_count"],
                "rendered_internal_links": rendered["internal_link_count"],
                "link_delta": link_delta,
                "content_retention_percent": content_retention,
                "title_before": initial["title"],
                "title_after": rendered["title"],
                "h1_before": initial["h1"],
                "h1_after": rendered["h1"],
            },
            "rendered_content": {
                key: value for key, value in rendered.items() if key != "visible_text"
            },
            "rendered_html": {
                **rendered_html_result,
                "final_url": final_url,
                "capture_state": (
                    "network_idle"
                    if navigation_succeeded and not timed_out
                    else "timeout"
                    if timed_out
                    else "navigation_error"
                ),
            },
            "diagnostics": {
                "page_errors": page_errors,
                "console_errors": console_errors,
                "failed_resources": failed_resources,
                "http_errors": http_errors,
                "blocked_private_resources": blocked_private_resources,
            },
        }

    async def test(
        self,
        url: str,
        *,
        initial_html: str = "",
        crawl_allowed: bool | None = True,
        user_agent: str | None = None,
        mode: str = "googlebot",
    ) -> dict[str, Any]:
        if crawl_allowed is False:
            await normalize_public_url(url)
            return self._skipped("robots_blocked", "robots.txt 阻止了 Googlebot；Google Search 不会继续渲染这个页面。")
        evidence = await self.capture(url, initial_html=initial_html, user_agent=user_agent or GOOGLEBOT_SMARTPHONE_UA)
        if evidence["status"] == "skipped":
            return self._skipped(evidence["code"], evidence["reason"])

        http_metadata = evidence["request"]
        status_code = http_metadata["status_code"]
        elapsed_ms = http_metadata["render_time_ms"]
        timed_out = http_metadata["network_idle_timed_out"]
        navigation_succeeded = status_code == 200
        rate_limited = http_metadata["outcome"] == "rate_limited"
        rendered = evidence["rendered_content"]
        comparison = evidence["comparison"]
        initial_words = comparison["initial_word_count"]
        word_delta = comparison["word_delta"]
        content_retention = comparison["content_retention_percent"]
        diagnostics = evidence["diagnostics"]
        console_errors = diagnostics["console_errors"]
        page_errors = diagnostics["page_errors"]
        failed_resources = diagnostics["failed_resources"]
        http_errors = diagnostics["http_errors"]
        blocked_private_resources = diagnostics["blocked_private_resources"]

        issues: list[dict[str, str]] = []
        score = 100
        if mode == "browser_fallback":
            issues.append(
                issue(
                    "browser_fallback_mode",
                    "medium",
                    "渲染模式使用普通浏览器 UA 对照",
                    "模拟 Googlebot 请求被 WAF 拦截，本次渲染用于判断 CSR/SSR，不代表真实 Googlebot 渲染结果。",
                    "通过 Search Console URL Inspection 查看真实 Googlebot 的抓取响应与渲染 DOM。",
                )
            )
        if rate_limited:
            retry_after_seconds = http_metadata["retry_after_seconds"]
            retry_detail = (
                f"响应要求等待约 {retry_after_seconds} 秒后再试。"
                if retry_after_seconds is not None
                else "响应未提供可解析的 Retry-After。"
            )
            score -= 30
            issues.append(
                issue(
                    "render_rate_limited",
                    "high",
                    "模拟渲染请求被限流，无法判断页面状态",
                    (
                        f"无头 Chromium 主文档返回 HTTP 429；{retry_detail}"
                        "该响应来自当前测试服务器 IP，发生在页面路由判断之前，"
                        "不能据此认定目标页面本身返回 429。"
                    ),
                    (
                        "按 Retry-After 间隔后重新检测，并降低同一域名的测试频率；"
                        "真实 Googlebot 状态请使用 Search Console URL Inspection 确认。"
                    ),
                )
            )
        elif not navigation_succeeded:
            score -= 45
            issues.append(
                issue(
                    "render_http_status",
                    "critical",
                    "渲染导航未返回 HTTP 200",
                    f"主文档最终状态为 {status_code or 'unknown'}。",
                    "检查初始状态、重定向链和最终响应，修复 4xx、5xx 或网络错误。",
                )
            )
        if navigation_succeeded and not rendered["title"]:
            score -= 10
            issues.append(issue("rendered_title_missing", "high", "渲染后仍缺少标题", "渲染 DOM 中没有 title。", "确保渲染完成后 DOM 中存在稳定的 title。"))
        if navigation_succeeded and rendered["word_count"] < 50:
            score -= 25
            issues.append(issue("rendered_content_thin", "high", "渲染后核心内容仍过少", f"渲染后约 {rendered['word_count']} 个词/字符单元。", "检查 API 请求、客户端路由、鉴权、懒加载与 JS 异常。"))
        if (
            navigation_succeeded
            and initial_words >= 50
            and rendered["word_count"] < initial_words * 0.6
        ):
            score -= 20
            issues.append(issue("content_lost_after_render", "high", "渲染后丢失大量正文", f"渲染后只保留初始内容的约 {content_retention}%。", "检查 hydration 是否覆盖或移除了服务端输出内容。"))
        if navigation_succeeded and (page_errors or console_errors):
            score -= min(20, 5 + len(page_errors) * 5)
            issues.append(issue("javascript_errors", "high" if page_errors else "medium", "渲染期间出现 JavaScript 错误", f"捕获 {len(page_errors)} 个页面异常和 {len(console_errors)} 个 console error。", "修复首屏执行错误，并在接近 Googlebot 的无头浏览器环境中回归测试。"))
        if navigation_succeeded and (failed_resources or http_errors):
            score -= min(15, max(5, (len(failed_resources) + len(http_errors)) // 2))
            issues.append(issue("resource_failures", "medium", "部分渲染资源加载失败", f"{len(failed_resources)} 个网络失败，{len(http_errors)} 个 HTTP 4xx/5xx。", "确保核心 JS、CSS、API 和字体资源允许 Googlebot 访问并稳定返回。"))
        if navigation_succeeded and timed_out:
            score -= 10
            issues.append(issue("network_idle_timeout", "medium", "页面未及时进入网络空闲", "页面持续发起请求或渲染耗时过长。", "减少首屏长连接、重复请求与阻塞脚本，让核心内容更早稳定。"))
        if navigation_succeeded and blocked_private_resources:
            score -= 5
            issues.append(issue("private_resources", "medium", "页面引用了不可公开访问的资源", f"安全策略阻止了 {len(blocked_private_resources)} 个私有/本地网络资源。", "让渲染所需资源通过公开 HTTPS URL 提供。"))

        score = max(0, min(100, score))
        navigation_check_status = (
            "pass"
            if navigation_succeeded
            else "warning"
            if rate_limited
            else "fail"
        )
        unavailable_detail = (
            (
                f"HTTP 429，建议等待 {http_metadata['retry_after_seconds']} 秒后重试；"
                "本次不评估渲染后内容"
            )
            if rate_limited and http_metadata["retry_after_seconds"] is not None
            else "HTTP 429；本次不评估渲染后内容"
            if rate_limited
            else f"HTTP {status_code or 'unknown'}；本次不评估渲染后内容"
        )
        checks = [
            {
                "key": "render_mode",
                "label": "渲染身份",
                "status": "warning" if mode == "browser_fallback" else "pass",
                "detail": (
                    "普通浏览器 UA 对照模式；用于渲染方式诊断"
                    if mode == "browser_fallback"
                    else "Googlebot Smartphone UA 模拟模式"
                ),
            },
            {
                "key": "render_status",
                "label": "主文档成功渲染",
                "status": navigation_check_status,
                "detail": (
                    f"HTTP {status_code or 'unknown'}，总耗时 {elapsed_ms} ms"
                    if navigation_succeeded
                    else unavailable_detail
                ),
            },
            {
                "key": "rendered_content",
                "label": "渲染后有核心内容",
                "status": (
                    "pass"
                    if navigation_succeeded and rendered["word_count"] >= 50
                    else "fail"
                    if navigation_succeeded
                    else "warning"
                ),
                "detail": (
                    f"约 {rendered['word_count']} 个词/字符单元，变化 {word_delta:+d}"
                    if navigation_succeeded
                    else unavailable_detail
                ),
            },
            {
                "key": "javascript",
                "label": "JavaScript 无致命异常",
                "status": (
                    "pass"
                    if navigation_succeeded and not page_errors
                    else "fail"
                    if navigation_succeeded
                    else "warning"
                ),
                "detail": (
                    f"{len(page_errors)} 个页面异常，{len(console_errors)} 个 console error"
                    if navigation_succeeded
                    else unavailable_detail
                ),
            },
            {
                "key": "resources",
                "label": "核心资源可加载",
                "status": (
                    "pass"
                    if navigation_succeeded and not failed_resources and not http_errors
                    else "warning"
                ),
                "detail": (
                    f"{len(failed_resources) + len(http_errors)} 个异常资源"
                    if navigation_succeeded
                    else unavailable_detail
                ),
            },
        ]
        return {
            **evidence,
            "service": "google_render",
            "status": status_from_issues(issues, score=score),
            "score": score,
            "simulated": True,
            "available": True,
            "mode": mode,
            "googlebot_equivalent": mode == "googlebot",
            "checks": checks,
            "issues": issues,
        }

    @staticmethod
    def _skipped(code: str, detail: str) -> dict[str, Any]:
        return {
            "service": "google_render",
            "status": "skipped",
            "score": None,
            "simulated": True,
            "available": code not in {
                "renderer_unavailable",
                "renderer_disabled",
                "renderer_launch_failed",
            },
            "engine": "Playwright Chromium",
            "checks": [],
            "issues": [
                issue(
                    code,
                    "high" if code == "robots_blocked" else "medium",
                    "Google Render 未执行",
                    detail,
                    "先解决抓取限制或启用服务器渲染能力后重新测试。",
                )
            ],
        }
