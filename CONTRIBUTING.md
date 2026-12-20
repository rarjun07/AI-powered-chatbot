# Contributing

Thanks for helping improve the AI-powered Chatbot. Bug reports, focused fixes, documentation updates, and well-scoped feature proposals are welcome.

## Before contributing

Check existing issues and pull requests to avoid duplicating work. For a large change, open a feature request or discussion first so the scope can be agreed before implementation. Do not include credentials, API keys, personal data, or private conversation content in issues, commits, screenshots, or tests.

The repository does not yet have a selected license. Maintainers should settle the license before accepting external code intended for reuse; see the license note in the README.

## Development environment

Use Python 3.14.10, as recorded in `backend/.python-version`, Node.js/npm compatible with the installed Vite version, and Docker Compose or a PostgreSQL database.

From the repository root, create the local environment file and start the local database:

```bash
cp .env.example .env
python3 -c "import secrets; print(secrets.token_hex(24))"
```

Before starting Compose, replace the blank `POSTGRES_PASSWORD` and placeholder password in `DATABASE_URL` with the same generated value. Set a random `JWT_SECRET_KEY`; add `OPENAI_API_KEY` only if you want to exercise real AI responses. The checked-in example is for local development only. Compose publishes PostgreSQL only on `127.0.0.1:5433` and refuses to start without a password.

```bash
docker compose up -d db
```

Create the backend environment and install the application dependencies:

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements.txt
alembic -c backend/alembic.ini upgrade head
uvicorn app.main:app --app-dir backend --reload
```

The migration command above is for the local database configured in `.env`. Do not point a contributor environment at production. The API runs at `http://localhost:8000`; interactive documentation is at `/docs`.

In another terminal, install and run the frontend:

```bash
cd frontend
npm ci
npm run dev
```

The frontend defaults to `http://localhost:8000/api`. `VITE_API_BASE_URL` may be set for a different API address; it is public browser configuration and must not contain secrets.

## Branch naming

Create a focused branch from the current default branch. Suggested prefixes are:

- `feature/` for a user-facing feature
- `fix/` for a bug fix
- `docs/` for documentation
- `security/` for a security improvement
- `chore/` for maintenance

These are conventions, not automated repository rules.

## Coding standards

- Follow the existing Python style (four-space indentation, type hints, small route/service responsibilities) and JavaScript style (ES modules, React function components, two-space indentation).
- Validate API inputs with Pydantic schemas and keep authorization and ownership checks on the backend.
- Keep provider credentials on the backend. Use environment variables for local configuration and never commit real secrets.
- Add or update Alembic revisions for database schema changes. Do not edit migrations that have already been applied outside your disposable local database.
- Keep documentation, `.env.example`, and tests aligned with behavior changes.
- There is no configured repository-wide formatter or linter at this time. Do not claim a lint command is required; preserve the style of nearby code.

## Tests and build checks

Install the backend test dependencies and run the backend API suite from the repository root:

```bash
backend/.venv/bin/pip install -r backend/requirements-dev.txt
backend/.venv/bin/python -m pytest -q backend/tests
```

The test fixture uses an isolated in-memory SQLite database and mocks provider calls. It does not require the local PostgreSQL database or a paid AI API key.

The frontend currently has no automated test script. For frontend changes, run the production build:

```bash
cd frontend
npm ci
npm run build
```

Include the commands you ran and their outcomes in your pull request. If a check cannot run, explain why.

## Pull request process

1. Keep each pull request focused and describe the user or maintenance problem it solves.
2. Update tests and documentation for behavior or configuration changes.
3. Run the relevant backend tests and frontend build; include actual results.
4. Explain migration, security, privacy, and compatibility impacts. Never include production credentials or user data.
5. Open a pull request against the repository's default branch using the pull request template. Link related issues where applicable and respond to review feedback.
6. Do not deploy, push changes to a production service, or run production migrations as part of review unless maintainers explicitly arrange it.

## Commit messages

Use a short imperative summary. The existing history commonly uses Conventional Commit-style prefixes; examples include:

```text
feat: add conversation export
fix: reject blank feedback
docs: clarify local database setup
test: cover admin revocation
chore: update development workflow
```

This is a project convention and is not currently enforced by a commit hook.
