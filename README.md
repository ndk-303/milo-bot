# OptiBot Mini-Clone

OptiBot answers OptiSigns Help Center questions with OpenAI Responses API and File Search. It returns up to three verified article links. [Live demo](https://optibot.imkhoa.io.vn/).

## Setup and local run

Use Python 3.11. Copy `.env.sample` to `.env`, set `OPENAI_API_KEY`, and install `requirements-dev.txt`. Keep `ARTICLE_LIMIT=30` for the sample. Run `python main.py`; copy its `store_id` into `OPENAI_VECTOR_STORE_ID`. Start the UI with `python -m uvicorn backend.api:app --port 8000`.

For a one-shot Docker run:

```sh
docker build -t optibot .
docker run --rm --env-file .env -e STATE_DB=/data/state.db -v support-data:/data optibot
```

## Ingestion and deployment

The Zendesk audit found 399 articles. The sample job fetches 30 English articles, converts them to Markdown, and uses SHA-256 plus SQLite state to detect changes. Parts split at headings, paragraphs, and words with tiktoken; OpenAI indexing uses 800-token static chunks with zero overlap. Logs report articles, files, and estimated chunks.

Production runs on EC2 with Docker and systemd. The sync timer runs daily at 00:00 UTC. See the [EC2 guide](docs/ec2.md).

## Evidence

- [Manual EC2 service run](docs/evidence/ec2-run.json): 30 skipped, 0 uploads, 0 failures.
- [Demo logs](docs/evidence/demo-sync.txt): 162 files indexed, then 0 uploads. Editing one article uploaded two files and skipped 29 articles. [Local runs](docs/evidence/live-sync.json).
- [Zendesk ingestion audit](docs/evidence/ingestion.json).
- [Playground answer and citation](docs/evidence/youtube-playground.png) (scrolling capture, GPT-5.4 mini) and [prompt with File Search enabled](docs/evidence/playground-settings.png).
- [OptiBot web answer](docs/evidence/youtube-ui.png) and [API response](docs/evidence/youtube-response.json).
- [Automated checks](docs/evidence/test-run.json): 35 Python and 4 frontend tests passed.

The verbatim system prompt is in `backend/prompt.txt`. Run checks with `python -m pytest -q` and `npm --prefix frontend test`.
