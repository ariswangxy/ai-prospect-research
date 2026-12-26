"""Fill the generated blocks of docs/PROMPT_INVENTORY.md from the code, so the prompt text, schemas
and tool descriptions there are exactly what the models receive.

Each prompt in the inventory has hand-written notes (purpose, validation, failure modes) and one
block between `<!-- BEGIN GENERATED: id -->` and `<!-- END GENERATED: id -->` that this script
rewrites. Run it after changing a prompt, a tool description or a structured-output schema;
tests/test_prompt_inventory.py fails while the Prospect Research blocks are out of date.

    backend/.venv/bin/python scripts/prompt_inventory.py                       # Prospect Research only
    backend/.venv/bin/python scripts/prompt_inventory.py --tracker ~/buying-signal-tracker   # and the tracker
    backend/.venv/bin/python scripts/prompt_inventory.py --check               # exit 1 if out of date
"""

import argparse
import inspect
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT.parent / "docs" / "PROMPT_INVENTORY.md"
sys.path.insert(0, str(ROOT))

FENCE = "````"


def text(title, body, lang="text"):
    return f"**{title}**\n\n{FENCE}{lang}\n{body.rstrip()}\n{FENCE}\n"


def schema(title, model):
    """A Pydantic model's JSON schema, as the structured-output request sends it (field descriptions
    included: they are instructions too)."""
    return text(title, json.dumps(model.model_json_schema(), indent=1, ensure_ascii=False), "json")


def source(title, *objects):
    return text(title, "\n\n".join(inspect.getsource(o) for o in objects), "python")


def prospect_blocks():
    from prospect import (agent, claims, discovery, enrichment, icp, personas, policy, research_agent, smalltalk,
                          strategist, team, toolkit)

    tools = json.dumps(toolkit.specs() + [research_agent.WEB_SEARCH], indent=1, ensure_ascii=False)
    notes = "\n\n".join(f"# {name}\n{getattr(research_agent, name)}" for name in ("ACCEPTED", "INTERRUPTED",
                                                                                   "NO_SEARCH_LEFT"))
    return {
        "agent_turn": "\n".join([
            text("Instructions (research_agent.INSTRUCTIONS; the briefing is appended per turn)",
                 research_agent.INSTRUCTIONS),
            text("Developer notes added to the input when they apply", notes
                 + "\n\n# On the last step\nNo more tools: reply now with what you have."),
            source("How the briefing and the seller-only note are built", research_agent.briefing,
                   research_agent.customer_brief, research_agent.segment_brief, research_agent.seller_only_note),
            text("Function tools (toolkit.specs(), strict) and web_search", tools, "json"),
            source("Reply review: reasons sent back to the agent", policy.Policy._shape, claims.reply_problems),
        ]),
        "discovery_search": "\n".join([
            text("Instructions (discovery.SEARCH_INSTRUCTIONS)", discovery.SEARCH_INSTRUCTIONS),
            source("Input: the request, built per search", discovery._search_once),
            schema("Output schema (_Candidates)", discovery._Candidates),
        ]),
        "lookalike_check": "\n".join([
            text("Instructions (discovery.KIND_INSTRUCTIONS + the batch suffix)",
                 discovery.KIND_INSTRUCTIONS + " Answer for every organisation, by its [number]."),
            source("Input", discovery.lookalike_batch),
            schema("Output schema (_Kinds)", discovery._Kinds),
        ]),
        "company_research": "\n".join([
            text("Instructions (enrichment.INSTRUCTIONS)", enrichment.INSTRUCTIONS),
            source("Input", enrichment.build_prompt),
            schema("Output schema (CompanyResearch)", enrichment.CompanyResearch),
        ]),
        "follow_up_research": "\n".join([
            text("Instructions", "Same as Company research (enrichment.INSTRUCTIONS)."),
            source("Call", enrichment.follow_up),
            schema("Output schema (FollowUpResearch)", enrichment.FollowUpResearch),
        ]),
        "people_web_search": "\n".join([
            text("Instructions (discovery.PEOPLE_INSTRUCTIONS)", discovery.PEOPLE_INSTRUCTIONS),
            schema("Output schema (_WebPeople)", discovery._WebPeople),
            source("Call and checks", discovery.find_people_on_web),
        ]),
        "team_page_people": "\n".join([
            text("Instructions (team.AI_INSTRUCTIONS)", team.AI_INSTRUCTIONS),
            schema("Output schema (_AIPeople)", team._AIPeople),
            source("Call and checks", team.ai_extract_people),
        ]),
        "persona_ranking": "\n".join([
            text("Instructions (personas.AI_INSTRUCTIONS)", personas.AI_INSTRUCTIONS),
            schema("Output schema (_Judgements)", personas._Judgements),
            source("Call", personas.classify_ai),
        ]),
        "small_talk": "\n".join([
            text("Instructions template (smalltalk.INSTRUCTIONS)", smalltalk.INSTRUCTIONS),
            text("Filled with", json.dumps({"KIND": smalltalk.KIND, "NEXT": smalltalk.NEXT}, indent=1), "json"),
        ]),
        "legacy_icp": "\n".join([
            text("Instructions (icp.ICP_INSTRUCTIONS)", icp.ICP_INSTRUCTIONS),
            schema("Output schema (_DraftICP)", icp._DraftICP),
        ]),
        "legacy_strategist": "\n".join([
            text("Instructions (strategist.INSTRUCTIONS, before formatting)", strategist.INSTRUCTIONS),
            text("Tool", json.dumps(strategist.READ_TOOL, indent=1, ensure_ascii=False), "json"),
            schema("Output schema (Turn)", strategist.Turn),
        ]),
        "legacy_results_chat": "\n".join([
            text("Instructions (agent.INSTRUCTIONS; the results and contacts tables are appended)",
                 agent.INSTRUCTIONS),
            text("Tools (agent.TOOL_SPECS)", json.dumps(agent.TOOL_SPECS, indent=1, ensure_ascii=False), "json"),
        ]),
        "legacy_persona": source("Call, with its inline instructions", personas.suggest_persona)
                          + "\n" + schema("Output schema (_Suggestion)", personas._Suggestion),
    }


def tracker_blocks(path):
    sys.path.insert(0, str(Path(path).expanduser() / "backend"))
    from tracker import seller_research as sr

    return {
        "tracker_seller_research": "\n".join([
            text(f"Instructions (seller_research.instructions(), prompt version {sr.PROMPT_VERSION})",
                 sr.instructions()),
            source("Input", sr.model_input),
            text("Output schema (research_schema(), strict JSON schema)",
                 json.dumps(sr.research_schema(), indent=1, ensure_ascii=False), "json"),
        ]),
        "tracker_seller_refine": "\n".join([
            text("Instructions (seller_research.REFINE_INSTRUCTIONS)", sr.REFINE_INSTRUCTIONS),
            source("Input", sr.refine),
            text("Output schema (refine_schema())", json.dumps(sr.refine_schema(), indent=1, ensure_ascii=False),
                 "json"),
        ]),
    }


def fill(doc, blocks):
    for key, body in blocks.items():
        pattern = re.compile(rf"(<!-- BEGIN GENERATED: {key} -->\n).*?(<!-- END GENERATED: {key} -->)", re.S)
        if not pattern.search(doc):
            raise SystemExit(f"No generated block for {key} in {DOC.name}")
        doc = pattern.sub(lambda m: m.group(1) + body + m.group(2), doc)
    return doc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tracker", help="the buying-signal-tracker checkout, to fill its blocks too")
    parser.add_argument("--check", action="store_true", help="exit 1 if the Prospect Research blocks are stale")
    args = parser.parse_args()
    doc = DOC.read_text()
    blocks = prospect_blocks()
    if args.check:
        stale = fill(doc, blocks) != doc
        print("out of date: run scripts/prompt_inventory.py" if stale else "up to date")
        sys.exit(1 if stale else 0)
    if args.tracker:
        blocks.update(tracker_blocks(args.tracker))
    DOC.write_text(fill(doc, blocks))
    print(f"wrote {DOC}")


if __name__ == "__main__":
    main()
