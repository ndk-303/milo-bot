# OptiBot

Ask a question about OptiSigns and open up to three Help Center sources. FastAPI serves the static chat UI and calls OpenAI Responses with File Search. Questions are independent. Only citations from indexed files in the configured store become links.

## Run locally

Use Python 3.11 in a virtual environment. Install with `python -m pip install -r requirements-dev.txt`. Copy `.env.sample` to `.env` and set `OPENAI_API_KEY` on the server. The job also accepts `API_KEY`. OpenAI usage may incur charges.

1. Run `python main.py`. A blank store ID creates a store on first run and saves its ID in SQLite. Copy the logged `store_id` into `OPENAI_VECTOR_STORE_ID` in `.env`.
2. Run `python -m uvicorn backend.api:app` and open [local chat](http://127.0.0.1:8000). Ask “How do I add a YouTube video?” and open the linked source.
3. Run the job again. Unchanged articles should all be skipped. Offline tests use `python -m pytest -q` and `npm --prefix frontend test` (Node 24). No frontend install required.

## Daily sync

The job scans public English Zendesk pages. The sample environment limits uploads to 30 Markdown articles and prioritizes suggested topics. Leave `ARTICLE_LIMIT` unset or blank on the daily job to cover the full collection. SHA-256 detects changes. SQLite tracks uploads across restarts. New files must finish indexing before old versions detach. Missing articles stay indexed. Detached files remain in OpenAI Files.

Parts split at headings and paragraphs, then words where possible. Each repeats the title and URL, with a limit of 700 tokens (700 UTF-8 bytes without tiktoken). Each part is a Markdown file with static 800-token chunking and zero overlap. JSON logs report added, updated, skipped, failed, files completed and chunks submitted. Completed files give an estimated chunk count because the indexing status does not report exact internal chunks.

```sh
docker build -t support-job .
docker run --rm --env-file .env -e STATE_DB=/data/state.db -v support-data:/data support-job
```

## Deploy and verify

Create two Railway services from this repo. Set custom config paths to [railway.job.toml](railway.job.toml) and [railway.web.toml](railway.web.toml). Mount a persistent volume at `/data` on the job, use `STATE_DB=/data/state.db` and one replica. Use a fresh store per new database. Run the job first, then configure the same key and store ID on the web service. Expose only the web service. The daily job runs at 00:00 UTC.

**Evidence pending** — No hosted run or Playground screenshot yet. Save the job log link and capture the YouTube answer with URLs in Playground using [the exact prompt](backend/prompt.txt), File Search and the same store. [Responses replaces the retired Assistants API](https://developers.openai.com/api/docs/assistants/migration).
