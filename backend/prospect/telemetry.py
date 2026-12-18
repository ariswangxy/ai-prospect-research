"""What each AI call and tool call of a turn cost, and how long it took.

    log = CallLog()
    client = Traced(OpenAI(), log, stage="agent")             # the agent's own calls
    client = Traced(OpenAI(), log, tool="discover_companies")  # calls a tool makes

Traced wraps an OpenAI client: every responses.create / responses.parse is recorded with
the model the response reports, its stage (what it was for, from its output format), the
tool it ran in, tokens (input, cached, output, reasoning), web searches, cost (from
prospect/pricing.py) and latency. Tool calls are recorded by the agent loop (CallLog.tool)
with their wall time, split into time spent waiting on models and everything else (fetching
websites, the database). CallLog.summary() is what a turn stores and logs.
"""

import threading
import time
from types import SimpleNamespace

from prospect.pricing import usage_of

# What a call was for, from the structured output it asks for.
STAGES = {
    "_Candidates": "discovery_search", "_Kinds": "competitor_check", "_Kind": "competitor_check",
    "CompanyResearch": "enrichment", "FollowUpResearch": "follow_up", "_AIPeople": "contact_extraction", "_WebPeople": "people_search",
    "_Judgements": "persona_ranking", "_Suggestion": "persona_suggestion", "_DraftICP": "icp",
}
TOKEN_KEYS = ("input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens", "web_searches", "cost_usd")


class CallLog:
    """Every model call and tool call of one turn. Thread-safe: tools call models in parallel."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.started = clock, clock()
        self.calls, self.tools, self.notes = [], [], {}
        self._lock = threading.Lock()

    def note(self, key, value):
        """Something else worth logging with the turn (e.g. each discovery's funnel)."""
        with self._lock:
            self.notes.setdefault(key, []).append(value)

    def model_call(self, entry):
        with self._lock:
            self.calls.append(entry)

    def tool(self, name, call_id, started, ended, ok=True):
        """A tool call's wall time, split into model time (the union of its model calls'
        intervals, so parallel calls count once) and the rest."""
        with self._lock:
            mine = sorted((c["start"], c["end"]) for c in self.calls if c.get("call_id") == call_id)
        model = 0.0
        span_start = span_end = None
        for s, e in mine:
            if span_end is None or s > span_end:
                model += (span_end - span_start) if span_end is not None else 0.0
                span_start, span_end = s, e
            else:
                span_end = max(span_end, e)
        model += (span_end - span_start) if span_end is not None else 0.0
        total = ended - started
        entry = {"tool": name, "call_id": call_id, "ms": round(total * 1000), "model_ms": round(model * 1000),
                 "other_ms": round(max(0.0, total - model) * 1000), "model_calls": len(mine), "ok": ok}
        with self._lock:
            self.tools.append(entry)
        return entry

    def summary(self):
        """Totals by stage, by model and by tool, plus every call: for the session, logs and evals."""
        with self._lock:
            calls, tools = list(self.calls), list(self.tools)

        def group(key):
            out = {}
            for c in calls:
                g = out.setdefault(c[key] or "-", {"calls": 0, "ms": 0, **{k: 0 for k in TOKEN_KEYS}})
                g["calls"] += 1
                g["ms"] += c["ms"]
                for k in TOKEN_KEYS:
                    g[k] = round(g[k] + c[k], 6)
            return out

        agent_ms = sum(c["ms"] for c in calls if c["stage"] == "agent")
        return {
            "calls": len(calls), "cost_usd": round(sum(c["cost_usd"] for c in calls), 6),
            "seconds": round(self.clock() - self.started, 1),
            "agent_model_seconds": round(agent_ms / 1000, 1),
            "tool_seconds": round(sum(t["ms"] for t in tools) / 1000, 1),
            "by_stage": group("stage"), "by_model": group("model"), "by_tool": group("tool"),
            "tools": tools, **{k: list(v) for k, v in self.notes.items()},
            "log": [{k: c[k] for k in ("stage", "tool", "model", "ms", *TOKEN_KEYS)} for c in calls],
        }


def _searches(response):
    return sum(getattr(o, "type", "") == "web_search_call" for o in getattr(response, "output", None) or [])


class Traced:
    """An OpenAI client that records each call in a CallLog. tool / call_id: the tool call it
    serves (None for the agent's own calls); stage: what it is for, when its output format
    doesn't say."""

    def __init__(self, client, log, stage=None, tool=None, call_id=None):
        self.client, self.log, self.stage, self.tool, self.call_id = client, log, stage, tool, call_id
        self.responses = SimpleNamespace(create=self._method("create"), parse=self._method("parse"))

    def _method(self, name):
        def call(**kwargs):
            start = self.log.clock()
            try:
                response = getattr(self.client.responses, name)(**kwargs)
            except Exception as exc:
                end = self.log.clock()
                self.log.model_call({"stage": self._stage(kwargs), "tool": self.tool, "call_id": self.call_id,
                                     "model": kwargs.get("model"), "start": start, "end": end,
                                     "ms": round((end - start) * 1000), "error": type(exc).__name__,
                                     **{k: 0 for k in TOKEN_KEYS}})
                raise
            end = self.log.clock()
            usage = usage_of(response, kwargs.get("model"), searches=_searches(response)) \
                if getattr(response, "usage", None) else {k: 0 for k in TOKEN_KEYS}
            answered = getattr(response, "model", None)
            self.log.model_call({
                "stage": self._stage(kwargs), "tool": self.tool, "call_id": self.call_id,
                "model": answered if isinstance(answered, str) and answered else kwargs.get("model"),
                "start": start, "end": end, "ms": round((end - start) * 1000),
                **{k: usage.get(k, 0) for k in TOKEN_KEYS}})
            return response
        return call

    def _stage(self, kwargs):
        fmt = getattr(kwargs.get("text_format"), "__name__", "")
        return self.stage or STAGES.get(fmt) or self.tool or "other"
