import asyncio
import json
from types import SimpleNamespace as NS

from src import config, run_log
from src.agent import Agent
from src.evals import eval_attribution as ev
from src.evals import eval_quality_logger as q
from src.monitor import summarise
from tests.fakes import URL, FakeClient, call, ideas, recommendation, reply, search


def test_jsonl_skips_broken_lines(tmp_path):
    p = tmp_path / "l.jsonl"
    run_log.append_jsonl(p, {"a": "é"})
    p.open("a").write('{"half')
    assert run_log.read_jsonl(p) == [{"a": "é"}]


def test_latest_rating_wins(tmp_path):
    p = tmp_path / "r.csv"
    q.log_rating("s", "i", "idea", "T", 1, p)
    q.log_rating("s", "i", "idea", "T", 3, p)
    assert q.ratings(p) == {"i": 3}


def test_monitor_handles_nothing_and_flags_low_ratings():
    assert dict(summarise([], [], []))["Eval 2 avg rating"] == "-"
    run = {"session_id": "a", "outcome": "ok", "mode": "chat", "stickies_generated": 0, "latency_ms": 2000,
           "tokens_used": {"input": 1, "output": 2, "cache_read": 3, "cache_write": 4}, "searches": 1}
    out = dict(summarise([run], [{"score": 0.85}], [1, 2]))
    assert out["Avg latency (s)"] == "2.0" and out["Avg tokens in / out"] == "8 / 2"
    assert out["Eval 1 avg score (target 80%)"] == "85%" and "LOW" in out["Eval 2 avg rating"]


def play(tmp_path, scenario, *script):
    return asyncio.run(ev.run_scenario(Agent(FakeClient(*script), tmp_path / "s"), scenario))


def test_eval_plays_both_modes(tmp_path):
    found = search(*URL.values())
    items, error = play(tmp_path, {"mode": "brainstorm", "input": "x"}, reply(found, call("share_ideas", ideas())))
    assert len(items) == 1 and error is None
    asks = [reply(call("ask_clarifying_question", {"question": "?"}, f"q{n}")) for n in range(3)]
    items, error = play(tmp_path, {"mode": "chat", "input": "x", "replies": ["a"]}, *asks,
                        reply(found, call("share_recommendation", recommendation())))
    assert items[0]["title"] == "Go first." and error is None


def test_eval_reports_failures(tmp_path):
    items, error = play(tmp_path, {"mode": "brainstorm", "input": "x"}, RuntimeError())
    assert items == [] and error


def test_failed_scenarios_lower_the_score(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS", tmp_path)

    async def verdict(client, item):
        return {**{c: True for c in ev.CRITERIA}, "passed": True}
    monkeypatch.setattr(ev, "judge", verdict)
    client = FakeClient(reply(search(*URL.values()), call("share_ideas", ideas())), RuntimeError())
    record = asyncio.run(ev.evaluate(client, [{"id": i, "mode": "brainstorm", "input": "x"} for i in "ab"]))
    assert record["score"] == 0.5 and record["failed_scenarios"] == ["b"]


def test_judge_needs_every_criterion():
    async def create(**kw):
        assert kw["output_config"]["format"]["schema"] is ev.SCHEMA and "temperature" not in kw
        return NS(stop_reason="end_turn", content=[NS(type="text", text=json.dumps(
            {"reason": "r", "both_referenced": True, "concepts_correct": True, "truly_merged": False}))])
    out = asyncio.run(ev.judge(NS(messages=NS(create=create)), {}))
    assert out["passed"] is False


def test_scenarios_file():
    data = json.loads((config.ROOT / "src/evals/scenarios.json").read_text())
    assert len(data) == 10 and len({s["id"] for s in data}) == 10
    assert {s["mode"] for s in data} == {"chat", "brainstorm"}
