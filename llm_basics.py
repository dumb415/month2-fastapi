import os  # reads environment variables
import sys  # sys.exit() works like exit() in C

from dotenv import load_dotenv  # loads .env into the process environment
from openai import OpenAI, OpenAIError  # same SDK, different server

load_dotenv()  # call once at startup

API_KEY = os.getenv("LLM_API_KEY")  # generic names: the provider is now configuration, not code
BASE_URL = os.getenv("LLM_BASE_URL")  # which server receives the request
MODEL = os.getenv("LLM_MODEL")  # which model on that server

if not API_KEY or not BASE_URL or not MODEL:  # `or` chains conditions, like || in C
    sys.exit("Missing LLM_API_KEY, LLM_BASE_URL or LLM_MODEL. Check your .env file.")

client = OpenAI(
    api_key=API_KEY,
    base_url=BASE_URL,  # NEW: points the SDK at Groq instead of api.openai.com, like changing a host in a socket connect()
)


def ask(system_prompt: str, user_prompt: str) -> str:  # type hints: str in, str out
    """Send one system + one user message, return the reply text."""
    try:
        response = client.chat.completions.create(  # blocking HTTP call, returns the full reply
            model=MODEL,
            messages=[  # list of dicts, like std::vector<struct Message>
                {"role": "system", "content": system_prompt},  # system = sets AI behavior
                {"role": "user", "content": user_prompt},  # user = the human's input
            ],
            temperature=0.2,  # 0 = predictable, higher = more creative
            max_tokens=200,  # hard cap on reply length
        )
    except OpenAIError as e:  # base class for auth, rate-limit and network errors
        sys.exit(f"LLM call failed: {type(e).__name__}: {e}")  # f"" = inline formatting

    usage = response.usage  # token counts for this call
    print(f"prompt_tokens:     {usage.prompt_tokens}")  # tokens you sent
    print(f"completion_tokens: {usage.completion_tokens}")  # tokens the model wrote
    print(f"total_tokens:      {usage.total_tokens}")  # sum of both

    return response.choices[0].message.content  # first answer in the choices list


if __name__ == "__main__":  # runs only when executed directly, like main() in C
    answer = ask(
        system_prompt="You are a concise assistant. Answer in one sentence.",
        user_prompt="What is FastAPI?",
    )
    print("\nAnswer:", answer)