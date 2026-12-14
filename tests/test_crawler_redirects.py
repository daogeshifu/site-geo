from urllib.parse import parse_qs, urlsplit

import pytest
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app, follow_redirects=False)
DESTINATION = "http://101.33.118.104:8765/crawler-test"


@pytest.mark.parametrize("path", ["/", "/api-doc"])
def test_navigation_links_directly_to_site_spider(path):
    response = client.get(path)
    assert response.status_code == 200
    page = BeautifulSoup(response.text, "html.parser")
    links = page.select('nav[aria-label="主导航"] a')
    assert [a["href"] for a in links if a.get_text(strip=True) == "爬虫模拟"] == [DESTINATION]
    assert not page.select('a[href^="/crawler-test"], a[href^="/google-crawler-test"]')


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize(("path", "suffix"), [
    ("/crawler-test", ""),
    ("/google-crawler-test", ""),
    ("/crawler-test/google", "/google"),
    ("/crawler-test/openai", "/openai"),
])
def test_bookmarks_redirect_to_matching_site_spider_page(method, path, suffix):
    response = client.request(method, path)
    assert response.status_code == 302
    assert response.headers["location"] == DESTINATION + suffix
    assert response.content == b""


def test_redirect_keeps_only_form_fields():
    fields = {"url": "https://example.org/de/?a=1&b=光伏#faq", "agent": "OAI-SearchBot"}
    response = client.get("/crawler-test/openai", params={
        **fields, "token": "private", "next": "https://example.org/", "platform_id": "x",
    })
    assert response.status_code == 302
    assert response.headers["referrer-policy"] == "no-referrer"
    target = urlsplit(response.headers["location"])
    assert target._replace(query="").geturl() == DESTINATION + "/openai"
    assert parse_qs(target.query) == {k: [v] for k, v in fields.items()}
    assert client.get("/crawler-test/%2e%2e").status_code == 404


def test_no_local_simulator_or_public_simulation_endpoints():
    paths = {route.path for route in app.routes}
    assert paths.isdisjoint({
        "/api/v1/crawler/platforms", "/api/v1/crawler/test", "/api/v1/demo/google-crawler/test",
        "/api/v1/google-crawler/googlebot", "/api/v1/google-crawler/google-render",
    })
    schema = client.get("/openapi.json").json()
    assert not any("crawler" in path for path in schema["paths"])
    assert "/api/v1/tasks/audit" in schema["paths"]
    for path in ("/static/css/google-crawler.css", "/static/js/google-crawler.js", "/static/js/crawler-evidence.js"):
        assert client.get(path).status_code == 404
