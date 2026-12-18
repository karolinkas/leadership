import asyncio

import pytest

from src import config, mcp_miro, run_log
from src.evals import annotations, eval_quality_logger
from src.monitor import summarise
from tests.test_miro import FakeMiro, client, configured  # noqa: F401  (fixture)


@pytest.fixture
def board(configured, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "LOGS", tmp_path)
    fake = FakeMiro()
    monkeypatch.setattr(mcp_miro, "miro", client(fake))
    run_log.append_jsonl(tmp_path / "sessions.jsonl", {"session_id": "s1", "kind": "miro", "stickies_posted": 2, "stickies": [
        {"key": "t1:0", "sticky_id": "st0", "frame_id": "f1", "kind": "idea", "title": "Open with your own miss"},
        {"key": "t1:1", "sticky_id": "st1", "frame_id": "f1", "kind": "reframe", "title": "Ask first"}]})
    monkeypatch.setattr(eval_quality_logger, "ratings", lambda: {"t1:0": 1})
    monkeypatch.setattr(annotations, "latest", lambda: [{"item_key": "s1:t1:1", "rating": 3, "comment": "Loved it"}])
    return fake


def call(name, **arguments):
    return asyncio.run(mcp_miro.server.call_tool(name, arguments))


def test_feedback_is_matched_to_stickies(board):
    ideas = {i["sticky_id"]: i for i in mcp_miro.board_feedback()["ideas"]}
    assert ideas["st0"]["rating"] == "not useful" and ideas["st0"]["note"] is None
    assert ideas["st1"]["rating"] == "sparked something" and ideas["st1"]["note"] == "Loved it"


def test_update_rewrites_escapes_and_is_logged(board):
    asyncio.run(mcp_miro.update_sticky("st0", "Own the miss <b>first</b>\nThen ask", "light_green"))
    method, path, body, _ = board.calls[-1]
    assert method == "PATCH" and path.endswith("/sticky_notes/st0")
    assert body == {"data": {"content": "<p>Own the miss &lt;b&gt;first&lt;/b&gt;</p><p>Then ask</p>"},
                    "style": {"fillColor": "light_green"}}
    edit = run_log.read_jsonl(config.LOGS / "sessions.jsonl")[-1]
    assert edit["kind"] == "miro_edit" and edit["action"] == "update" and edit["colour"] == "light_green"


def test_delete_removes_it_from_the_list(board):
    asyncio.run(mcp_miro.delete_sticky("st1"))
    assert board.calls[-1][0] == "DELETE"
    assert [i["sticky_id"] for i in mcp_miro.board_feedback()["ideas"]] == ["st0"]
    with pytest.raises(mcp_miro.ToolError, match="not a sticky the mentor posted"):
        asyncio.run(mcp_miro.update_sticky("st1", "back again"))


def test_only_the_mentors_stickies_can_be_changed(board):
    for tool in (lambda: mcp_miro.update_sticky("someone-elses", "x"), lambda: mcp_miro.delete_sticky("someone-elses")):
        with pytest.raises(mcp_miro.ToolError, match="not a sticky the mentor posted"):
            asyncio.run(tool())
    with pytest.raises(mcp_miro.ToolError, match="new text, a new colour"):
        asyncio.run(mcp_miro.update_sticky("st0"))
    assert not board.calls


def test_miro_errors_reach_claude_as_tool_errors(board):
    board.fail_at, board.status = 0, 401
    with pytest.raises(mcp_miro.ToolError, match="MIRO_TOKEN"):
        asyncio.run(mcp_miro.delete_sticky("st0"))
    assert [i["sticky_id"] for i in mcp_miro.board_feedback()["ideas"]] == ["st0", "st1"]  # nothing was deleted


def test_off_without_miro_settings(board, monkeypatch):
    monkeypatch.setattr(config, "MIRO_TOKEN", "")
    with pytest.raises(mcp_miro.ToolError, match="isn't set up"):
        asyncio.run(mcp_miro.update_sticky("st0", "x"))


def test_served_over_mcp(board):
    tools = {t.name: t for t in asyncio.run(mcp_miro.server.list_tools())}
    assert set(tools) == {"board_feedback", "update_sticky", "delete_sticky"}
    assert tools["delete_sticky"].annotations.destructive_hint is True
    assert not call("update_sticky", sticky_id="st0", colour="red").is_error
    # Through the MCP session, these errors reach Claude as tool results it can read and correct.
    with pytest.raises(mcp_miro.ToolError, match="Input should be"):
        call("update_sticky", sticky_id="st0", colour="not-a-colour")
    with pytest.raises(mcp_miro.ToolError, match="not a sticky"):
        call("delete_sticky", sticky_id="nope")


def test_edits_are_not_counted_as_runs(board):
    asyncio.run(mcp_miro.update_sticky("st0", colour="red"))
    rows = dict(summarise(run_log.read_jsonl(config.LOGS / "sessions.jsonl"), [], []))
    assert rows["Runs (ok / failed / cancelled)"] == "0 / 0 / 0"
