# Deployment

The deployment target is Vercel for the React/Vite frontend and Render for FastAPI plus PostgreSQL. `frontend/vercel.json` handles SPA route fallback. `render.yaml` defines the API service, health check, PostgreSQL connection, runtime secrets, and migration-on-start command. The API normalizes Render's standard PostgreSQL URL to the installed psycopg 3 driver.

## Local PostgreSQL connection modes

The current `docker-compose.yml` defines the PostgreSQL service only; the FastAPI backend runs directly on the host during local development. Compose maps the database's container port `5432` to `127.0.0.1:5433`, so host-run FastAPI uses the root `.env` `DATABASE_URL` with host `localhost` and port `5433`. Compose requires an explicitly set `POSTGRES_PASSWORD`; use the same URL-safe local value in the password portion of `DATABASE_URL`. The backend settings loader reads the repository-root `.env`; it does not load `backend/.env` automatically.

If a backend service is added to Compose later, override `DATABASE_URL` for that service with the Compose DNS hostname `db` and container port `5432`. The loopback-published host port is for clients on the Mac host and is not the service-to-service port. Render continues to use its database-provided `DATABASE_URL`; local host and Compose URLs do not apply to that deployment.

The checked-in root and backend environment examples leave `POSTGRES_PASSWORD` blank and use a placeholder in `DATABASE_URL`. Generate a unique local value, set it in both places, and keep the actual `.env` file untracked. Compose refuses to start with a missing or empty password.

## Configure Vercel

1. Import `rarjun07/AI-powered-chatbot` in Vercel.
2. Set the project Root Directory to `frontend`, use the Vite framework preset, and build with `npm run build` to `dist`.
3. After Render provides the API URL, set `VITE_API_BASE_URL` to `https://<api-service>.onrender.com/api` and redeploy.

## Configure Render

1. Create a Blueprint from the repository and select `render.yaml`. Render probes `/ready` for service readiness; the endpoint returns 200 after a successful PostgreSQL check and 503 when the database cannot be reached.
2. Use the frontend's deployed HTTPS origin for `CORS_ALLOWED_ORIGINS` (no path or trailing slash).
3. Enter the OpenAI API key in Render's secret prompt.
4. The service applies Alembic migrations before starting FastAPI. `/health` reports process liveness independently of PostgreSQL; Render uses `/ready` to check that the API can reach its database.
5. Confirm the API's deployment URL and `VITE_API_BASE_URL` in Vercel match, then verify sign-in and WebSocket chat.

## Provision administrator access

Admin privileges are stored on the user record and are never assigned by public registration or by email matching. Only an operator with trusted shell access and database credentials can grant or revoke the role with the backend CLI. Before granting access, verify the person's identity through your organization's trusted process; an email address entered during public registration is not verified by this application.

The old `ADMIN_EMAILS` setting no longer grants access. When deploying this change, existing accounts that previously received admin access from that setting will lose that access until an operator verifies and explicitly provisions them. The migration adds a nullable field and does not rewrite existing user rows. After applying the schema migration, provision each intended administrator explicitly. Run the command from the `backend` directory with the intended environment's database URL configured:

```bash
python -m scripts.admin_provision grant admin@example.com
```

The CLI asks the operator to confirm the exact action and email. Revoke a role with `python -m scripts.admin_provision revoke admin@example.com`. Do not expose this command through a public API or include database credentials in scripts or chat. The command changes only the named existing account; it does not create accounts.

### Rollback warning for administrator grants

Revision `0006_admin_provisioning` stores grants in `users.admin_granted`. Its downgrade drops that column, so every explicit grant made after upgrading is permanently lost unless it is captured or the database is restored from a backup. Before downgrading to a schema before this revision, inventory the granted accounts and store the inventory securely with restricted access:

```sql
SELECT id, email FROM users WHERE admin_granted IS TRUE;
```

Do not include passwords, password hashes, tokens, or database connection details in the inventory. Once the upgraded schema and application are restored, verify the inventoried people and that their accounts still exist, then grant each account again through the CLI above. The schema migration does not restore grants from an inventory automatically. If restoring a database backup that already contains `admin_granted`, verify the restored grants against the approved administrator list before reopening admin access.

## Migration downgrade impact

Review the downgrade body for the exact target revision before rolling back. Downgrades from the current chain have these effects:

- `0006_admin_provisioning` drops `users.admin_granted`; inventory authorized administrator accounts first because explicit grants are lost.
- `0005_admin_analytics` drops `messages.served_from_cache` and `messages.response_time_ms`; collected response metrics are lost.
- `0004_category_filter_index` removes only the category-filter index.
- `0003_personalization` drops user preference columns, conversation category, and message rating/feedback columns; values stored in those fields are lost.
- `0002_message_history_index` replaces one message index with its predecessor index.
- `0001_initial` drops all application tables and their data.

The repository's opt-in migration integration tests upgrade a blank disposable PostgreSQL cluster to head and verify the migrated schema. They do not execute downgrades because several revisions are destructive. To run the suite, change to `backend` and run `python scripts/run_postgres_migration_tests.py`; the script creates a temporary cluster with a private Unix socket, disables TCP listening, uses generated temporary credentials, and removes the cluster on exit. It requires local PostgreSQL command-line utilities. The suite does not use or modify the application's local database. The ordinary backend pytest suite continues to use SQLite.

The frontend API URL and backend CORS origin depend on each other's generated URLs, so configure Vercel first with the placeholder API URL, create the Render Blueprint with the actual Vercel origin, then update the Vercel API URL and redeploy.

If PostgreSQL becomes unavailable after startup, `/health` can continue returning 200 while `/ready` returns a generic 503. Database-dependent API requests also return a generic 503. Readiness responses do not include connection strings or database error details.

## PostgreSQL connection pool

The API uses a SQLAlchemy pool with `DATABASE_POOL_SIZE=3` and `DATABASE_MAX_OVERFLOW=2` by default. These limits are per application process, for at most five application connections per process. `DATABASE_POOL_TIMEOUT_SECONDS=5` bounds waiting for a free pooled connection, and `DATABASE_CONNECT_TIMEOUT_SECONDS=5` bounds new PostgreSQL connection establishment. `pool_pre_ping` remains enabled to detect stale connections when they are checked out. Timed recycling is disabled because the repository does not establish a PostgreSQL provider connection lifetime.

The defaults are deliberately conservative, but the repository does not establish the PostgreSQL plan's connection limit or the maximum number of Render instances. The Render command starts one Uvicorn worker per instance unless changed; total possible application connections are therefore `worker processes × instances × 5`, plus migration and operator-tool connections. Confirm the database limit and deployment instance count before scaling, then size the pool so all processes and maintenance operations fit within that limit.

When all pooled and overflow connections are in use, another request waits up to five seconds for checkout. If no connection becomes available, SQLAlchemy raises a pool timeout and the API returns its generic 503 database-unavailable response. The application intentionally does not automatically retry arbitrary failed transactions: after a connection failure, a write's commit status may be uncertain, and retrying could duplicate work. Retry only operations with an explicit idempotency guarantee.

The API creates one SQLAlchemy engine for its process and disposes it from FastAPI's lifespan shutdown after the server's graceful-drain phase. Disposal closes idle pooled connections; it does not forcibly close connections still checked out by active work. WebSocket authentication and each chat turn own short-lived sessions, while an idle socket holds no database session. Uvicorn controls how long in-flight requests and WebSockets may drain during process shutdown; no custom WebSocket termination protocol is configured.

Database failure logs record a static operation label and exception class. They do not include driver exception text, SQL statements, parameters, connection URLs, tokens, or chat content. Client responses remain generic. Operational diagnostics should use database-provider metrics and restricted server-side observability rather than enabling SQLAlchemy parameter or statement logging in production.

## Hosting plan

The Blueprint currently sets both Render services to the free plan to prevent surprise charges. This is for a short demo only: free Render Postgres expires after 30 days and is deleted after its grace period; free web services can spin down after inactivity. Choose a paid database plan before storing data you need to keep. The frontend is a static Vercel deployment and reads only the public API base URL; credentials remain on the backend.

See [Render's free plan limits](https://render.com/docs/free) and [Vercel's Vite deployment guide](https://vercel.com/docs/frameworks/frontend/vite).
