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


def test_llms_files_describe_the_api_and_robots_admit_ai_crawlers(tmp_path):
    with TestClient(create_app(tmp_path / "a.db", public=True)) as client:
        short = client.get("/llms.txt")
        assert short.headers["content-type"].startswith("text/plain")
        assert short.text.startswith("# KernelLab") and "/openapi.json" in short.text and "round_robin" in short.text
        full = client.get("/llms-full.txt").text
        assert "### cpu / fcfs" in full and "curl -X POST" in full
        robots = client.get("/robots.txt").text
        assert "User-agent: ClaudeBot" in robots and "User-agent: Google-Extended" in robots
        assert "Disallow: /algorithms" not in robots
