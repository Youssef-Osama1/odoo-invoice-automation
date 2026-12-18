# odoo-invoice-automation

[![CI](https://github.com/Youssef-Osama1/odoo-invoice-automation/actions/workflows/ci.yml/badge.svg)](https://github.com/Youssef-Osama1/odoo-invoice-automation/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Celery](https://img.shields.io/badge/Celery-37814A?logo=celery&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?logo=redis&logoColor=white)
![Odoo](https://img.shields.io/badge/Odoo-714B67?logo=odoo&logoColor=white)
![PydanticAI](https://img.shields.io/badge/PydanticAI-E92063?logo=pydantic&logoColor=white)
![Groq](https://img.shields.io/badge/Groq-F55036?logoColor=white)
![React](https://img.shields.io/badge/React-20232A?logo=react&logoColor=61DAFB)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

Accounts payable automation for GenZ's, a fictional clothing store in Egypt. Supplier invoices arrive by email or upload, get read and checked against Odoo purchase orders and receipts, wait for the right person to approve, and are posted to Odoo as vendor bills.

## Demo

https://github.com/user-attachments/assets/5fe969cd-8e45-4674-96d1-495d17f41c6c

## How it works

```
Gmail / Upload -> Postgres -> Redis -> Celery worker -> Review -> Approve -> Odoo bill
```

1. **Receive** - a poller saves PDF attachments from the AP inbox, the dashboard takes uploads. The same file is never stored twice.
2. **Read** - Docling turns the PDF into markdown, with OCR for scanned invoices.
3. **Extract** - an agent (`gpt-oss-120b`) fills a typed invoice: header, vendor tax ID, IBAN, PO number and lines. It never computes missing values.
4. **Validate** - Python finds the vendor, checks the math, catches duplicates and runs a 3-way match against the PO and goods received (price tolerance, zero quantity tolerance).
5. **Review** - clean invoices go to approval, anything else lands in the review queue with its exceptions next to the PDF.
6. **Approve** - clerks approve small invoices, managers approve large ones and any accepted exception. Whoever corrected an invoice cannot approve it.
7. **Post** - the worker re-reads the PO from Odoo, creates the vendor bill linked to the PO lines, attaches the PDF and posts it.

**Reliability:** posting is idempotent: the bill ID is saved as soon as it exists, and an existing bill for the same vendor and reference is adopted, never duplicated. Stuck and failed jobs are retried, then flagged for a human.

**Audit:** every step, correction and decision is written to an append-only log that Postgres refuses to change.

**Observability:** every extraction call is traced in Langfuse.

## Stack

| Layer | Tools |
| --- | --- |
| Backend | FastAPI, Pydantic, SQLAlchemy, Alembic |
| Data | PostgreSQL, Redis |
| Workers | Celery |
| AI | Docling, RapidOCR, PydanticAI, Groq, Langfuse |
| Integrations | Odoo 19 (JSON-2 API), Gmail API |
| Dashboard | React, Vite, TypeScript, Tailwind CSS |
| Ops | Docker, Caddy, GitHub Actions |

## Run locally

```bash
cp .env.example .env
docker compose up -d
uv sync
uv run alembic upgrade head
```

Create the Odoo database at http://localhost:8069, put the integration user and admin API keys in `.env`, then:

```bash
uv run python -m scripts.seed_odoo
uv run python -m scripts.sync_odoo
uv run python -m scripts.create_user clerk@example.com "Clerk" clerk
uv run python -m scripts.create_user manager@example.com "Manager" manager
```

Then start each process in its own terminal:

```bash
uv run uvicorn app.main:app --reload
uv run celery -A app.worker.celery_app worker --pool=solo --loglevel=INFO
uv run python -m app.worker.poller
cd dashboard && pnpm install && pnpm dev
```

Gmail access uses an OAuth refresh token: put `credentials.json` in the root and run `uv run python -m scripts.get_gmail_token`.

## Tests and evals

```bash
uv run pytest
uv run python -m evals.generate
uv run python -m evals.run
```

## Production

```bash
docker compose -f docker-compose.prod.yml up -d --build
```

Runs migrations, the API, worker, poller and the dashboard behind Caddy.
