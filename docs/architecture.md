# Architecture and implementation plan

## Stack

- **Frontend:** React with Vite for a lightweight single-page application.
- **Backend:** Python with FastAPI; API documentation will be available from FastAPI.
- **Database:** PostgreSQL, run locally with Docker Compose during development.
- **AI:** OpenAI Responses API, with the model configurable through `OPENAI_MODEL` (default: `gpt-6-luna`).
- **Live updates:** Use authenticated FastAPI WebSockets for active conversation updates, with HTTP fallback for connection setup failures.

## Planned components

```text
frontend/                 React app
backend/app/               FastAPI application
  api/                     Authentication, conversation, and WebSocket endpoints
  core/                    Configuration and password/JWT helpers
  db/                      SQLAlchemy base and session dependency
  models/                  SQLAlchemy user, conversation, and message models
  schemas/                 Validated request/response shapes
  services/                OpenAI Responses API integration
  migrations/              Alembic database schema revisions
  tests/                   FastAPI authentication and chat API checks
docs/                      Project decisions and API plan
docker-compose.yml          Local PostgreSQL service
```

## Initial data model plan

- **users:** id, email (unique), password hash, preferred assistant name, theme, created_at
- **conversations:** id, user_id, title, category, created_at, updated_at
- **messages:** id, conversation_id, role (`user` or `assistant`), content, optional assistant rating/feedback, created_at
- **sessions/tokens:** use short-lived signed JWT access tokens for this first version; tokens are not stored in PostgreSQL

Foreign keys connect conversations to users and messages to conversations with cascading deletion. Email is unique, message role is constrained to `user` or `assistant`, and conversations are indexed by owner and update time. API queries only expose the signed-in user's own conversations. An Alembic revision creates these tables.

## Planned API surface

| Method | Path | Purpose | Planned checkpoint |
| --- | --- | --- | --- |
| GET | `/health` | Confirm the API process is running | Day 1 |
| POST | `/api/auth/register` | Create an account | Day 2 |
| POST | `/api/auth/login` | Authenticate and issue a token | Day 2 |
| GET | `/api/auth/me` | Return the authenticated user | Day 2 |
| POST | `/api/conversations` | Create a conversation | Day 2 |
| GET | `/api/conversations` | List the current user's conversations | Day 2/5 |
| GET | `/api/conversations/{conversation_id}` | Load a conversation and its messages | Day 2/5 |
| POST | `/api/conversations/{conversation_id}/messages` | Submit a message, return the AI reply, and persist both messages | Day 3 |
| WebSocket | `/api/conversations/{conversation_id}/live` | Authenticate and broadcast saved message turns to active clients | Day 8 |
| GET | `/api/conversations?category={category}` | Filter conversation history by category | Day 10 |
| GET/PUT | `/api/preferences` | Read or update assistant name and theme | Day 9 |
| PATCH | `/api/conversations/{conversation_id}` | Set casual, professional, or creative response category | Day 9 |
| PUT | `/api/conversations/{conversation_id}/messages/{message_id}/feedback` | Save an assistant response rating and optional feedback | Day 9 |
| GET | `/api/admin/analytics?days={7..30}` | Aggregate usage, response performance, cache, and ratings for admins | Day 11 |

## Day-by-day checkpoints

The mentor guide's sequence is retained, with its implementation choices adapted to React, FastAPI, and PostgreSQL:

1. **Project setup and architecture:** repository, frontend/backend skeletons, local database configuration, and route/data-model plan.
2. **Database and backend foundation:** PostgreSQL schema and migration, SQLAlchemy persistence, JWT registration/login, and protected conversation endpoints.
3. **Basic AI chatbot:** call the OpenAI Responses API from FastAPI, include recent conversation context, and persist each successful user/assistant turn.
4. **Basic chat UI:** message list, composer, and API connection.
5. **Chat experience:** loading/error states, session restore/expiry handling, and reopening saved chat history in the React frontend.
6. **Reliability and API optimization:** bounded provider/client timeouts, clear provider/database errors, per-account AI rate limits, and paged/indexed conversation history.
7. **Testing and refinement:** API integration checks cover auth, ownership, chat persistence/order, message paging, provider errors, rate limiting, and validation; React production build succeeds.
8. **Real-time chat:** add an authenticated WebSocket for live message turns, with HTTP fallback when the socket cannot be opened.
9. **Personalization:** persist assistant name and theme preferences, save 1–5 ratings on assistant responses, and add casual/professional/creative conversation categories that guide response tone.
10. **Security and performance:** explicit configurable CORS origins, WebSocket origin checks, auth attempt limits, private cache headers, bounded account-scoped AI response caching, and a category history index.
11. **Admin analytics:** admin-email allowlist protects aggregate usage, engagement, AI latency, cache, and ratings dashboard.
12. **Final QA:** run the backend API suite, build the React production bundle, review desktop/mobile layouts, and fix the issues found.
13. **Deployment:** deploy React/Vite to Vercel, FastAPI and PostgreSQL to Render, configure secrets and trusted origins, and verify the live health check and chat flow.
14. **Documentation and next steps:** setup/API docs and future enhancements.

## Work checkpoint rule

Finish, review, and commit each day's scope. Push that commit to the GitHub repository before starting the next day's work. Keep real credentials in local `.env` files only; commit `.env.example` with placeholders instead.
