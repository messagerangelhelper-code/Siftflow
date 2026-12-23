# SiftFlow

One app that sends each job to the AI that does it best.

- `web/` – the app (static site on Render: siftflow)
- `server/` – the API (Python/FastAPI web service on Render: siftflow-api)
- `supabase/migrations/` – database changes (all schema changes go here)

Server settings on Render: `SUPABASE_SERVICE_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`
(keys stay on the server, never in the app).
