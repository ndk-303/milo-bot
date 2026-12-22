# OptiBot

Ask a question about OptiSigns and open up to three Help Center sources. FastAPI serves the static chat UI and calls OpenAI Responses with File Search. Questions are independent. Only citations from indexed files in the configured store become links.

## Run locally

Use Python 3.11 in a virtual environment. Install with `python -m pip install -r requirements-dev.txt`. Copy `.env.sample` to `.env` and set `OPENAI_API_KEY` on the server. The job also accepts `API_KEY`. OpenAI usage may incur charges.

1. Run `python main.py`. A blank store ID creates a store on first run and saves its ID in SQLite. Copy the logged `store_id` into `OPENAI_VECTOR_STORE_ID` in `.env`.
2. Run `python -m uvicorn backend.api:app` and open [local chat](http://127.0.0.1:8000). Ask “How do I add a YouTube video?” and open the linked source.
3. Run the job again. Unchanged articles should all be skipped. Offline tests use `python -m pytest -q` and `npm --prefix frontend test` (Node 24). No frontend install required.

## Daily sync

The sample limits uploads to 30 English articles. Unset `ARTICLE_LIMIT` for the full collection. SHA-256 detects changes and SQLite tracks progress. Failed multipart updates roll back new attachments and retry failed cleanup next run. Search can briefly see both versions during indexing or cleanup. Missing articles stay indexed. Detaching a file preserves the OpenAI Files copy.

Parts split at headings, paragraphs and words. Each Markdown file includes the title and URL within 700 tokens. A warning signals fallback to 700 UTF-8 bytes. Static chunking uses 800 tokens and zero overlap. Logs separate articles processed, files uploaded, files indexed and chunks submitted. `chunks_estimated` counts observed indexing completions, including parts later rolled back. The provider status does not confirm internal chunk counts.

```sh
docker build -t support-job .
docker run --rm --env-file .env -e STATE_DB=/data/state.db -v support-data:/data support-job
```

## Deploy and verify

Create two Railway services from this repo. Set custom config paths to [railway.job.toml](railway.job.toml) and [railway.web.toml](railway.web.toml). Mount a persistent volume at `/data` on the job, use `STATE_DB=/data/state.db` and one replica. Use a fresh store per new database. Run the job first, then configure the same key and store ID on the web service. Expose only the web service. The daily job runs at 00:00 UTC.

**Live checks, 22 Dec 2026.** The [Zendesk audit](docs/evidence/ingestion.json) found 399 articles. [Two local runs](docs/evidence/live-sync.json) against OpenAI indexed 162 files for 30 articles, then skipped all 30 with zero uploads. Every remote file and article ID matched SQLite. The [OptiBot screenshot](docs/evidence/youtube-ui.png) and [API response](docs/evidence/youtube-response.json) show the YouTube answer and source. The app uses [the supplied prompt](backend/prompt.txt) and a separate formatting instruction. Hosted job logs and a Playground screenshot remain pending.
