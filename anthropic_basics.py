import json  # json.loads(): bytes -> dict (parses the request body in the mock)
import os  # os.getenv(): read environment variables
import sys  # sys.exit(1): stop the script with a failure code

import anthropic  # official SDK; also exposes typed exception classes
import httpx2  # same library as Day 5; the SDK uses it underneath
from dotenv import load_dotenv  # loads .env into os.environ

load_dotenv()  # call once at startup, before any os.getenv()

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")  # 2nd arg = default, like a C++ default parameter
SYSTEM_PROMPT = "You are a concise assistant. Answer in one sentence."  # constant: UPPER_SNAKE_CASE
MESSAGES = [{"role": "user", "content": "What is FastAPI?"}]  # only "user"/"assistant" roles allowed here
MOCK_KEY = "mock-key"  # fake key, only the mock accepts it


def error_response(status: int, error_type: str, message: str) -> httpx2.Response:
    # Anthropic's real error body shape: {"type": "error", "error": {"type": ..., "message": ...}}
    return httpx2.Response(
        status,  # HTTP status code
        json={"type": "error", "error": {"type": error_type, "message": message}},  # json= serializes the dict for us
    )


def mock_handler(request: httpx2.Request) -> httpx2.Response:
    # Called instead of the network. Receives the exact request the SDK built.
    body = json.loads(request.content)  # request.content is raw bytes -> dict

    sent_key = request.headers.get("x-api-key") or request.headers.get("authorization", "").removeprefix("Bearer ")  # key may arrive in either header; removeprefix strips the "Bearer " text
    if sent_key != MOCK_KEY:  # compare the extracted key to the one the mock accepts
        return error_response(401, "authentication_error", "invalid x-api-key")

    roles = [m["role"] for m in body.get("messages", [])]  # list comprehension: collect every role
    if not roles or roles[0] != "user" or any(r not in ("user", "assistant") for r in roles):
        # any(...) is true if at least one item matches, like std::any_of
        return error_response(
            400,
            "invalid_request_error",
            "messages: roles must be 'user' or 'assistant', and the first must be 'user'",
        )

    text = f"(mock) system={body.get('system')!r}; {len(roles)} message(s); model={body['model']}"  # !r = repr(), shows quotes
    words = text.split()  # split on whitespace -> list of words
    stop_reason = "end_turn"  # normal finish
    if len(words) > body["max_tokens"]:  # crude token limit: 1 word ~ 1 token
        text = " ".join(words[: body["max_tokens"]])  # slice [:n] = first n items
        stop_reason = "max_tokens"  # truncated, same signal the real API gives

    return httpx2.Response(
        200,
        json={
            "id": "msg_mock",
            "type": "message",
            "role": "assistant",
            "model": body["model"],
            "content": [{"type": "text", "text": text}],  # a LIST of blocks, even for plain text
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 25, "output_tokens": len(text.split())},
        },
    )


def build_client() -> tuple[anthropic.Anthropic, bool]:
    # tuple[...] return type = "returns two values", like std::pair<Client, bool>
    api_key = os.getenv("ANTHROPIC_API_KEY")  # None if the variable is not set
    if api_key:  # real mode
        return anthropic.Anthropic(api_key=api_key), False
    mock_client = httpx2.Client(transport=httpx2.MockTransport(mock_handler))  # httpx2 client that never touches the network
    return anthropic.Anthropic(api_key=MOCK_KEY, http_client=mock_client), True


def main() -> None:
    client, is_mock = build_client()  # tuple unpacking, like C++ structured bindings
    print(f"Mode: {'MOCK' if is_mock else 'REAL'} | model: {MODEL}")

    try:
        response = client.messages.create(
            model=MODEL,  # which model to run
            max_tokens=300,  # REQUIRED: hard cap on reply length
            system=SYSTEM_PROMPT,  # top-level parameter, NOT inside messages
            messages=MESSAGES,  # conversation history, user/assistant only
        )
    except anthropic.APIStatusError as exc:  # any non-2xx reply (400, 401, 404, 429...)
        print(f"API error {exc.status_code}: {exc.message}")  # exc.status_code = the HTTP status
        sys.exit(1)  # non-zero exit code = failure, like return 1 from main
    except anthropic.APIConnectionError as exc:  # network down, DNS failure, timeout
        print(f"Could not reach the API: {exc}")
        sys.exit(1)

    text = "".join(
        block.text for block in response.content if block.type == "text"  # check block.type before .text
    )  # generator expression: join all text blocks into one string

    print(f"Reply: {text}")
    print(f"Tokens: in={response.usage.input_tokens} out={response.usage.output_tokens}")
    print(f"Stop reason: {response.stop_reason}")  # end_turn = finished, max_tokens = cut off


if __name__ == "__main__":  # run main() only when executed directly, not when imported
    main()
