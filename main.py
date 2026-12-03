# ============================================================
# main.py: FastAPI app (Month 2, through m2d10)
# Run:  uvicorn main:app --reload
# ============================================================
import os                                          # read environment variables
from typing import Literal, Optional               # Literal = exact allowed values; Optional[X] = X or None

import httpx                                       # async HTTP client (Day 5)
from dotenv import load_dotenv                     # loads .env into environment variables
from fastapi import FastAPI, HTTPException, Request   # Request = access to the raw incoming request
from fastapi.middleware.cors import CORSMiddleware    # lets the browser frontend call this API (Day 4)
from fastapi.responses import JSONResponse            # build a JSON response by hand
from openai import APIError, AsyncOpenAI              # APIError = base class of all SDK errors; Async = non-blocking client
from pydantic import BaseModel, Field                 # BaseModel = typed schema; Field = extra validation rules
from supabase import Client, create_client            # Supabase Python client (Day 6)

# ------------------------------------------------------------
# 1. CONFIG: load .env FIRST, then read variables, fail fast if missing
# ------------------------------------------------------------
load_dotenv()                                      # must run before any os.getenv() below

SUPABASE_URL = os.getenv("SUPABASE_URL")           # UPPER_CASE = constant (like #define in C++)
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
LLM_API_KEY = os.getenv("LLM_API_KEY")
LLM_BASE_URL = os.getenv("LLM_BASE_URL")
LLM_MODEL = os.getenv("LLM_MODEL")

REQUIRED = {                                       # dict: name -> value, so the error says WHICH key is missing
    "SUPABASE_URL": SUPABASE_URL,
    "SUPABASE_KEY": SUPABASE_KEY,
    "LLM_API_KEY": LLM_API_KEY,
    "LLM_BASE_URL": LLM_BASE_URL,
    "LLM_MODEL": LLM_MODEL,
}
missing = [name for name, value in REQUIRED.items() if not value]   # list comprehension: filter in one line
if missing:
    raise RuntimeError(f"Missing environment variables: {', '.join(missing)}")  # crash at startup, not mid-request

# ------------------------------------------------------------
# 2. CLIENTS: create once, reuse for every request
# ------------------------------------------------------------
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
llm_client = AsyncOpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)

SYSTEM_PROMPT = "You are a helpful assistant. Keep answers concise."

# ------------------------------------------------------------
# 3. APP + MIDDLEWARE
# ------------------------------------------------------------
app = FastAPI(title="Month 2 API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],       # exact origin of the Next.js dev server; never "*" in production
    allow_credentials=True,                        # allow cookies / Authorization headers
    allow_methods=["*"],                           # GET, POST, DELETE, OPTIONS...
    allow_headers=["*"],
)


# ------------------------------------------------------------
# 4. GLOBAL ERROR HANDLER (Day 4)
#    HTTPException keeps its own status code; this only catches unexpected crashes.
# ------------------------------------------------------------
@app.exception_handler(Exception)                  # decorator: runs for any exception nobody else handled
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    print(f"[ERROR] {request.method} {request.url.path}: {type(exc).__name__}: {exc}")  # log server-side only
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},   # generic message: never leak internals to the client
    )


# ------------------------------------------------------------
# 5. PYDANTIC MODELS (Day 3 + Day 10)
# ------------------------------------------------------------
class ItemCreate(BaseModel):                       # what the client SENDS
    name: str = Field(min_length=1, max_length=100)


class ItemResponse(BaseModel):                     # what the server RETURNS
    id: int
    name: str
    created_at: Optional[str] = None               # optional with default None


class HistoryMessage(BaseModel):                   # one past turn in a conversation
    role: Literal["user", "assistant"]             # anything else -> automatic 422
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[HistoryMessage] = []             # defaults to empty on first message (Pydantic copies it safely)


class ChatResponse(BaseModel):
    response: str
    tokens_used: int


# ------------------------------------------------------------
# 6. BASIC ROUTES
# ------------------------------------------------------------
@app.get("/")
def root() -> dict:                                # plain def: FastAPI runs it in a threadpool
    return {"message": "API is running"}


@app.get("/external")                              # Day 5: async call to an external API
async def external() -> dict:
    url = "https://jsonplaceholder.typicode.com/todos/1"
    try:
        async with httpx.AsyncClient(timeout=10) as client:   # async with = auto-closes the client; timeout stops hangs
            r = await client.get(url)                          # await = pause here, let other requests run
            r.raise_for_status()                               # turn 4xx/5xx into an exception
    except httpx.HTTPError as e:                               # base class for every httpx error
        raise HTTPException(status_code=502, detail=f"External API failed: {type(e).__name__}")
    return r.json()


# ------------------------------------------------------------
# 7. ITEMS CRUD on Supabase (Day 7)
#    plain `def` on purpose: the supabase client is synchronous,
#    so FastAPI runs these in a threadpool instead of blocking the event loop.
# ------------------------------------------------------------
@app.get("/items", response_model=list[ItemResponse])
def list_items():
    result = supabase.table("items").select("*").execute()
    return result.data                             # list of dicts; response_model validates each one


@app.post("/items", response_model=ItemResponse, status_code=201)   # 201 = Created
def create_item(body: ItemCreate):
    result = supabase.table("items").insert({"name": body.name}).execute()
    if not result.data:                            # insert returned nothing -> something failed
        raise HTTPException(status_code=500, detail="Insert failed")
    return result.data[0]                          # the inserted row (first element of the list)


@app.delete("/items/{item_id}")                    # {item_id} = path parameter
def delete_item(item_id: int):                     # int type hint -> non-numeric id gives 422
    result = supabase.table("items").delete().eq("id", item_id).execute()   # .eq = WHERE id = item_id
    if not result.data:                            # nothing deleted -> that id didn't exist
        raise HTTPException(status_code=404, detail="Item not found")
    return {"deleted": item_id}


# ------------------------------------------------------------
# 8. POST /chat (Day 10): stateless LLM call; the client sends the history each time
# ------------------------------------------------------------
@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:  # req is parsed + validated BEFORE this body runs
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]   # 1) system prompt first
    messages += [m.model_dump() for m in req.history]           # 2) past turns (model_dump: object -> dict)
    messages.append({"role": "user", "content": req.message})   # 3) the new message last

    try:
        completion = await llm_client.chat.completions.create(
            model=LLM_MODEL,
            messages=messages,
            max_completion_tokens=1000,            # leave room for reasoning models to think
        )
    except APIError as e:                          # 401 / 404 / 429 / 5xx / connection errors
        raise HTTPException(status_code=502, detail=f"LLM provider error: {type(e).__name__}")
        # 502 = we're fine, the upstream service failed

    text = completion.choices[0].message.content or ""                  # content can be None
    tokens = completion.usage.total_tokens if completion.usage else 0   # usage can be missing

    return ChatResponse(response=text, tokens_used=tokens)