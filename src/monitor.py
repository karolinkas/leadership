"""Summary of logged runs. Run with: ./run monitor"""

from statistics import mean

from src import config, run_log
from src.evals import annotations, eval_quality_logger


def avg(values):
    values = [v for v in values if v is not None]
    return mean(values) if values else None


def summarise(runs: list[dict], evals: list[dict], ratings: list[int],
              notes: list[dict] = (), feedback: list[dict] = ()) -> list[tuple[str, str]]:
    def show(value, fmt):
        return "-" if value is None else format(value, fmt)

    miro = [r for r in runs if r.get("kind") == "miro"]
    runs = [r for r in runs if "kind" not in r]   # Miro posts and edits are not agent runs
    ok = [r for r in runs if r.get("outcome") == "ok"]
    with_ideas = [r["stickies_generated"] for r in ok if r.get("stickies_generated")]
    score, rating = avg(e.get("score") for e in evals), avg(ratings)
    rows = [
        ("Sessions", str(len({r["session_id"] for r in runs + miro}))),
        ("Runs (ok / failed / cancelled)", " / ".join(
            str(sum(r.get("outcome") == o for r in runs)) for o in ("ok", "error", "cancelled"))),
        ("  in chat / brainstorm", f"{sum(r.get('mode') == 'chat' for r in runs)} / "
                                   f"{sum(r.get('mode') == 'brainstorm' for r in runs)}"),
        ("Avg ideas per brainstorm", show(avg(with_ideas), ".1f")),
        ("Stickies posted to Miro (failed posts)", f"{sum(r.get('stickies_posted') or 0 for r in miro)}"
                                                   f" ({sum(bool(r.get('error')) for r in miro)})"),
        ("Avg latency (s)", show(avg(r["latency_ms"] / 1000 for r in ok), ".1f")),
        ("Avg tokens in / out", f"{show(avg(sum(r['tokens_used'][k] for k in ('input', 'cache_read', 'cache_write')) for r in ok), ',.0f')}"
                                f" / {show(avg(r['tokens_used']['output'] for r in ok), ',.0f')}"),
        ("Searches", str(sum(r.get("searches", 0) for r in runs))),
        ("Links rejected / removed / missing", f"{sum(r.get('link_failures', 0) for r in runs)} / "
         f"{sum(r.get('links_removed', 0) for r in runs)} / {sum(r.get('links_missing', 0) for r in runs)}"),
        ("Eval 1 avg score (target 80%)", show(score, ".0%")),
        ("Eval 2 avg rating", show(rating, ".2f") + (
            "  LOW: below 2.0" if rating is not None and rating < eval_quality_logger.FLAG_BELOW else "")),
        ("Notes (with conversation to replay)", f"{len(notes)} ({sum(1 for n in notes if n.get('scenario'))})"),
    ]
    if feedback:
        last = feedback[-1]
        rows.append(("Judge agrees with your ratings", show(last.get("agreement"), ".0%")))
        rows.append(("Replays that deal with your note", show(last.get("addresses_feedback"), ".0%")))
    return rows


def low_rated_notes(notes: list[dict], n: int = 3) -> list[str]:
    """The most recent notes on answers rated not useful: where to look first."""
    low = [x for x in notes if x.get("rating") == 1][-n:]
    return [f"- {x['item'].get('headline') or x['item'].get('title', '?')}: {x['comment']}" for x in low]


def main() -> None:
    rows = summarise(run_log.read_jsonl(config.LOGS / "sessions.jsonl"),
                     run_log.read_jsonl(config.LOGS / "evals.jsonl"),
                     list(eval_quality_logger.ratings().values()),
                     notes := annotations.latest(), run_log.read_jsonl(config.LOGS / "feedback_evals.jsonl"))
    width = max(len(name) for name, _ in rows)
    for name, value in rows:
        print(f"{name:<{width}}  {value}")
    if low := low_rated_notes(notes):
        print("\nRecent notes on answers rated not useful:", *low, sep="\n")


if __name__ == "__main__":
    main()
