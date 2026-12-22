from fastapi.testclient import TestClient

from kernellab.api import create_app


def test_robots_and_sitemap_point_crawlers_at_the_pages(tmp_path):
    with TestClient(create_app(tmp_path / "s.db", public=True)) as client:
        robots = client.get("/robots.txt").text
        assert "Allow: /" in robots and "Disallow: /run" in robots and "Sitemap: https://" in robots
        sitemap = client.get("/sitemap.xml")
        assert sitemap.headers["content-type"].startswith("application/xml")
        assert "/processes</loc>" in sitemap.text
        home = client.get("/").text
        assert 'rel="canonical"' in home and 'name="description"' in home
