# Architecture

## Technology stack

- **Frontend:** React single-page application built with Vite.
- **Backend:** Python 3.14.10, FastAPI, and Pydantic request/response models.
- **Persistence:** PostgreSQL through SQLAlchemy; Alembic manages schema revisions.
- **Authentication:** Argon2 password hashes and signed JWT bearer access tokens.
- **AI:** OpenAI Responses API, with the model and timeout configured in the backend environment.
- **Live chat:** Authenticated FastAPI WebSocket, with HTTP chat as a setup-failure fallback.

## Repository layout

```text
frontend/
  src/                         React screens, API client, and styles
  package.json                 Vite development and production-build commands
backend/
  app/api/                     Authentication, chat, admin, and WebSocket routes
  app/core/                    Settings, security helpers, limits, and response cache
  app/db/                      SQLAlchemy base and session dependency
  app/models/                  User, conversation, and message models
  app/schemas/                 Validated API request and response models
  app/services/                Chat orchestration and AI provider integration
  migrations/                  Alembic environment and schema revisions
  scripts/                     Trusted operator utilities, including admin provisioning
  tests/                       Backend API tests with an isolated SQLite database
docs/                          Architecture and deployment guides
docker-compose.yml             Local PostgreSQL service
render.yaml                    Render API and database blueprint
```

## Request flow

1. The browser sends HTTP requests with a bearer token. For live chat, it opens a WebSocket and sends the token in the first frame.
2. FastAPI verifies the JWT, loads the corresponding user from PostgreSQL, and applies account ownership and admin-role checks.
3. Chat requests load recent messages, call the AI provider from the backend, and persist successful user/assistant turns.
4. The server returns saved turns over HTTP or broadcasts them to active sockets for that conversation.

The frontend stores the token in browser `sessionStorage`. The API does not store JWT sessions in the database. WebSocket authentication is separate from the URL; the browser token is sent after the socket opens.

Registration returns a generic `202 Accepted` response for both new and already-registered email addresses. A newly created account must sign in separately; login uses the same error response for an unknown address and an incorrect password, and verifies unknown accounts against a process-generated dummy password hash.

WebSocket authentication and conversation ownership checks run in FastAPI's threadpool. Each check owns a short-lived SQLAlchemy session that is closed before the connection is marked ready. Each chat turn also runs in the threadpool with its own session, which is closed when the turn succeeds or fails. A database failure during the handshake closes the socket with a generic temporary-unavailability reason; a failure during message processing sends a generic 503 error packet. Database details are not sent to clients. The frontend falls back to HTTP only when a live connection fails before a message is sent; it does not retry an uncertain sent turn automatically.

## Concurrent chat turns

HTTP and WebSocket turns use the same `create_chat_turn` service. Before loading message history, it acquires a PostgreSQL `SELECT ... FOR UPDATE NOWAIT` lock on the owned conversation row. One turn proceeds at a time for that conversation; an overlapping turn is rejected with HTTP 409 or a WebSocket error packet with status 409, so the client can retry after the active turn completes. Different conversation rows do not contend on this lock. Because the lock is held through the AI request and the final transaction, another turn cannot build context from stale history or persist ahead of the active turn.

The lock is database-backed and coordinates application processes that share PostgreSQL. It does not require an in-memory lock or schema change. The active turn holds its row lock and database connection during the provider request (bounded by the configured provider timeout) and until commit or rollback. Pool capacity can therefore limit simultaneous turns across different conversations. Provider failures persist neither message; persistence errors roll back the user and assistant message together. On process or connection failure, PostgreSQL releases the lock and rolls back uncommitted writes. A provider response may be lost if the process fails before commit, and callers must check history before manually retrying an uncertain request.

The ordinary backend suite uses isolated SQLite and does not verify PostgreSQL row-lock behavior. The opt-in PostgreSQL concurrency suite uses a temporary cluster created by `backend/scripts/run_postgres_concurrency_tests.py`; it disables TCP listening, uses a private Unix socket and temporary credentials, and removes the cluster after the run. It must not be pointed at an application database.

## Data model

- **`users`** — UUID, normalized unique email, password hash, assistant name, theme, nullable `admin_granted`, and creation timestamp.
- **`conversations`** — UUID, owning user, title, category, creation time, and update time.
- **`messages`** — UUID, conversation, role, content, optional rating and feedback, optional response metrics, and creation time.

Foreign keys cascade deletion from users to conversations and from conversations to messages. Database constraints limit message roles, conversation categories, theme values, and ratings. Indexes support owner-scoped conversation lists, category filtering, message history, and analytics queries.

Admin privileges are stored on the user row. Public registration does not accept or derive the privilege. An operator with trusted shell and database access can grant or revoke the role for an existing account with `backend/scripts/admin_provision.py`. See the deployment guide for identity verification, execution, and migration rollback procedures.

## API surface

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Liveness check; reports that the API process is responding without requiring PostgreSQL |
| `GET` | `/ready` | Readiness check; runs a lightweight database query and returns 503 when PostgreSQL is unavailable |
| `POST` | `/api/auth/register` | Create a normal user account |
| `POST` | `/api/auth/login` | Verify credentials and issue a bearer token |
| `GET` | `/api/auth/me` | Return the authenticated user and current admin status |
| `POST` | `/api/conversations` | Create a conversation |
| `GET` | `/api/conversations` | List the current user's conversations; supports limit, offset, and category filter |
| `GET` | `/api/conversations/{conversation_id}` | Load a conversation and a page of messages |
| `POST` | `/api/conversations/{conversation_id}/messages` | Submit a chat turn over HTTP |
| `WS` | `/api/conversations/{conversation_id}/live` | Authenticate and exchange live chat turns |
| `GET`, `PUT` | `/api/preferences` | Read or update assistant name and theme |
| `PATCH` | `/api/conversations/{conversation_id}` | Update conversation category |
| `PUT` | `/api/conversations/{conversation_id}/messages/{message_id}/feedback` | Save feedback for an assistant response |
| `GET` | `/api/admin/analytics?days=7` | Read aggregate usage analytics; admin only |

FastAPI publishes interactive API documentation at `/docs` while the application is running.

## Security and operational boundaries

- Passwords are stored as Argon2 hashes; access tokens are signed and expire after 60 minutes by default.
- Conversation and message reads are scoped to the authenticated owner.
- Admin authorization reads the persisted user role; role claims in a client token do not grant admin access.
- CORS accepts configured explicit origins; wildcard origins are rejected while credentials are enabled.
- Login/registration and AI chat requests are rate-limited. AI replies are cached briefly per account and model.
- The connection manager, response cache, and rate limiters are in process memory. They are not shared between workers or instances. Use shared infrastructure before scaling beyond a single backend process.
- `/health` is a liveness check and remains available during database outages. `/ready` checks PostgreSQL with `SELECT 1`; it returns 200 when the database is reachable and a generic 503 when it is not. Connection acquisition and the PostgreSQL readiness query are bounded, and the check does not modify application data.
- If PostgreSQL becomes unavailable, readiness fails and database-dependent API requests return a generic 503. The response does not include database connection details.
- PostgreSQL uses a SQLAlchemy pool of 3 persistent connections plus up to 2 overflow connections per application process. Checkout and new connection waits are each bounded at 5 seconds. Stale pooled connections are checked with `pool_pre_ping`; timed connection recycling remains disabled because this repository does not establish a provider connection lifetime. SQLite tests do not receive PostgreSQL-specific pool or driver arguments.
- Pool capacity is per process: the maximum is `processes × instances × 5`, before migration or operator CLI connections. Render config starts Uvicorn without a worker override, but does not specify an instance count or database connection limit. Confirm both with the hosting/database operator before scaling.
- When the pool is exhausted, a request waits up to the checkout timeout and then receives the existing generic database-unavailable 503. The application does not retry arbitrary failed database operations, since a failed write may have an ambiguous commit outcome.

### Database engine lifecycle and diagnostics

The synchronous SQLAlchemy engine is created once when `app.db.session` is imported. `SessionLocal` and `/ready` share that engine; requests and WebSocket operations create short-lived sessions and close them in a dependency `finally` block or a session context manager. FastAPI's lifespan shuts down by disposing that same engine in a worker thread. Disposal closes idle pooled connections; it does not forcibly terminate sessions or connections already checked out, which remain owned by their operations and close or return normally.

Database failures are logged with a static operation label and exception class only. The logger deliberately omits exception text, SQL statements, bound parameters, URLs, and client content. HTTP and WebSocket clients continue to receive generic database-unavailable responses. The application does not implement a custom WebSocket shutdown protocol: the ASGI server controls graceful draining and shutdown timeouts. Idle WebSockets do not retain database sessions, while an in-flight message uses a short-lived session and must be allowed to finish or be cancelled by the server's configured shutdown policy.

## Schema changes

Alembic revisions are in `backend/migrations/versions/`. For local development, apply them with:

```bash
alembic -c backend/alembic.ini upgrade head
```

Run this only against the intended local or explicitly approved development database. The Render start command applies migrations during service startup. Revision `0006_admin_provisioning` adds a nullable role field without backfilling existing accounts. Its downgrade drops the field and loses explicit grants; inventory and recovery instructions are in [deployment.md](deployment.md#rollback-warning-for-administrator-grants).

### Migration and session integration checks

The opt-in migration/session suite executes Alembic `upgrade head` against a new disposable PostgreSQL cluster, inspects the resulting PostgreSQL catalog, compares table and column expectations with ORM metadata, checks server defaults, then upgrades to head again to verify a no-op. It does not use `Base.metadata.create_all()` as a substitute for migrations and never executes a downgrade. Run it from the backend directory with `python scripts/run_postgres_migration_tests.py` (or the backend virtual environment's Python executable). The runner requires locally installed PostgreSQL utilities and cleans up its temporary cluster on exit. Ordinary CI remains SQLite-only.

FastAPI request database dependencies close their SQLAlchemy session in a `finally` block. Closing a session releases its checked-out connection and rolls back an open transaction. Chat-turn code commits only after both messages are ready to persist and explicitly rolls back on provider or persistence failure. The opt-in integration suite checks connection check-in, rollback, and independent sessions using the migrated PostgreSQL schema. Existing HTTP and WebSocket tests cover generic database failure responses and WebSocket session closure.
