# SiftFlow

One app that sends each job to the AI that does it best.

- `web/` – the app (Render static site **siftflow**: https://siftflow-e7oj.onrender.com)
- Server – runs inside the CashCow API for now: `siftflow.py` in the `cashcow-` repo, routes under `/api/sf/`
  (Render service cashcow-reviews-api). Keys stay there, never in the app: `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`.
- `supabase/migrations/` – database changes (all schema changes go here)
