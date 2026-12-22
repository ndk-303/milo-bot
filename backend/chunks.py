import logging
import re
from functools import lru_cache

from backend.ingest import Article

TOKEN_LIMIT = 700
HEADING_BOUNDARY = re.compile(r"(?m)(?=^ {0,3}#{1,6}[ \t])")
PARAGRAPH_BOUNDARY = re.compile(r"(?<=\n)(?=\n[^\n])")


@lru_cache(maxsize=1)
def _encoding():
    try:
        import tiktoken

        return tiktoken.get_encoding("cl100k_base")
    except (ImportError, OSError):
        return None


def tokenizer_name() -> str:
    encoding = _encoding()
    if encoding is None:
        logging.getLogger(__name__).warning(
            "tiktoken unavailable. Using 700 UTF-8 bytes per part, which can increase upload volume."
        )
        return "utf8_bytes"
    return encoding.name


def token_count(text: str) -> int:
    encoding = _encoding()
    if encoding is None:
        # Each token represents at least one byte.
        return len(text.encode("utf-8"))
    return len(encoding.encode_ordinary(text))


def article_header(article: Article) -> str:
    return f"# {article.title}\n\nArticle URL: {article.url}\n\n"


def _prefix_length(header: str, text: str) -> int:
    start, end = 0, len(text)
    while end - start > 1:
        midpoint = (start + end) // 2
        if token_count(header + text[:midpoint]) <= TOKEN_LIMIT:
            start = midpoint
        else:
            end = midpoint
    if start == 0:
        raise ValueError("Article header leaves no room for its content")
    return start


def split_article(article: Article) -> list[str]:
    header = article_header(article)
    if token_count(header) > TOKEN_LIMIT:
        raise ValueError("Article header exceeds the token limit")

    parts = []
    current = ""
    for section in filter(None, HEADING_BOUNDARY.split(article.markdown)):
        if token_count(header + current + section) <= TOKEN_LIMIT:
            current += section
            continue
        if current:
            parts.append(header + current)
            current = ""

        for paragraph in PARAGRAPH_BOUNDARY.split(section):
            if token_count(header + current + paragraph) <= TOKEN_LIMIT:
                current += paragraph
                continue
            if current:
                parts.append(header + current)
                current = ""

            while token_count(header + paragraph) > TOKEN_LIMIT:
                boundary = _prefix_length(header, paragraph)
                prefix = paragraph[:boundary]
                word_end = max(prefix.rfind(" "), prefix.rfind("\n")) + 1
                if word_end > boundary // 2 and token_count(header + prefix[:word_end]) <= TOKEN_LIMIT:
                    boundary = word_end
                parts.append(header + paragraph[:boundary])
                paragraph = paragraph[boundary:]
            current = paragraph

    if current or not parts:
        parts.append(header + current)
    return parts
