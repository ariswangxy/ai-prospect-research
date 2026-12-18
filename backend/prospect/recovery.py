"""When a turn's research succeeds but its written reply doesn't.

    results_reply(session, store, problem) -> reply text

The agent's last model call writes the reply. If that call fails (an API error, the time
limit, the step limit), the research it reported on is already saved: the table is complete.
Instead of an error that sends the user to repeat the whole turn (and pay for it again), the
reply is written here from what is stored: the seller, the segment searched, each company's
fit and score as scored, and what wasn't researched. No model call, nothing inferred, nothing
new: only names, domains and numbers the tools stored.

    interrupted(session)         the last turn ended without a reply (an error or a cut-off)
    is_continuation(text)        "continue", "go on", "resume"... and nothing else
    research_settled(session, store)  the table has researched companies and none still running
"""

import re

from prospect.research import FINISHED, run_view

CONTINUE = re.compile(
    r"^\s*(please\s+)?(continue|go on|go ahead|keep going|carry on|resume|proceed|finish( it| up)?|"
    r"what happened\??)"
    r"(\s+(please|then|now|with (it|that|the results)))?\s*[.!?]*\s*$", re.I)

FIT_ORDER = ("High", "Medium", "Needs review", "Low")
LISTED = 10


def is_continuation(text):
    return bool(CONTINUE.match(text or ""))


def interrupted(session):
    """The conversation's last message is the user's: the turn that answered it never replied."""
    messages = [m for m in session.get("messages") or [] if m["role"] in ("user", "assistant")]
    return bool(messages) and messages[-1]["role"] == "user"


def _view(session, store):
    run = store.get_run(session["run_id"]) if session.get("run_id") else None
    return run_view(run, store) if run else None


def research_settled(session, store):
    """Researched companies in the table, and none queued or under way."""
    view = _view(session, store)
    if not view or not view["companies"]:
        return False
    return (all(c["status"] in FINISHED and not c.get("refining") for c in view["companies"])
            and any(c["status"] == "done" for c in view["companies"]))


def _plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def results_reply(session, store, problem=None):
    """The turn's reply, from stored results only. problem: why the written reply is missing
    (said in one line, so a summary failure is never mistaken for a research failure)."""
    lines = []
    if problem:
        lines.append(problem)
    seller = session.get("seller") or {}
    if seller.get("company"):
        site = seller.get("website")
        lines.append(f"Seller: {seller['company']}" + (f" ({site})." if site else "."))
    target = session.get("target") or {}
    view = _view(session, store)
    others = [g["target"]["segment"] for i, g in enumerate(session.get("segments") or [])
              if i != (session.get("segment") or 0) and g.get("target")]
    if target.get("segment"):
        lines.append(f"Searched for **{target['segment']}**." if view and view["companies"]
                     else f"Target: **{target['segment']}** (not searched yet).")
    if not view or not view["companies"]:
        lines.append("No companies were researched yet. Send your message again to search.")
        return "\n".join(lines)

    done = [c for c in view["companies"] if c["status"] == "done"]
    failed = [c for c in view["companies"] if c["status"] == "failed"]
    waiting = [c for c in view["companies"] if c["status"] not in FINISHED]
    counts = {f: sum(c.get("fit") == f for c in done) for f in FIT_ORDER}
    tally = ", ".join(f"{n} {f}" for f, n in counts.items() if n)
    lines.append(f"{_plural(len(done), 'company was', 'companies were')} researched and scored"
                 + (f": {tally}." if tally else "."))
    ranked = sorted(done, key=lambda c: (FIT_ORDER.index(c["fit"]) if c.get("fit") in FIT_ORDER else 9,
                                         -(c.get("score") or 0)))
    for c in ranked[:LISTED]:
        name = c.get("name") or c["domain"]
        coverage = f", evidence on {c['coverage']}% of the criteria" if c.get("coverage") is not None else ""
        lines.append(f"- [{name}](https://{c['domain']}): {c.get('fit')}, score {c.get('score')}{coverage}")
    if len(ranked) > LISTED:
        lines.append(f"- and {len(ranked) - LISTED} more in the table")
    funnel = (store.get_meta(f"run:{view['id']}") or {}).get("funnel") or []
    if funnel and funnel[-1].get("short_reason"):
        lines.append(f"Fewer companies than asked for: {funnel[-1]['short_reason']}.")
    if failed:
        lines.append(f"{_plural(len(failed), 'website', 'websites')} couldn't be read.")
    if waiting:
        lines.append(f"{_plural(len(waiting), 'company wasn’t', 'companies weren’t')} researched yet: "
                     "send “continue” to research them.")
    contacts = view.get("contacts") or []
    if contacts:
        lines.append(f"{_plural(len(contacts), 'contact', 'contacts')} found: see the People tab.")
    if others:
        lines.append("Other segments ready to search: " + "; ".join(others) + ".")
    lines.append("Open a company for its evidence, ask about the results, or refine the criteria.")
    return "\n".join(lines)
