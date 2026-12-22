import logging
import os
from math import ceil
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Annotated

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from openai import APIError, RateLimitError
from pydantic import BaseModel, StringConstraints

from . import chat

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

logger = logging.getLogger(__name__)
app = FastAPI(title="LumaDesk")
frontend = ROOT / "frontend"
app.mount("/assets", StaticFiles(directory=frontend / "assets", check_dir=False), name="assets")

origins = [origin.strip() for origin in os.getenv("WEB_ORIGIN", "").split(",") if origin.strip()]
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

RATE_LIMIT = 10
RATE_WINDOW_SECONDS = 60
rate_lock = Lock()
request_counts: dict[str, int] = {}
window_end = 0.0


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def _limit_requests(request: Request) -> None:
    global window_end
    peer = request.client.host if request.client else "unknown"
    with rate_lock:
        now = monotonic()
        if now >= window_end:
            request_counts.clear()
            window_end = now + RATE_WINDOW_SECONDS
        count = request_counts.get(peer, 0)
        if count >= RATE_LIMIT:
            raise HTTPException(
                status_code=429,
                detail="Too many questions. Please try again in a moment.",
                headers={"Retry-After": str(ceil(window_end - now))},
            )
        request_counts[peer] = count + 1


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(frontend / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/chat")
def chat_endpoint(payload: ChatRequest, request: Request) -> chat.ChatResponse:
    _limit_requests(request)
    try:
        return chat.answer(payload.message)
    except RateLimitError:
        raise HTTPException(
            status_code=429,
            detail="LumaDesk is busy right now. Please try again in a moment.",
        ) from None
    except (APIError, chat.ChatUnavailable) as exc:
        logger.warning("Chat unavailable (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="LumaDesk is unavailable right now. Please try again later.",
        ) from None
