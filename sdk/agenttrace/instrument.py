"""Anthropic SDK auto-instrumentation: wrap a client once and every
messages.create call is logged with model, tokens and cost automatically.
"""
from .pricing import cost
from .tracer import AgentTracer, current_tracer


def _prompt_preview(kwargs: dict) -> str:
    for message in reversed(kwargs.get("messages") or []):
        if isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return " ".join(
                    b.get("text", "") for b in content
                    if isinstance(b, dict) and b.get("type") == "text"
                )
    return ""


def traced_client(client, tracer: AgentTracer | None = None):
    """Wrap an anthropic.Anthropic() client so every messages.create is traced.

        client = traced_client(anthropic.Anthropic())

    Uses the most recently created AgentTracer unless one is passed explicitly.
    """
    original = client.messages.create

    def create(*args, **kwargs):
        t = tracer or current_tracer()
        if t is None:
            return original(*args, **kwargs)
        model = kwargs.get("model") or "unknown"
        with t.step("llm_call", "messages.create", model=model) as s:
            response = original(*args, **kwargs)
            try:
                tokens_in = response.usage.input_tokens
                tokens_out = response.usage.output_tokens
                text = next(
                    (b.text for b in response.content if getattr(b, "type", None) == "text"),
                    "",
                )
                s.log(input=_prompt_preview(kwargs), output=text,
                      tokens_in=tokens_in, tokens_out=tokens_out,
                      cost=cost(model, tokens_in, tokens_out))
            except Exception:
                pass  # logging must never break the user's call
            return response

    client.messages.create = create
    return client
