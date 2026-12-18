"""MCP server: lets Claude adjust your Miro board based on the feedback you gave each idea.

Run by an MCP client such as Claude Code (see .mcp.json), never by the web server:
  ./run mcp-miro

It reads, from your local logs, which sticky holds which idea and how you rated it or what
note you wrote, and it can rewrite, recolour or remove those stickies. Only stickies that the
mentor posted can be changed; everything else on the board is out of reach. Local only.
"""

from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from src import config, run_log
from src.evals import annotations, eval_quality_logger
from src.tools.miro import Miro, MiroError, board_url

Colour = Literal["light_yellow", "yellow", "orange", "light_green", "green", "light_blue", "blue",
                 "light_pink", "pink", "violet", "red", "gray"]
RATINGS = {1: "not useful", 2: "useful", 3: "sparked something"}

server = MCPServer(
    "leadership-mentor-miro",
    instructions="Tools for the leadership mentor's Miro board. Start with board_feedback: it lists the "
    "ideas posted as sticky notes, with the manager's rating (1 not useful, 2 useful, 3 sparked something) "
    "and note. Adjust stickies to reflect that feedback, for example recolour or reword them. "
    "Ask the manager before deleting a sticky. Keep the credits to Simon Sinek and Brené Brown in any new text.",
)
miro = Miro()


def runs_path():
    return config.LOGS / "sessions.jsonl"


def posted_stickies() -> dict[str, dict]:
    """Stickies the mentor posted and has not removed, by sticky id."""
    stickies: dict[str, dict] = {}
    for row in run_log.read_jsonl(runs_path()):
        if row.get("kind") == "miro":
            for s in row.get("stickies") or []:
                if s.get("sticky_id"):
                    stickies[s["sticky_id"]] = s
        elif row.get("kind") == "miro_edit" and row.get("action") == "delete":
            stickies.pop(row.get("sticky_id"), None)
    return stickies


def _check(sticky_id: str) -> dict:
    if not config.miro_ready():
        raise ToolError("Miro isn't set up. Add MIRO_TOKEN and MIRO_BOARD_ID to .env.")
    sticky = posted_stickies().get(sticky_id)
    if sticky is None:
        raise ToolError(f"{sticky_id} is not a sticky the mentor posted. Use board_feedback to see which ones are.")
    return sticky


def _log(action: str, sticky_id: str, **changes) -> None:
    run_log.append_jsonl(runs_path(), {"kind": "miro_edit", "timestamp": run_log.now(),
                                       "action": action, "sticky_id": sticky_id, **changes})


@server.tool(annotations=ToolAnnotations(read_only_hint=True))
def board_feedback() -> dict:
    """The ideas on the Miro board, each with its sticky id, kind, title, your rating and your note."""
    ratings = eval_quality_logger.ratings()
    notes = {n["item_key"].split(":", 1)[1]: n for n in annotations.latest()}
    ideas = []
    for sticky_id, s in posted_stickies().items():
        note = notes.get(s["key"], {})
        rating = ratings.get(s["key"]) or note.get("rating")
        ideas.append({"sticky_id": sticky_id, "frame_id": s.get("frame_id"), "kind": s.get("kind"),
                      "title": s.get("title"), "rating": RATINGS.get(rating), "note": note.get("comment")})
    return {"board_url": board_url() if config.MIRO_BOARD_ID else None, "ideas": ideas}


@server.tool(annotations=ToolAnnotations(destructive_hint=False, idempotent_hint=True))
async def update_sticky(sticky_id: str, text: str | None = None, colour: Colour | None = None) -> str:
    """Rewrite and/or recolour one of the mentor's stickies. Text is plain; new lines become paragraphs."""
    _check(sticky_id)
    if text is None and colour is None:
        raise ToolError("Give a new text, a new colour, or both.")
    try:
        await miro.update_sticky(sticky_id, text, colour)
    except MiroError as e:
        raise ToolError(str(e)) from None
    _log("update", sticky_id, text=text, colour=colour)
    return "Updated."


@server.tool(annotations=ToolAnnotations(destructive_hint=True))
async def delete_sticky(sticky_id: str) -> str:
    """Remove one of the mentor's stickies from the board. Ask the manager first."""
    _check(sticky_id)
    try:
        await miro.delete_sticky(sticky_id)
    except MiroError as e:
        raise ToolError(str(e)) from None
    _log("delete", sticky_id)
    return "Deleted."


if __name__ == "__main__":
    server.run()
