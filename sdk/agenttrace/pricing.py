"""Per-token pricing for cost attribution in traces.

(input $/MTok, output $/MTok) — Anthropic first-party API rates, mid-2026.
Date-suffixed IDs (e.g. claude-haiku-4-5-20251001) match by longest prefix.
"""
MODEL_PRICES = {
    "claude-fable-5": (10.00, 50.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-opus-4-7": (5.00, 25.00),
    "claude-opus-4-6": (5.00, 25.00),
    "claude-sonnet-5": (3.00, 15.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
}


def cost(model: str | None, tokens_in: int, tokens_out: int) -> float:
    """Dollar cost of a call; 0.0 for unknown models (never guess a price)."""
    if not model:
        return 0.0
    prices = MODEL_PRICES.get(model)
    if prices is None:
        prices = next(
            (p for m, p in sorted(MODEL_PRICES.items(), key=lambda kv: -len(kv[0]))
             if model.startswith(m)),
            None,
        )
    if prices is None:
        return 0.0
    return round((tokens_in * prices[0] + tokens_out * prices[1]) / 1_000_000, 8)
