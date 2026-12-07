import json


def estimate_input_tokens(messages: list, model: str | None) -> int:
    payload = json.dumps(messages, ensure_ascii=False, separators=(",", ":"))
    try:
        import tiktoken

        encoding = tiktoken.encoding_for_model((model or "").split("/", 1)[-1])
    except (ImportError, KeyError):
        return (len(payload.encode("utf-8")) + 3) // 4
    return len(encoding.encode_ordinary(payload))
