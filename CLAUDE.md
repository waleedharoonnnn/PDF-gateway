# PDF Gateway

Checks a PDF for differences between what a person sees and what a program extracts, before the file reaches an LLM.

Read at the start of every session: `docs/project-context.md` (why and what was decided) and `docs/build-prompts.md` (the plan). For UI work also read `design/design.md` and `design/pdf-gateway-design.html`.

## Rules

1. CPU only. No vision model unless the user asks.
2. Fail closed: any error or timeout can never produce "Passed".
3. Every PDF is untrusted. Never execute anything from it, never log its contents (no document text, no file names).
4. Permissive licenses only (no PyMuPDF). Use pypdfium2, pypdf (7.2.0 or newer), pikepdf, pytesseract, rapidfuzz. No pdfplumber or pdfminer.six: unfixed denial-of-service bugs (see `docs/project-context.md` section 6). `tests/test_dependencies.py` enforces this.
5. Commit before changing anything. List files and wait for approval.
6. Every feature needs tests. Run them and show the output before saying done.
7. `design/pdf-gateway-design.html` is the source of truth for the UI, and `design/design.md` has its written rules and the states not drawn yet. Read both before any frontend work and never edit them.
8. `docs/build-prompts.md` is the plan. Do only the batch the user gives.
9. Read `docs/project-context.md` at the start of every session. Do not reverse a decision in it without asking the user.

## Layout

- `backend/scanner/`: the scanner package (no web code; usable from the CLI and reusable in AgentShield)
- `backend/app/`: FastAPI app (batch 5): routes, runner, database (`models.py`, `scans.py`), file store (`filestore/`); batch 7: accounts and sessions (`auth.py`), rate and daily limits (`limits.py`), headers, CORS and the Origin check (`security.py`). See `docs/security.md`.
- `backend/migrations/`: Alembic migrations (one per schema change; never edit an applied one)
- Batch 8: structured logs (`app/logs.py`), the least-privilege DB role (`app/dbrole.py`), the worker's network block (`scanner/netblock.py`, Linux only)
- `backend/tests/`: Python tests
- `frontend/`: React + TypeScript + Vite (batch 6): `src/login/`, `src/upload/`, `src/report/` (screens), `src/components/`, `src/lib/` (wording and logic, unit-tested), `src/api/` (client, hooks, generated types), `e2e/` (Playwright)
- `tests/fixtures/`: shared sample PDFs (harmless content only; never copy third-party samples here)
- `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile` + `nginx.conf`: the whole app in Docker; `frontend/vercel.json`: the hosted UI's headers
- `.github/workflows/`: `ci.yml` (lint, types, tests, audits, Docker smoke test, eval), `uptime.yml` (every 30 min, needs the `SITE_URL` variable), `backup.yml` (nightly encrypted pg_dump)
- `scripts/smoke.sh`: end-to-end check of a running site

## Commands

Backend (run in `backend/`, uses uv; Python 3.12 pinned in `.python-version`, exact versions in `uv.lock`):

- `uv sync`: install
- `uv run pytest`: tests
- `uv run ruff check . ; uv run ruff format --check .`: lint
- `uv run mypy scanner app`: type check (strict)
- `uv run pip-audit`: dependency vulnerability check
- `uv export --no-dev --no-hashes --format requirements-txt -o requirements.txt`: refresh `requirements.txt` after changing dependencies
- `uv run alembic upgrade head`: migrate the database (uses `DATABASE_URL_DIRECT`)
- `uv run uvicorn app.main:app`: start the API, one process only (docs at http://127.0.0.1:8000/docs)
- `docker build -t pdf-gateway-backend .` then `docker run --rm -p 8000:8000 --env-file .env pdf-gateway-backend`: the same with Tesseract in Docker

API tests in `tests/api/` need `DATABASE_URL` in `backend/.env`; they run in a throwaway `test_*` schema and are skipped with a reason when it is unset. Never point tests at SQLite.

Frontend (run in `frontend/`; `.npmrc` saves exact versions):

- `npm ci`, `npm test`, `npm run build`, `npm run lint`, `npm run typecheck`
- `npm run dev`: the UI at http://127.0.0.1:5173; `/api` is forwarded to the backend at 127.0.0.1:8000 (start uvicorn first)
- `npm run api:types`: after any API change, rewrites `src/api/openapi.json` and `src/api/schema.ts` (our own generator in `scripts/`: openapi-typescript needs TypeScript 5's compiler API, which TypeScript 7 lacks). `backend/tests/test_openapi_snapshot.py` fails until this is run.
- `npm run e2e`: Playwright against the real backend (needs `backend/.env`, Tesseract, Neon) in the installed Microsoft Edge; starts uvicorn and Vite itself if they are not running. About 4 minutes.

Whole app (in the project root):

- `docker compose up --build`: Postgres, backend and UI at http://localhost:8080
- `scripts/smoke.sh http://localhost:8080`: guest, the 12-page sample, a page image, the UI's headers

Settings come from environment variables with the `GATEWAY_` prefix (see `.env.example` and `backend/scanner/config.py`).

## Machine notes (checked 2026-12-25)

- Dell Inspiron 3501, Intel i3-1115G4 (2 cores, 4 threads), 15.7 GB RAM, Windows 11, no GPU.
- Tesseract 5.4.0 (UB-Mannheim build) at `C:\Program Files\Tesseract-OCR`, on the user PATH, `eng` installed.
- Node v23.9.0 is past end-of-life. npm 11.3.0 fails to install vitest (arborist "edgesOut" bug); `npx -y npm@12 install ...` works. Upgrading to Node 24 LTS is recommended.
