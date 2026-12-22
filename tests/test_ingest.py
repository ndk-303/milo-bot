import json
from pathlib import Path

from backend.ingest import render_article, write_articles


def test_images_and_empty_anchors():
    article = render_article({"id": 1, "body": """
        <a href="/full"><img alt="Pick a screen" src="../thumb 1.png"></a>
        <a href="/empty"> </a><img src="/icon.png" title="Settings">
        <img alt="Offline diagram"><img src="/unlabelled.jpg">
    """})
    assert "[![Pick a screen](../thumb%201.png)](/full)" in article.markdown
    assert "/empty" not in article.markdown
    assert "![Settings](/icon.png)" in article.markdown
    assert "Offline diagram" in article.markdown
    assert "![Image](/unlabelled.jpg)" in article.markdown


def test_fixture_normalization_and_write(tmp_path: Path):
    raws = json.loads(Path("tests/fixtures/articles.json").read_text(encoding="utf-8"))
    articles = [render_article(raw) for raw in raws]
    assert articles[0].id == articles[1].id
    article = articles[0]
    assert "## Setup" in article.markdown
    assert "[this guide](/hc/en-us/articles/9)" in article.markdown
    assert article.markdown.count("```") == 2
    assert "line one\nline two" in article.markdown
    assert "Menu" not in article.markdown and "Buy now" not in article.markdown
    assert render_article(raws[2]).markdown == ""
    write_articles([article], tmp_path)
    saved = (tmp_path / "7.md").read_text(encoding="utf-8")
    assert "Article URL: " + article.url in saved


def test_public_pages_and_limit(monkeypatch):
    import httpx
    from backend.ingest import API_URL, fetch_articles

    youtube, duplicate, empty = json.loads(Path("tests/fixtures/articles.json").read_text())
    guide = dict(youtube, id=9, title="Setup", html_url="https://support.optisigns.com/hc/en-us/articles/9")
    pages = [
        {"articles": [guide, duplicate, empty, dict(guide, id=10, draft=True)],
         "next_page": API_URL + "?page=2"},
        {"articles": [guide, youtube], "next_page": None},
    ]
    def get(self, url, **kwargs):
        return httpx.Response(200, json=pages.pop(0), request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.Client, "get", get)
    assert [a.id for a in fetch_articles(limit=3)] == [7, 9]
    assert not pages
