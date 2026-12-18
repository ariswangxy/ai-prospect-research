"""What an OpenAI call costs, from the usage its response reports.

Every model the app uses must have a price in config.MODEL_PRICES: the daily cap, the
per-message budget and the reserves before paid tools all add up these estimates, so a
model priced as some other, cheaper model would let real spending run past them.

- missing_prices(): the configured models (AGENT_MODEL, OPENAI_MODEL) without a price.
  While any is missing, live research is off (access.live_status).
- A response that reports a model without a price (an unexpected snapshot, say) is priced
  at the highest known rates, never lower, and logged once.
- Cached input tokens are priced at the cached rate; reasoning tokens are part of the
  output tokens and priced as output. Models with long-context pricing cost more for the
  whole request past their threshold (config.LONG_CONTEXT).
- Each web search call adds config.WEB_SEARCH_PRICE_PER_CALL; its search-content tokens
  are already in the response's input tokens.
"""

import logging
import re

from prospect import config

_DATED = re.compile(r"-\d{4}-\d{2}-\d{2}$")  # gpt-4.1-2025-04-14 is priced as gpt-4.1
_warned = set()


def model_key(model):
    """The MODEL_PRICES entry for a model name (or its dated snapshot), or None."""
    if not isinstance(model, str) or not model:
        return None
    for name in (model, _DATED.sub("", model)):
        if name in config.MODEL_PRICES:
            return name
    return None


def price_of(model):
    """(input, cached input, output) USD per 1M tokens, or None when the model has no price."""
    key = model_key(model)
    return tuple(config.MODEL_PRICES[key]) if key else None


def missing_prices():
    """The models the app is configured to use that have no price."""
    return sorted({m for m in (config.AGENT_MODEL, config.OPENAI_MODEL) if price_of(m) is None})


def _highest():
    return tuple(max(p[i] for p in config.MODEL_PRICES.values()) for i in range(3))


def estimate_cost(input_tokens, output_tokens, model, cached_tokens=0):
    """USD for one call of `model`. cached_tokens: the part of input_tokens served from the cache."""
    prices = price_of(model)
    if prices is None:
        if model not in _warned:
            _warned.add(model)
            logging.warning("No price for model %r: priced at the highest known rates", model)
        prices = _highest()
    rate_in, rate_cached, rate_out = prices
    long = config.LONG_CONTEXT.get(model_key(model))
    if long and input_tokens > long[0]:  # the whole request at long-context rates
        rate_in, rate_cached, rate_out = rate_in * long[1], rate_cached * long[1], rate_out * long[2]
    cached = min(max(cached_tokens or 0, 0), input_tokens)
    return ((input_tokens - cached) * rate_in + cached * rate_cached + output_tokens * rate_out) / 1_000_000


def _detail(usage, group, field):
    details = getattr(usage, group, None)
    value = details.get(field) if isinstance(details, dict) else getattr(details, field, None)
    return value if isinstance(value, int) else 0


def usage_of(response, model=None, searches=0):
    """Tokens and USD for one response. model: the model requested, used when the response
    doesn't say which model answered."""
    u = response.usage
    answered = getattr(response, "model", None)
    model = answered if isinstance(answered, str) and answered else model or config.OPENAI_MODEL
    cached = _detail(u, "input_tokens_details", "cached_tokens")
    reasoning = _detail(u, "output_tokens_details", "reasoning_tokens")
    cost = estimate_cost(u.input_tokens, u.output_tokens, model, cached) + searches * config.WEB_SEARCH_PRICE_PER_CALL
    return {"calls": 1, "web_searches": searches, "input_tokens": u.input_tokens, "cached_tokens": cached,
            "output_tokens": u.output_tokens, "reasoning_tokens": reasoning, "cost_usd": round(cost, 6)}


def response_cost(response, model=None):
    """USD for one response (see usage_of)."""
    return usage_of(response, model)["cost_usd"]
