"""Learning from your notes. Run with: ./run eval-feedback [--limit N] [--agreement-only]

Two questions, both answered from logs/annotations.jsonl:
1. Does the automatic judge agree with you? It grades the answers you rated; if it
   passes answers you found not useful, its scores are worth less.
2. Has the agent improved? Each annotated conversation (saved locally) is replayed,
   and the new answer is graded on whether it deals with what your note said.

Spends real money: about one judge call per note, plus one replayed conversation per note.
"""

import argparse
import asyncio
import sys

import anthropic

from src import config, run_log
from src.agent import Agent
from src.evals import annotations
from src.evals.eval_attribution import CRITERIA, judge, run_scenario


async def agreement(client, notes: list[dict]) -> dict:
    """Judge verdict on the original answer next to your rating (2 or 3 counts as good)."""
    rated = [n for n in notes if n["rating"]]
    table = {"both_good": 0, "both_bad": 0, "judge_too_kind": 0, "judge_too_strict": 0}
    for note in rated:
        verdict = await judge(client, note["item"])
        human = note["rating"] >= 2
        key = ("both_good" if human else "judge_too_kind") if verdict["passed"] else \
              ("judge_too_strict" if human else "both_bad")
        table[key] += 1
        log(note, "agreement", verdict)
    agreed = table["both_good"] + table["both_bad"]
    return {"rated": len(rated), "agreement": agreed / len(rated) if rated else None, **table}


async def replay(client, notes: list[dict]) -> dict:
    """Run each annotated conversation again and grade the new answer against the note."""
    agent = Agent(client, log_path=config.LOGS / "eval_sessions.jsonl")
    usable = [n for n in notes if n["scenario"]]
    results, failed = [], 0
    for note in usable:
        items, error = await run_scenario(agent, {"id": note["item_key"], **note["scenario"]})
        if error:
            failed += 1
            print(f"  replay failed: {error}")
            continue
        for item in items:
            verdict = await judge(client, item, {"item": note["item"], "comment": note["comment"]})
            results.append(verdict)
            log(note, "replay", verdict, item)
    total = len(results) + failed
    return {
        "replayed": len(usable), "failed": failed,
        "addresses_feedback": sum(r["addresses_feedback"] for r in results) / total if total else None,
        "score": sum(r["passed"] for r in results) / total if total else None,
    }


def log(note: dict, step: str, verdict: dict, new_item: dict | None = None) -> None:
    run_log.append_jsonl(config.LOGS / "feedback_verdicts.jsonl", {
        "timestamp": run_log.now(), "step": step, "item_key": note["item_key"], "comment": note["comment"],
        "rating": note["rating"], "new_item": new_item, "verdict": verdict})


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, help="only the N most recent notes")
    parser.add_argument("--agreement-only", action="store_true", help="skip replaying conversations")
    args = parser.parse_args()
    notes = annotations.latest()
    notes = notes[-args.limit:] if args.limit else notes
    if not notes:
        print("No notes yet. Write some under answers in the app first.")
        return 0
    client = anthropic.AsyncAnthropic()
    print(f"{len(notes)} note(s), from prompt version(s) {sorted({n['prompt_version'] for n in notes})}; "
          f"current version {annotations.prompt_version()}\n")

    agree = await agreement(client, notes)
    record = {"timestamp": run_log.now(), "model": config.MODEL, "prompt_version": annotations.prompt_version(),
              "notes": len(notes), **agree}
    if agree["rated"]:
        print(f"Judge agrees with your ratings on {agree['agreement']:.0%} of {agree['rated']} rated answers")
        print(f"  passed what you found not useful: {agree['judge_too_kind']}"
              f"   failed what you found useful: {agree['judge_too_strict']}")

    if not args.agreement_only:
        result = await replay(client, notes)
        record.update(result)
        if result["addresses_feedback"] is not None:
            print(f"\nReplayed {result['replayed']} conversation(s): new answers deal with your note "
                  f"{result['addresses_feedback']:.0%} of the time; pass the usual criteria "
                  f"({', '.join(CRITERIA)}) {result['score']:.0%}")
        elif not result["replayed"]:
            print("\nNo notes with a saved conversation to replay (notes from the hosted beta have none).")
    run_log.append_jsonl(config.LOGS / "feedback_evals.jsonl", record)
    print("\nReasons for every verdict: logs/feedback_verdicts.jsonl")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
