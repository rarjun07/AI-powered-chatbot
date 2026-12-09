# AI-powered Chatbot

Internship project based on the mentor's two-week AI chatbot guide, using **React**, **FastAPI**, and **PostgreSQL**.

## Project structure

- `frontend/` — React application (Vite)
- `backend/` — FastAPI application, SQLAlchemy models, and Alembic migrations
- `docs/architecture.md` — data model, API surface, and day-by-day checkpoints
- `docker-compose.yml` — local PostgreSQL service

## Local setup

Copy `.env.example` to `.env` and replace `JWT_SECRET_KEY` with a random value (for example, `openssl rand -hex 32`). Add your OpenAI API key to `OPENAI_API_KEY` in that local file to enable AI replies; the key stays on the backend and is ignored by Git. The model defaults to `gpt-6-luna` and can be changed with `OPENAI_MODEL`. The Compose database uses host port `5433` so it can coexist with a PostgreSQL installation already using `5432`. Then start PostgreSQL:

```bash
cp .env.example .env
docker compose up -d db
```

Install and start the API from the repository root:

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements.txt
alembic -c backend/alembic.ini upgrade head
uvicorn app.main:app --app-dir backend --reload
```

The API health endpoint is at `http://localhost:8000/health`; interactive API docs are at `http://localhost:8000/docs`.

Start the frontend in another terminal:

```bash
cd frontend
npm install
npm run dev
```

Vite will print the local URL for the app. The React app signs in or creates an account, then connects to the protected FastAPI chat endpoints. The access token is kept in browser `sessionStorage`, validated on reload, and removed on sign-out or expiry. The most recent saved conversation reopens when the session is restored. Set `VITE_API_BASE_URL` only if the API is hosted somewhere other than `http://localhost:8000/api`.

## Frontend

The chat screen can create conversations, load saved conversation messages, and use an authenticated WebSocket for live turns. It falls back to HTTP if a live connection cannot be established before sending. WebSocket authentication is sent in the first frame, not in the URL. The connection manager and AI rate limit are process-local; use a shared service before running multiple backend workers.

## Backend API

- `POST /api/auth/register` — create an account and receive a bearer token
- `POST /api/auth/login` — verify credentials and receive a bearer token
- `GET /api/auth/me` — return the authenticated user
- `POST /api/conversations` — create a conversation
- `GET /api/conversations?category=casual` — list the signed-in user's conversations, optionally filtered by category
- `GET /api/conversations/{id}` — load one conversation with its messages
- `POST /api/conversations/{id}/messages` — send a message over HTTP and receive the AI reply
- `WS /api/conversations/{id}/live` — authenticated live channel that broadcasts saved message turns to connected clients
- `GET/PUT /api/preferences` — load and save the assistant name and light/dark theme
- `PATCH /api/conversations/{id}` — set a conversation category (`casual`, `professional`, or `creative`)
- `PUT /api/conversations/{id}/messages/{message_id}/feedback` — save a 1–5 assistant response rating and optional feedback
- `GET /api/admin/analytics?days=7` — aggregate user activity, chat engagement, response time, cache, and rating metrics (admin only)

Passwords are stored as Argon2 hashes. Access tokens are signed JWTs and expire after 60 minutes by default. Conversations and messages are scoped to their owner.

The chat endpoint uses up to the latest 20 saved messages as context, limits each account to 10 AI requests per minute, and limits provider calls to 25 seconds. The frontend allows 40 seconds for an AI request and shows a clear error for provider, database, network, and timeout failures. Conversation lists are paged (50 by default, up to 100), and conversation detail pages through messages in batches of 100 by default (up to 200). The in-memory rate limit is per backend process; use a shared store before scaling to multiple workers.

## Day 10 security and performance

Set `CORS_ALLOWED_ORIGINS` to a comma-separated list of trusted frontend origins. Wildcard origins are rejected while credentialed requests are enabled. Login and registration are limited to 10 requests per client IP per minute by default. The API sends private no-store cache headers; identical AI prompts are cached for 60 seconds per account and model in bounded process memory. Conversation category filters use the Day 10 index. The authentication limiter and AI cache are process-local, so use a shared store when running multiple workers.

## Day 11 admin analytics

Set `ADMIN_EMAILS` to a comma-separated list of trusted account email addresses, then sign in again to receive the admin capability in the account response. The Usage analytics button appears for those accounts. The dashboard reports aggregate counts only; it does not expose message text or account emails. It includes daily activity, active users, uncached AI response time, cache hits, and response ratings.

## Day 13 deployment

Deployment configuration and provider setup steps are in [docs/deployment.md](docs/deployment.md). The Render Blueprint currently uses a free PostgreSQL database for a temporary demo; it expires after 30 days. Choose a persistent database plan before keeping user data there.

## Day 9 personalization

The chat screen saves the preferred assistant name and light/dark theme to the account. Each conversation can use a casual, professional, or creative style, and assistant messages accept a 1–5 rating with optional written feedback. Apply the schema update with `alembic -c backend/alembic.ini upgrade head`.

## Backend API checks

From the repository root, install the test dependencies and run the backend API suite:

```bash
backend/.venv/bin/pip install -r backend/requirements-dev.txt
backend/.venv/bin/python -m pytest -q backend/tests
```

The API tests use an isolated SQLite database and mocked model responses; they do not call the paid OpenAI API or modify the local PostgreSQL data. Coverage includes authentication and ownership, chat persistence and paging, provider failures, rate limits, preferences, categories, response ratings, cache isolation, and admin analytics privacy.

## Daily workflow

We will complete one checkpoint at a time. After finishing a day, review and commit its changes, push to GitHub, and only then begin the next day. See [the architecture and day plan](docs/architecture.md).
