import json

import pytest
from fastapi.testclient import TestClient

from src import config, session
from src.agent import Agent
from src.server import create_app
from src.usage import Usage
from tests.fakes import URL, FakeClient, call, ideas, reply, search, text

SITE = "https://leadership.example"


def parse(response):
    return [json.loads(x[6:]) for x in response.text.split("\n\n") if x.startswith("data: ")]


def memory(response):
    return next(e["memory"] for e in parse(response) if e["type"] == "memory")


def say(web, **kw):
    return web.post("/api/messages", json={"text": "hi", "mode": "chat", "visitor": "v1", **kw})


@pytest.fixture
def local(tmp_path):
    agent = Agent(FakeClient(reply(search(*URL.values()), call("share_ideas", ideas())), reply(text("ok"))), tmp_path / "s")
    app = create_app(agent, ready=lambda: True, ratings_path=tmp_path / "r.csv", notes_path=tmp_path / "n.jsonl")
    web = TestClient(app, base_url="http://127.0.0.1:4321")
    web.ratings, web.notes = tmp_path / "r.csv", tmp_path / "n.jsonl"
    return web


@pytest.fixture
def hosted(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOSTED", True)
    monkeypatch.setattr(config, "SITE_ORIGIN", SITE)
    monkeypatch.setattr(config, "API_HOST", "api.example")
    monkeypatch.setenv("STATE_SECRET", "test-secret")

    def make(*script, **limits):
        for k, v in limits.items():
            monkeypatch.setattr(config, k, v)
        client = FakeClient(*(script or [reply(text("ok"))] * 40))
        usage = Usage(tmp_path / "u.sqlite3")
        app = create_app(Agent(client, tmp_path / "s"), ready=lambda: True, ratings_path=tmp_path / "r.csv", usage=usage,
                         notes_path=tmp_path / "n.jsonl")
        web = TestClient(app, base_url="https://api.example", headers={"origin": SITE, "fly-client-ip": "1.1.1.1"})
        web.usage, web.fake, web.ratings = usage, client, tmp_path / "r.csv"
        return web
    return make


# --- local

def test_page_and_assets_load(local):
    page = local.get("/")
    assert page.status_code == 200 and "default-src 'none'" in page.headers["content-security-policy"]
    for name in ("app.js", "theme.js", "features.js", "style.css", "icq.css", "flower.svg", "fonts/hanken-grotesk-latin-wght-normal.woff2"):
        assert local.get(f"/static/{name}").status_code == 200


def test_turn_rating_and_continuing(local):
    first = say(local, mode="brainstorm")
    item = next(e for e in parse(first) if e["type"] == "ideas")["ideas"][0]
    assert local.post("/api/ratings", json={"item_id": item["id"], "title": item["title"], "rating": 3}).json() == {"ok": True}
    assert "Open with your own miss,3" in local.ratings.read_text()
    assert local.post("/api/ratings", json={"item_id": item["id"], "rating": 4}).status_code == 422
    assert local.post("/api/ratings", json={"item_id": "x.y", "rating": 1}).status_code == 404
    assert parse(say(local, mode="brainstorm", memory=memory(first)))[-1]["type"] == "done"


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example", "evil.example:4321"])
def test_other_hosts_are_blocked(local, host):
    assert local.get("/", headers={"host": host}).status_code == 403


def test_other_origins_are_blocked(local):
    assert local.post("/api/messages", json={}, headers={"origin": "https://evil.example"}).status_code == 403


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "   "}, {"text": "x" * 8001}, {"mode": "other"}])
def test_bad_messages(local, body):
    assert say(local, **body).status_code == 422


def test_without_a_key(tmp_path):
    web = TestClient(create_app(Agent(FakeClient(), tmp_path / "s"), ready=lambda: False), base_url="http://localhost")
    assert web.get("/api/health").json()["ready"] is False
    assert ".env" in say(web).json()["detail"]


def test_source_files_are_not_served(local):
    for path in ("/static/../agent.py", "/static/%2e%2e/agent.py", "/.env", "/static/..%2f..%2f.env"):
        assert local.get(path).status_code == 404


# --- memory

def test_edited_memory_is_refused(local):
    token = memory(say(local, mode="brainstorm"))
    body, signature = token.split(".")
    flipped = body[:40] + ("A" if body[40] != "A" else "B") + body[41:]
    for bad in (f"{flipped}.{signature}", body, "x", "a.b.c", f"{body}.é", session.seal("grant", b"{}")):
        assert say(local, memory=bad).status_code == 410


# --- hosted beta

def test_one_conversation_per_visitor(hosted):
    web = hosted()
    first = say(web)
    assert first.status_code == 200
    again = say(web)
    assert again.status_code == 429 and again.json()["request_access"] is True
    assert say(web, memory=memory(first)).status_code == 200      # but it can be continued


def test_clearing_the_browser_is_limited_by_address(hosted):
    web = hosted(MAX_PER_IP=2)
    assert [say(web, visitor=f"v{i}").status_code for i in range(3)] == [200, 200, 429]
    assert say(web, visitor="v9", memory=None).status_code == 429


def test_message_limit_survives_replaying_old_memory(hosted):
    web = hosted(MAX_MESSAGES=3)
    old = memory(say(web))
    assert [say(web, memory=old).status_code for _ in range(3)] == [200, 200, 429]


def test_access_link_gives_more(hosted):
    web = hosted()
    say(web)
    token = session.make_grant(2, 30)
    assert [say(web, access=token).status_code for _ in range(3)] == [200, 200, 429]
    assert say(web, access=token[:-2] + "xx").status_code == 403
    assert say(web, access=session.make_grant(2, -1)).status_code == 403


def test_daily_budget_stops_everyone(hosted):
    web = hosted(DAILY_BUDGET_USD=1.0)
    web.usage.add_cost(1.0)
    r = say(web)
    assert r.status_code == 429 and "today" in r.json()["detail"] and not web.fake.requests


def test_cost_is_recorded(hosted):
    web = hosted()
    say(web)
    assert web.usage.spent_today() > 0


def test_failed_first_message_is_not_the_beta_try(hosted):
    web = hosted(RuntimeError(), reply(text("ok")))
    assert parse(say(web))[0]["type"] == "error"
    assert say(web).status_code == 200


def test_hosted_only_answers_its_own_site(hosted):
    web = hosted()
    assert web.post("/api/messages", json={}, headers={"origin": "https://evil.example"}).status_code == 403
    assert TestClient(web.app, base_url="https://api.example").post("/api/messages", json={}).status_code == 403
    assert web.get("/api/health", headers={"host": "evil.example"}).status_code == 403
    preflight = web.options("/api/messages")
    assert preflight.status_code == 204 and preflight.headers["access-control-allow-origin"] == SITE
    assert say(web).headers["access-control-allow-origin"] == SITE


def test_hosted_serves_no_pages_and_only_chat(hosted):
    web = hosted()
    assert web.get("/").status_code == 404 and web.get("/static/app.js").status_code == 404
    assert say(web, mode="brainstorm").status_code == 403
    assert web.get("/healthz", headers={"host": "10.0.0.1"}).text == "ok"


def test_huge_body_is_refused(hosted):
    assert say(hosted(MAX_BODY_BYTES=100), text="x" * 200).status_code == 413


def test_hosted_keeps_no_text_or_addresses(hosted, tmp_path):
    web = hosted()
    say(web, text="private thing", visitor="visitor-abc")
    item = session.rating_id("t1", 0, "idea")
    web.post("/api/ratings", json={"item_id": item, "title": "private title", "rating": 2})
    for path in tmp_path.iterdir():
        data = path.read_bytes()
        for secret in (b"private title", b"1.1.1.1", b"visitor-abc"):
            assert secret not in data, path


def test_hosted_needs_a_secret(hosted, monkeypatch):
    monkeypatch.delenv("STATE_SECRET")
    with pytest.raises(RuntimeError):
        hosted()


# --- the public website

def test_site_contains_only_the_interface(tmp_path, monkeypatch):
    from src import site
    monkeypatch.setattr(site, "DIST", tmp_path / "dist")
    site.build("https://api.example", "leadership.example")
    files = {str(p.relative_to(tmp_path / "dist")) for p in (tmp_path / "dist").rglob("*") if p.is_file()}
    assert files == {"index.html", "README.md", "CNAME", ".nojekyll", "static/features.js", *(f"static/{f}" for f in site.FILES)}
    page = (tmp_path / "dist/index.html").read_text()
    assert "fly.dev" not in page
    assert "connect-src https://api.example;" in page and 'src="static/app.js"' in page
    everything = "".join(p.read_text(errors="ignore") for p in (tmp_path / "dist").rglob("*.*") if p.is_file())
    assert "sk-ant" not in everything and "STATE_SECRET" not in everything


def test_site_without_a_server_contacts_nobody(tmp_path, monkeypatch):
    from src import site
    monkeypatch.setattr(site, "DIST", tmp_path / "dist")
    site.build(None, "leadership.example")
    assert "connect-src 'none';" in (tmp_path / "dist/index.html").read_text()
    assert "window.API = null;" in (tmp_path / "dist/static/features.js").read_text()


# --- notes on answers

def note(web, item, mem, **kw):
    return web.post("/api/annotations", json={"item_id": item, "comment": "Too generic for my team.", "memory": mem, **kw})


def test_note_is_saved_with_the_answer_and_conversation(local):
    first = say(local, text="My team avoids hard talks", mode="brainstorm")
    item = next(e for e in parse(first) if e["type"] == "ideas")["ideas"][0]
    assert note(local, item["id"], memory(first), rating=1).json() == {"ok": True}
    row = json.loads(local.notes.read_text().splitlines()[0])
    assert row["comment"] == "Too generic for my team." and row["rating"] == 1 and row["kind"] == "idea"
    assert row["item"]["title"] == item["title"] and "id" not in row["item"]
    assert row["scenario"] == {"mode": "brainstorm", "input": "My team avoids hard talks", "replies": []}
    assert len(row["prompt_version"]) == 12


@pytest.mark.parametrize("change", [{"comment": "  "}, {"comment": "x" * 2001}, {"rating": 4}])
def test_bad_notes(local, change):
    first = say(local, mode="brainstorm")
    item = next(e for e in parse(first) if e["type"] == "ideas")["ideas"][0]["id"]
    assert note(local, item, memory(first), **change).status_code == 422


def test_note_needs_the_real_conversation(local):
    first = say(local, mode="brainstorm")
    item = next(e for e in parse(first) if e["type"] == "ideas")["ideas"][0]["id"]
    assert note(local, "x.y", memory(first)).status_code == 404
    assert note(local, item, "forged.memory").status_code == 404
    assert note(local, session.rating_id("other", 0, "idea"), memory(first)).status_code == 404
    assert note(local, session.rating_id("t1", 9, "idea"), memory(first)).status_code == 404
    assert not local.notes.exists()


def test_hosted_notes_keep_no_conversation(hosted, tmp_path):
    web = hosted(reply(search(*URL.values()), call("share_recommendation", __import__("tests.fakes", fromlist=["x"]).recommendation(skip=True))))
    first = say(web, text="private situation")
    rec = next(e for e in parse(first) if e["type"] == "recommendation")
    assert note(web, rec["id"], memory(first)).status_code == 200
    saved = (tmp_path / "n.jsonl").read_text()
    assert "private situation" not in saved and '"scenario": null' in saved and "Too generic" in saved
