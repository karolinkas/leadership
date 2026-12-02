import asyncio
import json

import pytest

from src import config
from src.agent import Agent
from src.session import Session, load, read_rating_id, save
from tests.fakes import NS, URL, FakeClient, call, idea, ideas, recommendation, reply, search, text

FOUND = search(*URL.values())


class Harness:
    def __init__(self, tmp_path, *script):
        self.client = FakeClient(*script)
        self.path = tmp_path / "s.jsonl"
        self.agent = Agent(self.client, self.path)
        self.session = Session()

    def say(self, message, mode="chat"):
        async def go():
            return [e async for e in self.agent.run(self.session, message, mode)]
        return asyncio.run(go())

    def last(self):
        return self.client.requests[-1]["messages"]

    def logged(self):
        return [json.loads(x) for x in self.path.read_text().splitlines()]


@pytest.fixture
def make(tmp_path):
    return lambda *script: Harness(tmp_path, *script)


def ask(n=1):
    return reply(call("ask_clarifying_question", {"question": f"Q{n}?"}, f"q{n}"))


def kinds(events):
    return [e["type"] for e in events if e["type"] not in ("status", "text_delta")]


def only(events, kind):
    return next(e for e in events if e["type"] == kind)


def test_brainstorm_searches_then_shares(make):
    h = make(reply(FOUND, call("share_ideas", ideas())))
    events = h.say("retro help", "brainstorm")
    assert kinds(events) == ["ideas", "done"]
    assert {"type": "status", "status": "searching"} in events
    assert read_rating_id(only(events, "ideas")["ideas"][0]["id"])[1:] == (0, "idea")


def test_request_shape(make):
    h = make(reply(text("hi")))
    h.say("hello")
    r = h.client.requests[0]
    assert r["thinking"] == {"type": "adaptive"} and r["output_config"] == {"effort": config.EFFORT}
    assert "temperature" not in r and "tool_choice" not in r
    assert [m["role"] for m in r["messages"]] == ["user", "system"]


def test_chat_asks_one_at_a_time_then_recommends(make):
    h = make(ask(1), ask(2), ask(3), reply(FOUND, call("share_recommendation", recommendation())))
    assert only(h.say("help"), "question")["number"] == 1
    assert h.session.state.pending_question == "q1"
    h.say("a1")
    assert h.last()[-1]["content"] == [{"type": "tool_result", "tool_use_id": "q1", "content": "a1"}]
    h.say("a2")
    assert kinds(h.say("a3")) == ["recommendation", "done"]


def test_recommending_too_early_is_refused(make):
    h = make(reply(FOUND, call("share_recommendation", recommendation())), ask(1))
    assert kinds(h.say("help")) == ["question", "done"]
    assert h.last()[-1]["content"][0]["is_error"] is True


def test_just_answer_skips_the_questions(make):
    h = make(reply(FOUND, call("share_recommendation", recommendation(skip=True))))
    assert kinds(h.say("just answer")) == ["recommendation", "done"]


def test_sixth_question_is_refused(make):
    h = make(*[ask(n) for n in range(1, 7)], reply(FOUND, call("share_recommendation", recommendation())))
    for n in range(5):
        assert "question" in kinds(h.say(f"m{n}"))
    assert kinds(h.say("m5")) == ["recommendation", "done"]


def test_two_questions_at_once_shows_one(make):
    h = make(reply(call("ask_clarifying_question", {"question": "A?"}, "a"),
                   call("ask_clarifying_question", {"question": "B?"}, "b")), reply(text("ok")))
    assert kinds(h.say("help")).count("question") == 1
    h.say("answer")
    sent = next(m for m in h.last() if m["role"] == "user" and m["content"][0].get("tool_use_id"))["content"]
    assert {c["tool_use_id"] for c in sent} == {"a", "b"}


def test_tools_from_the_other_mode_are_refused(make):
    h = make(reply(FOUND, call("share_ideas", ideas())), reply(text("Understood.")))
    assert kinds(h.say("x", "chat")) == ["text_done", "done"]


def test_switching_mode_mid_question_keeps_context(make):
    h = make(ask(1), reply(FOUND, call("share_ideas", ideas())))
    h.say("help", "chat")
    before = h.last()
    h.say("brainstorm instead", "brainstorm")
    after = h.last()
    assert after[: len(before)] == before           # nothing earlier was edited
    assert [m["role"] for m in after[-2:]] == ["user", "system"]
    assert "Brainstorm" in after[-1]["content"]


def test_history_only_grows(make):
    h = make(ask(1), ask(2), reply(text("hi")), reply(FOUND, call("share_ideas", ideas())), reply(text("more")))
    for message, mode in [("a", "chat"), ("b", "chat"), ("c", "chat"), ("d", "brainstorm"), ("e", "brainstorm")]:
        h.say(message, mode)
    sent = [r["messages"] for r in h.client.requests]
    for a, b in zip(sent, sent[1:]):
        assert b[: len(a)] == a


def test_shared_result_is_returned_with_next_message(make):
    h = make(reply(FOUND, call("share_ideas", ideas(), "s1")), reply(text("Sure.")))
    h.say("x", "brainstorm")
    h.say("go deeper", "brainstorm")
    assert [c["type"] for c in h.last()[-1]["content"]] == ["tool_result", "text"]


def test_invented_link_is_retried(make):
    h = make(reply(FOUND, call("share_ideas", ideas(idea(brown="https://made.up")))),
             reply(call("share_ideas", ideas())))
    assert only(h.say("x", "brainstorm"), "ideas")["ideas"][0]["brown"]["url"] == URL["vuln"]
    assert h.logged()[0]["link_failures"] == 1


def test_invented_link_is_never_shown(make):
    bad = reply(call("share_ideas", ideas(idea(brown="https://made.up"))))
    h = make(reply(FOUND, stop="pause_turn"), bad, bad, bad)
    events = h.say("x", "brainstorm")
    assert "made.up" not in json.dumps(events)
    assert only(events, "ideas")["ideas"][0]["brown"]["url"] is None
    assert h.logged()[0]["links_removed"] == 1


def test_missing_links_get_one_more_search(make):
    bare = reply(call("share_ideas", ideas(idea(sinek=None))))
    h = make(reply(FOUND, stop="pause_turn"), bare, bare)
    events = h.say("x", "brainstorm")
    assert only(events, "ideas")["ideas"][0]["sinek"]["url"] is None
    assert h.logged()[0]["links_missing"] == 1


def test_text_links_are_checked(make):
    h = make(reply(text("Read [this](https://made.up/x).")))
    assert only(h.say("x"), "text_done")["text"] == "Read this."


def test_citations_become_sources(make):
    cited = NS(type="text", text="Trust.", citations=[NS(url=URL["vuln"], title="V"), NS(url="https://made.up", title="M")])
    h = make(reply(FOUND, cited))
    assert only(h.say("x"), "text_done")["sources"] == [{"title": "V", "url": URL["vuln"]}]


def test_invalid_input_goes_back_to_the_agent(make):
    h = make(reply(FOUND, call("share_ideas", {"ideas": "no"})), reply(call("share_ideas", ideas())))
    assert kinds(h.say("x", "brainstorm")) == ["ideas", "done"]


def test_empty_idea_list_is_refused(make):
    empty = {**ideas(), "ideas": []}
    h = make(reply(FOUND, call("share_ideas", empty)), reply(call("share_ideas", ideas())))
    assert kinds(h.say("x", "brainstorm")) == ["ideas", "done"]


def test_search_error_object_does_not_crash(make):
    err = [NS(type="web_search_tool_result", tool_use_id="s", content=NS(error_code="unavailable"))]
    assert kinds(make(reply(err, text("No search today."))).say("x")) == ["text_done", "done"]


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_bad_stops_run_no_tools_and_roll_back(make, stop):
    h = make(reply(call("share_ideas", ideas()), stop=stop), reply(text("ok")))
    assert kinds(h.say("x", "brainstorm")) == ["error", "done"]
    assert h.session.state.messages == []
    h.say("again", "brainstorm")
    assert [m["role"] for m in h.last()] == ["user", "system"]


def test_failure_mid_question_keeps_the_question_open(make):
    h = make(ask(1), RuntimeError("secret detail"), reply(text("ok")))
    h.say("help")
    error = only(h.say("a1"), "error")
    assert "secret" not in error["message"]
    assert h.session.state.pending_question == "q1"
    h.say("a1")
    assert h.last()[-1]["content"][0]["tool_use_id"] == "q1"


def test_runaway_loop_stops(make):
    h = make(*[reply(call("nope", {}))] * config.MAX_STEPS)
    assert "circles" in only(h.say("x"), "error")["message"]


def test_stopping_early_rolls_back(make):
    h = make(reply(text("a"), text("b")))

    async def go():
        run = h.agent.run(h.session, "x", "chat")
        await anext(run)
        await run.aclose()
    asyncio.run(go())
    assert h.session.state.messages == []
    assert h.logged()[0]["outcome"] == "cancelled"


def test_log_line(make, monkeypatch):
    h = make(ask(1), reply(text("ok")))
    h.say("private thing")
    row = h.logged()[0]
    assert row["user_input"] == "private thing" and row["clarifying_questions"] == ["Q1?"]
    assert row["tokens_used"] == {"input": 10, "output": 5, "cache_read": 3, "cache_write": 2}
    assert row["outcome"] == "ok" and row["latency_ms"] >= 0
    monkeypatch.setattr(config, "LOG_USER_INPUT", False)
    h.say("other private thing")
    assert "other private thing" not in h.path.read_text()


def test_log_file_is_private(make):
    h = make(reply(text("ok")))
    h.say("x")
    assert h.path.stat().st_mode & 0o077 == 0


def test_conversation_continues_from_browser_memory(make):
    h = make(ask(1), ask(2))
    h.say("help")
    h.session = load(save(h.session))
    assert kinds(h.say("a1")) == ["question", "done"]
    assert h.last()[: 3] == h.client.requests[0]["messages"] + [h.last()[2]]
    assert h.last()[-1]["content"][0]["tool_use_id"] == "q1"


def test_hosted_logs_hold_no_text(make, monkeypatch, caplog):
    monkeypatch.setattr(config, "HOSTED", True)
    monkeypatch.setattr(config, "LOG_USER_INPUT", False)
    h = make(ask(1), RuntimeError("private thing"))
    h.say("private thing")
    assert "private" not in json.dumps(h.say("more private thing"))
    assert "private" not in h.path.read_text() + caplog.text
