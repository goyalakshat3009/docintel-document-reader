from collections.abc import Iterator

from groq import Groq

from .config import settings

# max_retries: wait and try again when Groq says "too many requests"
_client = Groq(api_key=settings.groq_api_key, max_retries=5)


def chat(messages: list[dict], temperature: float = 0.1, json_mode: bool = False) -> str:
    # json_mode makes Groq reply with valid JSON (the prompt must mention JSON)
    options = {"response_format": {"type": "json_object"}} if json_mode else {}
    resp = _client.chat.completions.create(
        model=settings.groq_model,
        messages=messages,
        temperature=temperature,
        **options,
    )
    return resp.choices[0].message.content


def chat_stream(messages: list[dict], temperature: float = 0.1) -> Iterator[str]:
    """Like chat(), but hand back the answer piece by piece as Groq writes it."""
    stream = _client.chat.completions.create(
        model=settings.groq_model,
        messages=messages,
        temperature=temperature,
        stream=True,
    )
    for chunk in stream:
        # some chunks carry no text (for example the first and last one)
        if chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content
