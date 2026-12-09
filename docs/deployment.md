# Day 13 deployment

The deployment target is Vercel for the React/Vite frontend and Render for FastAPI plus PostgreSQL. `frontend/vercel.json` handles SPA route fallback. `render.yaml` defines the API service, health check, PostgreSQL connection, runtime secrets, and migration-on-start command. The API normalizes Render's standard PostgreSQL URL to the installed psycopg 3 driver.

## Configure Vercel

1. Import `rarjun07/AI-powered-chatbot` in Vercel.
2. Set the project Root Directory to `frontend`, use the Vite framework preset, and build with `npm run build` to `dist`.
3. After Render provides the API URL, set `VITE_API_BASE_URL` to `https://<api-service>.onrender.com/api` and redeploy.

## Configure Render

1. Create a Blueprint from the repository and select `render.yaml`.
2. Use the frontend's deployed HTTPS origin for `CORS_ALLOWED_ORIGINS` (no path or trailing slash).
3. Enter the OpenAI API key in Render's secret prompt. Set `ADMIN_EMAILS` to the trusted admin addresses, or leave it empty.
4. Wait for `/health` to report `{"status":"ok"}`. The service applies Alembic migrations before starting FastAPI.
5. Confirm the API's deployment URL and `VITE_API_BASE_URL` in Vercel match, then verify sign-in and WebSocket chat.

The frontend API URL and backend CORS origin depend on each other's generated URLs, so configure Vercel first with the placeholder API URL, create the Render Blueprint with the actual Vercel origin, then update the Vercel API URL and redeploy.

## Hosting plan

The Blueprint currently sets both Render services to the free plan to prevent surprise charges. This is for a short demo only: free Render Postgres expires after 30 days and is deleted after its grace period; free web services can spin down after inactivity. Choose a paid database plan before storing data you need to keep. The frontend is a static Vercel deployment and reads only the public API base URL; credentials remain on the backend.

See [Render's free plan limits](https://render.com/docs/free) and [Vercel's Vite deployment guide](https://vercel.com/docs/frameworks/frontend/vite).
