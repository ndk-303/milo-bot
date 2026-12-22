"""Fetch and normalize public Zendesk Help Center articles."""
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import re

import httpx
from lxml import html as lxml_html

API_URL = "https://support.optisigns.com/api/v2/help_center/en-us/articles.json"
HEADERS = {"User-Agent": "LumaDesk article indexer/1.0"}


@dataclass(frozen=True)
class Article:
    id: int
    title: str
    url: str
    markdown: str


def _clean_html(html: str) -> str:
    try:
        root = lxml_html.fragment_fromstring(html or "", create_parent="div")
    except (ValueError, TypeError):
        return ""
    for node in root.xpath(
        ".//nav|.//aside|.//script|.//style|.//*[@role='navigation']"
        "|.//*[contains(concat(' ', normalize-space(@class), ' '), ' advertisement ')]"
        "|.//*[contains(concat(' ', normalize-space(@class), ' '), ' ad ')]"
    ):
        node.drop_tree()

    blocks = []

    def render(node: Any) -> str:
        if not isinstance(node.tag, str):
            return ""
        tag = node.tag.lower()
        if tag == "img":
            alt = " ".join((node.get("alt") or node.get("title") or "").split())
            src = (node.get("src") or node.get("data-src") or "").strip()
            if not src or src.lower().startswith(("data:", "javascript:")):
                return alt
            label = (alt or "Image").replace("[", r"\[").replace("]", r"\]")
            src = src.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
            return f"![{label}]({src})"
        if tag == "pre":
            code = node.text_content().strip("\n")
            fence = "```"
            while fence in code:
                fence += "`"
            blocks.append(f"{fence}\n{code}\n{fence}")
            return f"\n\n\x00{len(blocks)-1}\x00\n\n"
        inner = (node.text or "") + "".join(render(child) + (child.tail or "") for child in node)
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            return "\n\n" + "#" * int(tag[1]) + " " + inner.strip() + "\n\n"
        if tag == "a" and node.get("href"):
            href = node.get("href").strip()
            if not inner.strip() or not href:
                return inner.strip()
            return f"[{inner.strip()}]({href})"
        if tag == "code":
            return f"`{inner}`"
        if tag == "li":
            prefix = "1." if node.getparent().tag == "ol" else "-"
            return f"\n{prefix} {inner.strip()}"
        if tag == "br":
            return "\n"
        if tag in {"td", "th"}:
            return inner.strip() + " | "
        if tag in {"p", "div", "ul", "ol", "blockquote", "tr"}:
            return "\n\n" + inner.strip() + "\n\n"
        return inner

    text = "\n".join(line.rstrip() for line in render(root).splitlines()).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: blocks[int(m[1])], text)


def render_article(raw: dict[str, Any]) -> Article:
    return Article(
        id=int(raw["id"]),
        title=str(raw.get("title") or "Untitled article").strip(),
        url=str(raw.get("html_url") or ""),
        markdown=_clean_html(raw.get("body") or ""),
    )


def fetch_articles(limit: int | None = None) -> list[Article]:
    """Read the complete public en-us collection, deduplicate IDs, then cap results.

    The optional cap is applied after discovery so a YouTube article outside the
    first page is retained when selecting a small cost-controlled sample.
    """
    found: dict[int, Article] = {}
    next_url: str | None = API_URL
    with httpx.Client(timeout=30, headers=HEADERS, follow_redirects=True) as client:
        while next_url:
            response = client.get(next_url, params={"per_page": 100} if next_url == API_URL else None)
            response.raise_for_status()
            payload = response.json()
            for raw in payload.get("articles", []):
                if raw.get("id") is None or not raw.get("html_url") or raw.get("draft"):
                    continue
                article = render_article(raw)
                if article.markdown and article.url.startswith(
                    "https://support.optisigns.com/hc/en-us/articles/"
                ):
                    found.setdefault(article.id, article)
            next_url = payload.get("next_page")
    return select_articles(list(found.values()), limit)


def select_articles(articles: list[Article], limit: int | None) -> list[Article]:
    if limit is None:
        return articles
    if limit < 0:
        raise ValueError("limit must be non-negative")
    # Reserve space for the suggested questions before filling the sample.
    selected = []
    for topic in ("youtube", "pair", "playlist", "schedul"):
        matches = [a for a in articles if topic in a.title.lower() and a not in selected]
        if matches:
            selected.append(min(matches, key=lambda a: len(a.title)))
    return (selected + [a for a in articles if a not in selected])[:limit]


def write_articles(articles: list[Article], directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for article in articles:
        content = f"# {article.title}\n\nArticle URL: {article.url}\n\n{article.markdown}\n"
        (directory / f"{article.id}.md").write_text(content, encoding="utf-8")
