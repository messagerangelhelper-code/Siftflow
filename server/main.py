"""SiftFlow server: sends each job to the AI that does it best, and keeps the credits.

Render settings (Environment):
  SUPABASE_URL            the CashCow Supabase project URL (default below)
  SUPABASE_SERVICE_KEY    service role / secret key (server only, never in the app)
  ANTHROPIC_API_KEY       Claude: build, write, scripts
  DEEPSEEK_API_KEY        DeepSeek: research
  ALLOWED_ORIGINS         comma-separated sites allowed to call this server
Optional: CLAUDE_MODEL, DEEPSEEK_MODEL, FREE_CREDITS
"""

import logging
import os
import time
import uuid
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("siftflow")

SUPABASE_URL = (os.environ.get("SUPABASE_URL") or "https://wbugdujmydwmzemccbiy.supabase.co").strip().rstrip("/")
SUPABASE_SERVICE_KEY = (os.environ.get("SUPABASE_SERVICE_KEY") or "").strip()
ANTHROPIC_API_KEY = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
DEEPSEEK_API_KEY = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
CLAUDE_MODEL = (os.environ.get("CLAUDE_MODEL") or "claude-sonnet-5-5").strip()
DEEPSEEK_MODEL = (os.environ.get("DEEPSEEK_MODEL") or "deepseek-chat").strip()
FREE_CREDITS = int(os.environ.get("FREE_CREDITS") or 20)
ALLOWED_ORIGINS = [o.strip() for o in (os.environ.get("ALLOWED_ORIGINS")
                   or "https://siftflow.onrender.com").split(",") if o.strip()]

# Credits each job costs the customer (1 credit is about 10 cents).
CREDITS = {"write": 2, "research": 2}
MAX_PROMPT = 4000

logger.info("SiftFlow config: supabase key set=%s, claude key set=%s, deepseek key set=%s",
            bool(SUPABASE_SERVICE_KEY), bool(ANTHROPIC_API_KEY), bool(DEEPSEEK_API_KEY))

app = FastAPI(title="SiftFlow API")
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["GET", "POST"],
                   allow_headers=["Authorization", "Content-Type"])


# ---------------------------------------------------------------- Supabase

def _db_headers() -> dict:
    # Newer Supabase secret keys (sb_secret_...) go only in the apikey header.
    h = {"apikey": SUPABASE_SERVICE_KEY, "Content-Type": "application/json"}
    if not SUPABASE_SERVICE_KEY.startswith("sb_"):
        h["Authorization"] = f"Bearer {SUPABASE_SERVICE_KEY}"
    return h


async def rpc(name: str, args: dict):
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(f"{SUPABASE_URL}/rest/v1/rpc/{name}", json=args, headers=_db_headers())
    if r.status_code >= 300:
        logger.error("Supabase %s failed (%s): %s", name, r.status_code, r.text[:200])
        raise HTTPException(status_code=503, detail="SiftFlow's database isn't reachable right now. Try again soon.")
    return r.json()


async def db_insert(table: str, row: dict) -> None:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(f"{SUPABASE_URL}/rest/v1/{table}", json=row, headers=_db_headers())
    if r.status_code >= 300:
        logger.error("Insert into %s failed (%s): %s", table, r.status_code, r.text[:200])
        raise HTTPException(status_code=503, detail="SiftFlow's database isn't reachable right now. Try again soon.")


async def db_update(table: str, row_id: str, values: dict) -> None:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.patch(f"{SUPABASE_URL}/rest/v1/{table}?id=eq.{row_id}", json=values, headers=_db_headers())
    if r.status_code >= 300:
        logger.error("Update of %s failed (%s): %s", table, r.status_code, r.text[:200])


async def db_select(path: str) -> list:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(f"{SUPABASE_URL}/rest/v1/{path}", headers=_db_headers())
    if r.status_code >= 300:
        logger.error("Select %s failed (%s): %s", path.split("?")[0], r.status_code, r.text[:200])
        raise HTTPException(status_code=503, detail="SiftFlow's database isn't reachable right now. Try again soon.")
    return r.json()


async def current_user(authorization: str) -> dict:
    """The signed-in CashCow user, from the app's Supabase sign-in token."""
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token or not SUPABASE_SERVICE_KEY:
        raise HTTPException(status_code=401, detail="Please sign in.")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{SUPABASE_URL}/auth/v1/user",
                                 headers={"apikey": SUPABASE_SERVICE_KEY, "Authorization": f"Bearer {token}"})
        data = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        data = {}
    if not data.get("id"):
        raise HTTPException(status_code=401, detail="Your sign-in has expired. Please sign in again.")
    return {"id": data["id"], "email": data.get("email", "")}


# ---------------------------------------------------------------- the AIs

WRITE_SYSTEM = ("You are SiftFlow's builder and writer. Do what the user asks: write, plan, draft scripts, "
                "or write code. Be clear and practical. Use short headings and lists where they help.")
RESEARCH_SYSTEM = ("You are SiftFlow's researcher. Write a clear research report on the user's question: "
                   "a short summary first, then the key findings with specifics, then open questions. "
                   "You can't browse the web, so say when something may be out of date and never invent sources.")


class AIError(Exception):
    pass


async def ask_claude(prompt: str) -> tuple[str, float]:
    if not ANTHROPIC_API_KEY:
        raise AIError("Claude isn't set up yet.")
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post("https://api.anthropic.com/v1/messages", json={
            "model": CLAUDE_MODEL, "max_tokens": 4000, "system": WRITE_SYSTEM,
            "messages": [{"role": "user", "content": prompt}],
        }, headers={"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    if r.status_code != 200:
        logger.error("Claude refused (%s): %s", r.status_code, r.text[:300])
        raise AIError("Claude couldn't finish this one.")
    data = r.json()
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    u = data.get("usage", {})
    # Rough cost in cents for the admin numbers (update when prices change).
    cost = (u.get("input_tokens", 0) * 3 + u.get("output_tokens", 0) * 15) / 1_000_000 * 100
    return text, cost


async def ask_deepseek(prompt: str) -> tuple[str, float]:
    if not DEEPSEEK_API_KEY:
        raise AIError("DeepSeek isn't set up yet.")
    async with httpx.AsyncClient(timeout=180) as client:
        r = await client.post("https://api.deepseek.com/chat/completions", json={
            "model": DEEPSEEK_MODEL, "max_tokens": 4000,
            "messages": [{"role": "system", "content": RESEARCH_SYSTEM}, {"role": "user", "content": prompt}],
        }, headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}", "Content-Type": "application/json"})
    if r.status_code != 200:
        logger.error("DeepSeek refused (%s): %s", r.status_code, r.text[:300])
        raise AIError("DeepSeek couldn't finish this one.")
    data = r.json()
    text = data["choices"][0]["message"]["content"]
    u = data.get("usage", {})
    cost = (u.get("prompt_tokens", 0) * 0.3 + u.get("completion_tokens", 0) * 1.2) / 1_000_000 * 100
    return text, cost


ROUTES = {"write": ("claude", ask_claude), "research": ("deepseek", ask_deepseek)}


# ---------------------------------------------------------------- endpoints

@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.get("/api/me")
async def me(authorization: str = Header(default="")):
    user = await current_user(authorization)
    credits = await rpc("sf_ensure_account", {"p_user": user["id"], "p_free": FREE_CREDITS})
    return {"email": user["email"], "credits": credits, "prices": CREDITS}


class JobRequest(BaseModel):
    kind: str = Field(..., pattern="^(write|research)$")
    prompt: str = Field(..., min_length=3, max_length=MAX_PROMPT)


@app.post("/api/jobs")
async def create_job(req: JobRequest, authorization: str = Header(default="")):
    user = await current_user(authorization)
    await rpc("sf_ensure_account", {"p_user": user["id"], "p_free": FREE_CREDITS})
    ai_name, run = ROUTES[req.kind]
    price = CREDITS[req.kind]
    job_id = str(uuid.uuid4())
    await db_insert("sf_jobs", {"id": job_id, "user_id": user["id"], "kind": req.kind, "ai": ai_name,
                                "prompt": req.prompt.strip(), "credits": price})
    balance = await rpc("sf_charge", {"p_user": user["id"], "p_amount": price, "p_job": job_id, "p_reason": req.kind})
    if balance == -1:
        await db_update("sf_jobs", job_id, {"status": "failed", "error": "not enough credits", "credits": 0,
                                            "finished_at": datetime.now(timezone.utc).isoformat()})
        raise HTTPException(status_code=402, detail=f"You need {price} credits for this. Top up to keep going.")
    started = time.time()
    try:
        text, cost = await run(req.prompt.strip())
    except (AIError, httpx.HTTPError, KeyError, ValueError) as e:
        balance = await rpc("sf_credit", {"p_user": user["id"], "p_amount": price, "p_job": job_id, "p_reason": "refund"})
        msg = str(e) if isinstance(e, AIError) else f"{ai_name.title()} took too long or didn't answer."
        await db_update("sf_jobs", job_id, {"status": "failed", "error": msg[:300], "credits": 0,
                                            "finished_at": datetime.now(timezone.utc).isoformat()})
        raise HTTPException(status_code=502, detail=f"{msg} Your credits were given back.")
    await db_update("sf_jobs", job_id, {"status": "done", "result": text, "cost_cents": round(cost, 4),
                                        "finished_at": datetime.now(timezone.utc).isoformat()})
    logger.info("Job %s (%s via %s) done in %.1fs", job_id[:8], req.kind, ai_name, time.time() - started)
    return {"id": job_id, "kind": req.kind, "ai": ai_name, "result": text, "credits": balance}


@app.get("/api/library")
async def library(authorization: str = Header(default="")):
    user = await current_user(authorization)
    rows = await db_select(f"sf_jobs?user_id=eq.{user['id']}&status=eq.done"
                           "&select=id,kind,ai,prompt,result,created_at&order=created_at.desc&limit=50")
    return {"items": rows}
