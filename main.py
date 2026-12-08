# ============================================================
# main.py: FastAPI app (Month 2, through m2d12)
# Run:  uvicorn main:app --reload
# ============================================================
import os                                          # read environment variables
from typing import AsyncIterator, Literal, Optional   # AsyncIterator = type of an async generator's output

import httpx                                       # async HTTP client (Day 5)
from dotenv import load_dotenv                     # loads .env into environment variables
from fastapi import FastAPI, HTTPException, Request   # Request = access to the raw incoming request
from fastapi.middleware.cors import CORSMiddleware    # lets the browser frontend call this API (Day 4)
from fastapi.responses import JSONResponse, StreamingResponse   # StreamingResponse = sends a generator's output chunk by chunk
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

# NEW (m2d12): tunable limits live in config, not buried inside function bodies
MAX_HISTORY_CHARS = 12_000                         # 12_000 == 12000; underscores are only a readability separator in Python numbers

# NEW (m2d12): replaces the old single SYSTEM_PROMPT constant
SYSTEM_PROMPTS: dict[str, str] = {                 # dict[str, str] = type hint, like Java's Map<String, String>
    "support": (                                   # ( "..." "..." ) = adjacent string literals auto-join into ONE string
        "You are a friendly customer support agent. "
        "Be concise and empathetic. If you don't know an answer, "
        "say so and offer to escalate to a human. Never invent policies."
    ),
    "coding": (
        "You are a senior software engineer. "
        "Give correct, minimal code in fenced blocks, then a short explanation. "
        "Point out edge cases and bugs you notice."
    ),
    "general": (
        "You are a helpful assistant. Keep answers concise."   # same text as your old SYSTEM_PROMPT
    ),
}

# NEW (m2d12): type alias. Literal[...] = value must be exactly one of these (like a Java enum).
# Defined once here, so adding a mode later = edit this line + the dict above, nothing else.
Mode = Literal["support", "coding", "general"]

# ------------------------------------------------------------
# 2. CLIENTS: create once, reuse for every request
# ------------------------------------------------------------
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
llm_client = AsyncOpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)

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
# 5. PYDANTIC MODELS (Day 3 + Day 10 + Day 12)
# ------------------------------------------------------------
class ItemCreate(BaseModel):                       # what the client SENDS
    name: str = Field(min_length=1, max_length=100)


class ItemResponse(BaseModel):                     # what the server RETURNS
    id: int
    name: str
    created_at: Optional[str] = None               # optional with default None


class HistoryMessage(BaseModel):                   # one past turn in a conversation
    role: Literal["user", "assistant"]             # "system" is deliberately NOT allowed: clients can't inject their own system prompt
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[HistoryMessage] = []             # defaults to empty on first message (Pydantic copies it safely)
    mode: Mode = "general"                         # NEW (m2d12): "= 'general'" makes it optional; any value outside Mode -> automatic 422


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
def build_messages(req: ChatRequest) -> list[dict]:     # shared by /chat and /chat/stream (DRY)
    # NEW (m2d12): GUARD. Runs before any paid LLM call, so rejected requests cost $0.
    total_chars = sum(len(m.content) for m in req.history) + len(req.message)
    # sum(<generator>) = add up len() of every history item; like stream().mapToInt(...).sum() in Java
    if total_chars > MAX_HISTORY_CHARS:
        raise HTTPException(                       # stops this function immediately and returns the HTTP error
            status_code=400,                       # 400 = client sent something we won't process
            detail=f"Conversation too long ({total_chars} chars, max {MAX_HISTORY_CHARS}). Start a new chat.",
        )                                          # message tells the user what to DO, not just what failed

    system_prompt = SYSTEM_PROMPTS[req.mode]       # NEW (m2d12): direct lookup is safe because Literal already guaranteed a valid key
    messages = [{"role": "system", "content": system_prompt}]   # 1) system prompt first, always server-chosen
    messages += [m.model_dump() for m in req.history]           # 2) past turns (model_dump: object -> dict)
    messages.append({"role": "user", "content": req.message})   # 3) the new message last
    return messages


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:  # req is parsed + validated BEFORE this body runs
    messages = build_messages(req)                 # guard + mode prompt both happen inside this call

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


# ------------------------------------------------------------
# 9. POST /chat/stream (m2d11): same input as /chat, but tokens arrive one by one
# ------------------------------------------------------------
async def token_stream(messages: list[dict]) -> AsyncIterator[str]:   # async def + yield = ASYNC GENERATOR (lazy Iterator<String> in Java)
    try:
        stream = await llm_client.chat.completions.create(   # await = wait for the connection to open, NOT for the full answer
            model=LLM_MODEL,
            messages=messages,
            max_completion_tokens=1000,
            stream=True,                           # THE key switch: returns an async iterator of chunks instead of one finished reply
        )
        async for chunk in stream:                 # async for = for-each where each step may wait on the network
            if not chunk.choices:                  # some chunks have an empty choices list; [0] would raise IndexError
                continue                           # skip to the next chunk (same as C++/Java continue)
            delta = chunk.choices[0].delta.content # delta = only the NEW text in this chunk, not the whole message so far
            if delta:                              # first/last chunks have content=None; yielding None would crash the stream
                yield delta                        # hand ONE piece to StreamingResponse, then pause until it asks for the next
    except APIError as e:                          # same error base class you already use in /chat
        # The 200 status line is already sent once the first chunk goes out,
        # so HTTPException can't work here. Report the error inside the stream instead.
        yield f"\n[stream error: {type(e).__name__}]"   # class name only: never leak raw messages/keys to the client


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest) -> StreamingResponse:   # req is validated BEFORE streaming starts (bad input still gets a normal 422)
    # NOTE (m2d12): build_messages(req) is evaluated HERE, before StreamingResponse exists.
    # So the 400 guard still returns a clean HTTP error instead of failing mid-stream.
    return StreamingResponse(
        token_stream(build_messages(req)),         # pass the generator OBJECT; StreamingResponse calls next() on it for you
        media_type="text/plain",                   # plain text = easiest for the Day 18 fetch() reader
        headers={
            "Cache-Control": "no-cache",           # stop caches from holding the stream
            "X-Accel-Buffering": "no",             # tell nginx-style proxies not to buffer, or tokens arrive in one lump in production
        },
    )