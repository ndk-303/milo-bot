import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from openai import NotFoundError, OpenAI
from openai.types.responses import Response
from pydantic import BaseModel

PROMPT = Path(__file__).with_name("prompt.txt").read_text(encoding="utf-8")
NO_SOURCE = "I couldn’t find an answer in the Help Center."
SEE_ARTICLE = "See the linked article for the full instructions."
GREETING_REPLY = "Hi! I’m OptiBot. What can I help you find in the OptiSigns Help Center?"

ARTICLE_LINE = re.compile(r"(?im)^[ \t>*_#-]*(?:\d+[.)][ \t]*)?article url[ \t]*:.*$")
MARKDOWN_LINK = re.compile(r"!?\[([^\]\n]*)\]\([^\n)]*\)")
URL = re.compile(r"(?i)(?:https?://|(?<!:)//|www\.|support\.optisigns\.com/)[^\s<>()\[\]\"'\x60]+")
BULLET = re.compile(r"(?m)^[ \t]*(?:[-*+•]|\d+[.)])[ \t]+")
GREETING = re.compile(
    r"(?:(?:hi|hello|hey|howdy)(?:[,\s]+(?:there|optibot|bot))?"
    r"|good\s+(?:morning|afternoon|evening))[!.?]*",
    re.IGNORECASE,
)


class ChatUnavailable(Exception):
    pass


class Citation(BaseModel):
    title: str
    url: str


class ChatResponse(BaseModel):
    answer: str
    citations: list[Citation]


def _is_support_url(url: str) -> bool:
    if "\\" in url or any(character.isspace() or ord(character) < 32 for character in url):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    return (
        parsed.scheme == "https" and parsed.netloc.lower() == "support.optisigns.com"
        and parsed.path.startswith("/hc/en-us/articles/")
    )


def _citations(response: Response, client: OpenAI, store_id: str) -> list[Citation]:
    results = {
        hit.file_id: hit.attributes or {}
        for item in response.output if item.type == "file_search_call"
        for hit in (item.results or []) if hit.file_id
    }
    file_ids = dict.fromkeys(
        annotation.file_id
        for item in response.output
        if item.type == "message"
        for content in item.content
        if content.type == "output_text"
        for annotation in content.annotations
        if annotation.type == "file_citation"
    )
    # A literal Article URL can replace an annotation only when it matches a
    # result from this response's store-scoped search.
    urls = {m.group().rstrip(".,;") for m in URL.finditer(response.output_text)}
    for file_id, metadata in results.items():
        if metadata.get("url") in urls:
            file_ids[file_id] = None
    citations: list[Citation] = []
    seen_urls: set[str] = set()
    for file_id in file_ids:
        attributes = results.get(file_id)
        if not attributes:
            try:
                source = client.vector_stores.files.retrieve(file_id, vector_store_id=store_id)
            except NotFoundError:
                continue
            if source.status != "completed":
                continue
            attributes = source.attributes or {}
        url = attributes.get("url")
        title = attributes.get("title")
        if not isinstance(title, str) or not title.strip():
            continue
        if not isinstance(url, str) or not _is_support_url(url) or url in seen_urls:
            continue
        citations.append(Citation(title=title.strip(), url=url))
        seen_urls.add(url)
        if len(citations) == 3:
            break
    return citations


def answer(message: str) -> ChatResponse:
    if GREETING.fullmatch(message.strip()):
        return ChatResponse(answer=GREETING_REPLY, citations=[])

    api_key = os.getenv("OPENAI_API_KEY", "").strip() or os.getenv("API_KEY", "").strip()
    store_id = os.getenv("OPENAI_VECTOR_STORE_ID", "").strip()
    model = os.getenv("OPENAI_MODEL", "").strip() or "gpt-4.1-mini"
    if not api_key or not store_id:
        raise ChatUnavailable

    with OpenAI(api_key=api_key, timeout=20.0, max_retries=0) as client:
        response = client.responses.create(
            model=model,
            instructions=PROMPT,
            input=[
                {"role": "developer", "content": (
                    "For how-to questions give at most four short, actionable steps. "
                    "Include the final save or publish action if applicable. "
                    "Skip introductions, prerequisite lists and nested bullets. "
                    "Copy the supporting Article URL lines exactly from the search results."
                )},
                {"role": "user", "content": message},
            ],
            tools=[{"type": "file_search", "vector_store_ids": [store_id], "max_num_results": 8}],
            include=["file_search_call.results"],
            tool_choice={"type": "file_search"},
            max_output_tokens=1000,
            store=False,
        )
        if response.status != "completed":
            raise ChatUnavailable
        citations = _citations(response, client, store_id)

    text = ARTICLE_LINE.sub("", response.output_text)
    text = MARKDOWN_LINK.sub(r"\1", text)
    text = URL.sub("", text).strip()
    if not citations or not text:
        return ChatResponse(answer=NO_SOURCE, citations=[])
    if len(BULLET.findall(text)) > 5:
        text = SEE_ARTICLE
    return ChatResponse(answer=text, citations=citations)
