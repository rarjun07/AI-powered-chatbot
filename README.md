# AI-powered Chatbot

Internship project based on the mentor's two-week AI chatbot guide, using **React**, **FastAPI**, and **PostgreSQL**.

## Project structure

- `frontend/` — React application (Vite)
- `backend/` — FastAPI application
- `docs/architecture.md` — planned data model, API surface, and day-by-day checkpoints
- `docker-compose.yml` — local PostgreSQL service

## Day 1 setup

### Start PostgreSQL

```bash
cp .env.example .env
docker compose up -d db
```

### Start the API

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The health endpoint is at `http://localhost:8000/health`; interactive API docs are at `http://localhost:8000/docs`.

### Start the frontend

```bash
cd frontend
npm install
npm run dev
```

Vite will print the local URL for the app.

## Daily workflow

We will complete one checkpoint at a time. After finishing a day, review and commit its changes, push to GitHub, and only then begin the next day. See [the architecture and day plan](docs/architecture.md).
