"""Synthetic pages exercise the real rubric without a browser or network traffic."""
from app.models.discovery import DiscoveryResult
from app.services.infra.audit_evidence import PageEvidence


def example():
    root = "https://example.com/"
    docs = root + "docs/setup"
    product = root + "products/meter"
    discovery = DiscoveryResult(
        url=root, normalized_url=root, final_url=root, scope_root_url=root,
        domain="example.com", business_type="ecommerce", resolved_target_locale="en",
        fetch=dict(final_url=root, status_code=200, response_time_ms=420),
        homepage=dict(title="Meter", lang="en"), key_pages={},
        robots=dict(url=root + "robots.txt", exists=True, status_code=200,
                    raw_text=f"User-agent: *\nAllow: /\nSitemap: {root}sitemap.xml\n",
                    has_sitemap_directive=True),
        sitemap=dict(exists=True, status_code=200, discovered_urls=[root, docs, product],
                     lastmod_count=3, lastmod_ratio=1),
        llms=dict(url=root + "llms.txt", exists=False, status_code=404),
    )
    pages = []
    for url, kind, title, head, content, duration in [
        (root, "homepage", "Example Meter", '<meta name="viewport" content="width=device-width">',
         '<p>Example Meter is a portable meter for tracking hourly energy use.</p>'
         '<img src="/images/meter.jpg"><p>Published by the Example team.</p>', 420),
        (docs, "documentation", "Meter setup", '<meta name="robots" content="noindex">',
         '<p>Meter setup takes 10 minutes.</p><h3>Setup</h3><ol><li>Open the app.</li>'
         '<li>Select a meter and confirm.</li></ol><time datetime="2025-09-12">2025-09-12</time>', 1200),
        (product, "product", "Meter M1", '<meta name="viewport" content="width=device-width">'
         '<meta name="description" content="Read specifications and pricing for Meter M1.">'
         '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product",'
         '"name":"Meter M1","@id":"https://example.com/products/meter#M1"}</script>',
         '<p>Meter M1 is a monitor with a 7 inch display. Price USD 120.</p>'
         '<table><tr><th>Model</th><td>M1</td></tr></table>'
         '<img src="/images/meter-display.jpg" alt="Meter display" width="400" height="400">', 670),
    ]:
        html = (f'<html lang="en"><head><title>{title}</title>{head}<link rel="canonical" href="{url}">'
                f'</head><body><nav><a href="{docs}">Setup</a><a href="{product}">Meter M1</a>'
                f'<a href="{root}">Home</a></nav><main><h1>{title}</h1>{content}</main></body></html>')
        pages.append(PageEvidence(url=url, final_url=url, page_type=kind, status_code=200,
                                  response_time_ms=duration, html=html,
                                  rendered_html=html if kind != "documentation" else None))
    return discovery, pages
