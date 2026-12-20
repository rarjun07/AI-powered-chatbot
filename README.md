# AI-powered Chatbot

A full-stack conversational AI application with account-protected chat history, live updates, user preferences, and aggregate administrator analytics. The project uses React and Vite for the browser client, FastAPI for the API, PostgreSQL for persistence, and the OpenAI Responses API for assistant replies.

## Features

- Register and sign in with Argon2-hashed passwords and short-lived JWT access tokens.
- Create conversations and browse saved messages, with API pagination for conversations and message history.
- Send chat turns over an authenticated WebSocket, with HTTP fallback if the live connection cannot be established before sending.
- Choose casual, professional, or creative conversation guidance; save an assistant display name and light or dark theme.
- Rate assistant replies and optionally add feedback.
- View aggregate activity and response metrics through a protected administrator dashboard.
- Cache identical AI prompts briefly per account and limit authentication and chat requests.

## Screenshots

### Account registration

![Account registration screen](docs/screenshots/register.png)

### Sign in

![Sign-in screen](docs/screenshots/login.png)

### Chat interface

![Chat interface](docs/screenshots/chat-interface.png)

### Dark mode

![Chat interface in dark mode](docs/screenshots/dark_Mode.png)

### Preferences

![User preferences](docs/screenshots/preferences.png)

## Technology stack

- **Frontend:** React, Vite, JavaScript, CSS
- **Backend:** Python 3.14.10 (see `backend/.python-version`), FastAPI, Pydantic
- **Database:** PostgreSQL, SQLAlchemy, Alembic
- **Authentication:** JWT bearer tokens and Argon2 password hashing
- **AI:** OpenAI Responses API
- **Local database:** Docker Compose
- **Deployment configuration:** Vercel frontend and Render API/database

## Architecture

The browser calls the FastAPI API over HTTP and uses an authenticated WebSocket for live chat. FastAPI validates requests, checks account ownership, persists messages through SQLAlchemy, and calls the AI provider from the backend. Alembic tracks schema changes. Admin status is stored on the user record and provisioned through a trusted operator CLI; public registration cannot assign it.

The backend is organized by API routes, core configuration/security helpers, database models, request/response schemas, and services. See [docs/architecture.md](docs/architecture.md) for the data model, API surface, and operational constraints.

The AI cache, rate limiters, and WebSocket connection manager are process-local. Run one backend process unless these are moved to shared infrastructure. See [docs/deployment.md](docs/deployment.md) for deployment and administrator provisioning details.

## Prerequisites

- Python 3.14.10, matching `backend/.python-version`
- Node.js and npm compatible with the installed Vite version
- Docker with Docker Compose, or a PostgreSQL database configured in `DATABASE_URL`
- An OpenAI API key to receive AI-generated replies

The frontend and API can be explored without an OpenAI key, but chat generation returns a configuration error until a key is supplied.

## Local development

From the repository root, create a local environment file and start PostgreSQL:

```bash
cp .env.example .env
```

Set `JWT_SECRET_KEY` to a random value and set `OPENAI_API_KEY` if you want AI replies. Then start the local database:

Before starting Compose, generate a unique local database password and put the same value in `POSTGRES_PASSWORD` and in the password part of `DATABASE_URL` in `.env`. The generated hexadecimal value below is safe to use in a URL without additional encoding:

```bash
python3 -c "import secrets; print(secrets.token_hex(24))"
```

The Compose database port is bound to `127.0.0.1` on host port `5433`; Compose refuses to start if `POSTGRES_PASSWORD` is unset or empty. Keep `.env` local and do not commit it.

```bash
docker compose up -d db
```

Create and activate a backend virtual environment, install dependencies, apply migrations to the local database, and start FastAPI:

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements.txt
alembic -c backend/alembic.ini upgrade head
uvicorn app.main:app --app-dir backend --reload
```

Start the frontend in another terminal:

```bash
cd frontend
npm ci
npm run dev
```

Vite prints the frontend URL. The local API base defaults to `http://localhost:8000/api`. Set `VITE_API_BASE_URL` only when the API uses a different address; this value is public frontend configuration, not a secret.

The Compose PostgreSQL service listens on container port `5432` and publishes it on host port `5433`. The current Compose file starts only PostgreSQL; the backend runs directly on the Mac host and uses `localhost:5433`, as shown in the root `.env.example` and the application default. If the backend is later added as a Compose service, set its `DATABASE_URL` to use the Compose service hostname `db` and internal port `5432`; do not use `localhost:5433` for container-to-container traffic. The backend reads the repository-root `.env`; `backend/.env.example` is a template whose values must be copied there. Do not use local example credentials or development secrets for a deployed environment.

The Compose host port is reachable only from the local machine. Both local environment templates leave `POSTGRES_PASSWORD` blank and show a placeholder in `DATABASE_URL`; replace both with the same generated local value before starting PostgreSQL.

## Environment configuration

The root `.env.example` documents the backend and local Compose settings. `frontend/.env.example` documents `VITE_API_BASE_URL` for frontend deployment.

| Variable | Used by | Purpose |
| --- | --- | --- |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Docker Compose | Local PostgreSQL database and user |
| `DATABASE_URL` | Backend/Alembic | SQLAlchemy database connection |
| `JWT_SECRET_KEY` | Backend | Signs access tokens; use a random secret of at least 32 characters |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Backend | Access token lifetime |
| `OPENAI_API_KEY` | Backend | Optional provider credential for AI responses |
| `OPENAI_MODEL` | Backend | Provider model name |
| `OPENAI_TIMEOUT_SECONDS` | Backend | Provider request timeout |
| `OPENAI_MAX_OUTPUT_TOKENS` | Backend | Maximum generated output tokens |
| `AI_CHAT_RATE_LIMIT_PER_MINUTE` | Backend | Per-account chat request limit |
| `AUTH_RATE_LIMIT_PER_MINUTE` | Backend | Login and registration attempt limit |
| `CORS_ALLOWED_ORIGINS` | Backend | Comma-separated trusted browser origins; wildcards are rejected |
| `VITE_API_BASE_URL` | Frontend | Public API base URL compiled into the browser app |

Admin access is not configured through an environment variable. Provision a verified existing account using the operator CLI described in [docs/deployment.md](docs/deployment.md#provision-administrator-access).

## Conversation privacy

To generate a reply, the backend sends OpenAI the current message, up to 20 recent messages from that conversation, and assistant/category instructions. Conversation history is stored in the configured PostgreSQL database and API access is scoped to the owning account. The app does not provide in-app account or conversation deletion, and this repository does not define a retention period or guarantee the provider's retention or data-use practices. See [docs/privacy.md](docs/privacy.md) before using the app with sensitive information.

## API documentation

With the backend running, FastAPI serves interactive documentation at [http://localhost:8000/docs](http://localhost:8000/docs). The [liveness endpoint](http://localhost:8000/health) reports whether the API process is responding. The [readiness endpoint](http://localhost:8000/ready) returns 200 when PostgreSQL is reachable and 503 when it is unavailable.

The main API routes are:

- `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`
- `POST /api/conversations`, `GET /api/conversations`, `GET /api/conversations/{id}`
- `POST /api/conversations/{id}/messages` and `WS /api/conversations/{id}/live`
- `GET/PUT /api/preferences`
- `PATCH /api/conversations/{id}` for conversation category
- `PUT /api/conversations/{id}/messages/{message_id}/feedback`
- `GET /api/admin/analytics?days=7` (admin only; `days` must be 7–30)

See the route table in [docs/architecture.md](docs/architecture.md) for details.

Registration returns the same generic `202 Accepted` response whether an address is new or already registered. New users then sign in with the password they chose. Login failures use the same response for unknown addresses and incorrect passwords.

## Testing and build

Install backend test requirements and run the API suite from the repository root:

```bash
backend/.venv/bin/pip install -r backend/requirements-dev.txt
backend/.venv/bin/python -m pytest -q backend/tests
```

The API tests use an isolated in-memory SQLite database and mock AI responses; they do not require the local PostgreSQL service or call the paid AI API. There is currently no frontend test script. Check the frontend production build with:

```bash
cd frontend
npm ci
npm run build
```

## Continuous integration

GitHub Actions runs the backend test suite and frontend production build for pull requests and pushes to `main`. The backend job uses the Python version in `backend/.python-version`, installs `backend/requirements-dev.txt`, checks changed lines with `git diff --check`, and runs the isolated pytest suite. The frontend job uses Node.js 24, installs the lockfile with `npm ci`, and runs `npm run build`.

The frontend currently has no lint or automated test scripts, so CI does not run those checks. A failed CI job marks the workflow run as failed and its logs show the failing command. Whether a failed check blocks merging depends on repository branch-protection or ruleset settings; the workflow itself does not change those settings.

You can run the backend test and frontend build commands above locally. For whitespace validation, run `git diff --check` from the repository root.

## Deployment

The deployment configuration targets Vercel for the frontend and Render for FastAPI and PostgreSQL. Review [docs/deployment.md](docs/deployment.md) before deploying; it covers provider configuration, database lifecycle, administrator provisioning, and the consequences of downgrading the admin-role migration.

## Contributing

Bug reports, feature proposals, and pull requests are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md) and follow the community expectations in [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Report suspected vulnerabilities according to [SECURITY.md](SECURITY.md), not in a public issue.

There is no `LICENSE` file yet; the license decision is pending owner approval. Until then, the repository does not explicitly grant reuse, modification, or redistribution permissions. Maintainers should settle licensing before accepting external code intended for reuse.
