import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from src import config, run_log, session
from src.agent import Agent
from src.monitor import summarise
from src.server import create_app
from src.tools import miro as m
from tests.fakes import URL, FakeClient, call, idea, ideas, reply, search
from tests.test_server import memory, parse, say


class FakeMiro:
    """Records what would be sent to Miro, and answers like it."""

    def __init__(self, fail_at=None, status=500, frames=()):
        self.calls, self.fail_at, self.status, self.frames = [], fail_at, status, list(frames)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, body, request.headers["authorization"]))
        if self.fail_at is not None and len(self.calls) > self.fail_at:
            return httpx.Response(self.status, json={})
        if request.method == "GET":
            return httpx.Response(200, json={"data": self.frames})
        return httpx.Response(201, json={"id": f"item{len(self.calls)}"})

    def posted(self, kind):
        return [c for c in self.calls if c[0] == "POST" and c[1].endswith(kind)]


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(config, "MIRO_TOKEN", "tok")
    monkeypatch.setattr(config, "MIRO_BOARD_ID", "board1=")


def client(fake):
    return m.Miro(httpx.AsyncClient(transport=httpx.MockTransport(fake)))


def three_ideas():
    return ideas(idea(title="Open with your own miss"),
                 idea(kind="reframe", title="<script>alert(1)</script>", text="A & B"),
                 idea(kind="next_action", title="Ask first"))


def app_with(fake, tmp_path, script=None):
    agent = Agent(FakeClient(*(script or [reply(search(*URL.values()), call("share_ideas", three_ideas()))])),
                  tmp_path / "s.jsonl")
    app = create_app(agent, ready=lambda: True, ratings_path=tmp_path / "r.csv",
                     notes_path=tmp_path / "n.jsonl", miro=client(fake))
    return TestClient(app, base_url="http://127.0.0.1:4321")


def brainstorm(web):
    first = say(web, mode="brainstorm")
    return memory(first), [i["id"] for i in next(e for e in parse(first) if e["type"] == "ideas")["ideas"]]


def post(web, ids, mem):
    return web.post("/api/miro", json={"item_ids": ids, "memory": mem})


# --- the client

def test_sticky_text_is_escaped():
    text = m.content(idea(title="<script>alert(1)</script>", text="A & B"))
    assert "<script>" not in text and "&lt;script&gt;" in text and "A &amp; B" in text
    assert "Circle of Safety" in text and "Vulnerability" in text


@pytest.mark.parametrize("status, words", [(401, "MIRO_TOKEN"), (403, "boards:write"), (404, "MIRO_BOARD_ID"),
                                           (429, "rate-limiting"), (500, "500")])
def test_miro_errors_are_explained(configured, status, words):
    with pytest.raises(m.MiroError, match=words):
        asyncio.run(client(FakeMiro(fail_at=0, status=status)).create_frame("t"))


def test_new_frame_goes_right_of_existing_ones(configured):
    fake = FakeMiro(frames=[{"position": {"x": 1000}, "geometry": {"width": 400}}])
    asyncio.run(client(fake).create_frame("t"))
    frame = fake.posted("frames")[0][2]
    assert frame["position"]["x"] == 1000 + 200 + m.FRAME_GAP + m.frame_size()[0] / 2
    assert fake.calls[0][3] == "Bearer tok" and "/boards/board1=/" in fake.calls[0][1]


def test_full_frame_starts_a_new_one(configured):
    fake = FakeMiro()
    place = session.Session()
    asyncio.run(client(fake).post([(f"k{n}", idea()) for n in range(25)], place))
    assert len(fake.posted("frames")) == 2 and len(fake.posted("sticky_notes")) == 25
    assert place.miro_in_frame == 1 and len(place.miro_posted) == 25


# --- the endpoint

def test_posts_ticked_ideas_once(configured, tmp_path):
    fake = FakeMiro()
    web = app_with(fake, tmp_path)
    mem, ids = brainstorm(web)
    r = post(web, ids[:2], mem).json()
    assert r["posted"] == 2 and r["error"] is None and r["on_board"] == ids[:2]
    stickies = fake.posted("sticky_notes")
    frame_id = stickies[0][2]["parent"]["id"]
    assert {s[2]["style"]["fillColor"] for s in stickies} == {"light_yellow", "light_blue"}
    assert r["board_url"] == f"https://miro.com/app/board/board1=/?moveToWidget={frame_id}"

    # Same frame next time, and already posted ideas are not posted again.
    again = post(web, ids, r["memory"]).json()
    assert again["posted"] == 1 and set(again["on_board"]) == set(ids)
    assert len(fake.posted("frames")) == 1 and fake.posted("sticky_notes")[-1][2]["parent"]["id"] == frame_id
    assert post(web, ids, again["memory"]).json()["posted"] == 0
    assert len(fake.posted("sticky_notes")) == 3

    rows = run_log.read_jsonl(tmp_path / "s.jsonl")
    first = [r for r in rows if r.get("kind") == "miro"][0]["stickies"]
    assert [(s["key"], s["sticky_id"], s["frame_id"]) for s in first] == [
        ("t1:0", "item3", frame_id), ("t1:1", "item4", frame_id)]   # ids Miro gave the stickies
    assert [r["stickies_posted"] for r in rows if r.get("kind") == "miro"] == [2, 1, 0]
    assert dict(summarise(rows, [], []))["Stickies posted to Miro (failed posts)"] == "3 (0)"


def test_failure_halfway_remembers_what_was_posted(configured, tmp_path):
    fake = FakeMiro(fail_at=3, status=429)   # list frames, create frame, one sticky, then refused
    web = app_with(fake, tmp_path)
    mem, ids = brainstorm(web)
    r = post(web, ids, mem).json()
    assert r["posted"] == 1 and "rate-limiting" in r["error"] and r["on_board"] == ids[:1]
    fake.fail_at = None
    assert post(web, ids, r["memory"]).json()["posted"] == 2
    assert len(fake.posted("frames")) == 1


def test_posting_keeps_the_conversation_going(configured, tmp_path):
    fake = FakeMiro()
    web = app_with(fake, tmp_path, [reply(search(*URL.values()), call("share_ideas", three_ideas())),
                                    reply(search(*URL.values()), call("share_ideas", three_ideas(), id="t2"))])
    mem, ids = brainstorm(web)
    after = post(web, ids[:1], mem).json()["memory"]
    second = say(web, mode="brainstorm", memory=after)
    assert session.load(memory(second)).miro_posted == ["t1:0"]


def test_only_real_brainstorm_ideas_can_be_posted(configured, tmp_path):
    fake = FakeMiro()
    web = app_with(fake, tmp_path)
    mem, ids = brainstorm(web)
    assert post(web, ["x.y"], mem).status_code == 404
    assert post(web, ids, "forged.memory").status_code == 404
    assert post(web, [session.rating_id("other", 0, "idea")], mem).status_code == 404
    assert post(web, [session.rating_id("t1", 9, "idea")], mem).status_code == 404
    assert post(web, [], mem).status_code == 422
    assert not fake.calls


def test_off_without_settings_or_when_hosted(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MIRO_TOKEN", "")   # whatever is in your own .env
    monkeypatch.setattr(config, "MIRO_BOARD_ID", "")
    fake = FakeMiro()
    web = app_with(fake, tmp_path)
    mem, ids = brainstorm(web)
    assert web.get("/api/health").json()["miro"] is False
    assert post(web, ids, mem).status_code == 404
    monkeypatch.setattr(config, "MIRO_TOKEN", "tok")
    monkeypatch.setattr(config, "MIRO_BOARD_ID", "board1=")
    assert web.get("/api/health").json()["miro"] is True
    monkeypatch.setattr(config, "HOSTED", True)
    assert config.miro_ready() is False
    assert not fake.calls


def test_old_saved_conversations_still_load():
    s = session.Session()
    raw = json.loads(__import__("zlib").decompress(session.unseal("memory", session.save(s))))
    for key in ("miro_frame", "miro_in_frame", "miro_posted"):
        del raw[key]
    token = session.seal("memory", __import__("zlib").compress(json.dumps(raw).encode()))
    assert session.load(token).miro_posted == []
