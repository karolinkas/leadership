import asyncio
import json
import tempfile
from pathlib import Path

from src import config
from src.agent import Agent
from src.evals import annotations, eval_feedback
from src.monitor import low_rated_notes, summarise
from src.session import Session
from tests.fakes import URL, FakeClient, call, ideas, recommendation, reply, search
from tests.test_agent_loop import ask


def chat_to_recommendation():
    """A real loop through the fake client: two questions, then a recommendation."""
    client = FakeClient(ask(1), ask(2), ask(3), reply(search(*URL.values()), call("share_recommendation", recommendation(), "rec")))
    agent, session = Agent(client, Path(tempfile.mkdtemp()) / "s.jsonl"), Session()

    async def go():
        for message, mode in [("Team avoids conflict", "chat"), ("They fear blame", "chat"),
                              ("Mostly in retros", "chat"), ("Since the reorg", "chat")]:
            [e async for e in agent.run(session, message, mode)]
    asyncio.run(go())
    return session


def test_scenario_holds_what_the_manager_said(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS", tmp_path)
    session = chat_to_recommendation()
    item, position = annotations.find_item(session, "rec", 0)
    assert item["headline"] == "Go first." and "user_asked_to_skip" not in item
    assert annotations.scenario(session, position) == {
        "mode": "chat", "input": "Team avoids conflict",
        "replies": ["They fear blame", "Mostly in retros", "Since the reorg"]}


def test_latest_note_per_answer_wins(tmp_path):
    p = tmp_path / "n.jsonl"
    session = chat_to_recommendation()
    assert annotations.save(session, "rec", 0, "recommendation", 1, "first", p)
    assert annotations.save(session, "rec", 0, "recommendation", 3, "changed my mind", p)
    assert [n["comment"] for n in annotations.latest(p)] == ["changed my mind"]
    assert not annotations.save(session, "missing", 0, "recommendation", 1, "x", p)


def test_prompt_version_follows_the_prompt(monkeypatch):
    before = annotations.prompt_version()
    monkeypatch.setattr(config, "system_prompt", lambda: "a different prompt")
    assert annotations.prompt_version() != before


NOTE = {"item_key": "s:t:0", "kind": "recommendation", "comment": "Too generic", "prompt_version": "abc",
        "item": {"headline": "Old"}, "scenario": {"mode": "chat", "input": "x", "replies": []}}


def fake_judge(passes: bool, addressed: bool = True):
    async def judge(client, item, feedback=None):
        v = {"reason": "r", "both_referenced": passes, "concepts_correct": passes, "truly_merged": passes,
             "passed": passes}
        return {**v, "addresses_feedback": addressed} if feedback else v
    return judge


def test_agreement_counts_both_kinds_of_disagreement(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS", tmp_path)
    monkeypatch.setattr(eval_feedback, "judge", fake_judge(True))
    notes = [{**NOTE, "rating": 1}, {**NOTE, "rating": 3}, {**NOTE, "rating": None}]
    out = asyncio.run(eval_feedback.agreement(None, notes))
    assert out == {"rated": 2, "agreement": 0.5, "both_good": 1, "both_bad": 0, "judge_too_kind": 1, "judge_too_strict": 0}


def test_replay_grades_the_new_answer_against_the_note(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS", tmp_path)
    seen = []

    async def judge(client, item, feedback=None):
        seen.append(feedback)
        return {"passed": True, "addresses_feedback": False}
    monkeypatch.setattr(eval_feedback, "judge", judge)
    client = FakeClient(reply(search(*URL.values()), call("share_recommendation", recommendation(skip=True))), RuntimeError())
    out = asyncio.run(eval_feedback.replay(client, [{**NOTE, "rating": 1}, {**NOTE, "rating": 1}, {**NOTE, "scenario": None}]))
    assert out == {"replayed": 2, "failed": 1, "addresses_feedback": 0.0, "score": 0.5}
    assert seen == [{"item": {"headline": "Old"}, "comment": "Too generic"}]
    assert json.loads((tmp_path / "feedback_verdicts.jsonl").read_text())["new_item"]["title"] == "Go first."


def test_judge_prompt_includes_the_note():
    from src.evals.eval_attribution import as_text, schema
    text = as_text({"title": "New", "id": "x"}, {"item": {"title": "Old"}, "comment": "Too vague"})
    assert "Too vague" in text and '"Old"' in text and '"x"' not in text
    assert "addresses_feedback" in schema(True)["required"] and "addresses_feedback" not in schema(False)["required"]


def test_monitor_shows_notes():
    notes = [{**NOTE, "rating": 1}, {**NOTE, "rating": 3, "scenario": None}]
    rows = dict(summarise([], [], [], notes, [{"agreement": 0.75, "addresses_feedback": 0.5}]))
    assert rows["Notes (with conversation to replay)"] == "2 (1)"
    assert rows["Judge agrees with your ratings"] == "75%" and rows["Replays that deal with your note"] == "50%"
    assert low_rated_notes(notes) == ["- Old: Too generic"]


def test_scenario_remembers_brainstorm_mode():
    client = FakeClient(reply(search(*URL.values()), call("share_ideas", ideas(), "i1")))
    agent, session = Agent(client, Path(tempfile.mkdtemp()) / "s.jsonl"), Session()

    async def go():
        [e async for e in agent.run(session, "Prepare a kickoff", "brainstorm")]
    asyncio.run(go())
    item, position = annotations.find_item(session, "i1", 0)
    assert annotations.scenario(session, position)["mode"] == "brainstorm"
