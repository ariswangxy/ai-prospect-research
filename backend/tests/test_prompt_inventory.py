"""docs/PROMPT_INVENTORY.md shows exactly what the models receive: its generated blocks must match
the code. After changing a prompt, a tool description or a structured-output schema, run
    backend/.venv/bin/python scripts/prompt_inventory.py --tracker ~/buying-signal-tracker
(the tracker's blocks are refreshed only with --tracker; this test checks Prospect Research's)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import prompt_inventory  # noqa: E402


def test_the_prompt_inventory_matches_the_code():
    doc = prompt_inventory.DOC.read_text()
    assert prompt_inventory.fill(doc, prompt_inventory.prospect_blocks()) == doc, (
        "docs/PROMPT_INVENTORY.md is out of date: run backend/scripts/prompt_inventory.py")


def test_every_model_call_in_the_code_is_in_the_inventory():
    import re
    calls = 0
    for path in (Path(__file__).resolve().parents[1] / "prospect").glob("*.py"):
        calls += len(re.findall(r"client\.responses\.(?:parse|create)\(", path.read_text()))
    # 13 call sites: agent turn, legacy chat, discovery search, look-alike, people search, research,
    # follow-up, legacy ICP, two persona calls, small talk, strategist, team pages. A new one needs an entry.
    assert calls == 13, f"{calls} model call sites: add the new one to docs/PROMPT_INVENTORY.md and this test"
