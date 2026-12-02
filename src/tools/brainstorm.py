"""Tool definitions, and the link guard that stops invented URLs reaching the user."""

from copy import deepcopy
from urllib.parse import parse_qsl, urlencode, urlsplit

from pydantic import BaseModel

from src import config
from src.models import Ideas, Question, Recommendation

CLIENT_TOOLS: dict[str, type[BaseModel]] = {
    "ask_clarifying_question": Question,
    "share_recommendation": Recommendation,
    "share_ideas": Ideas,
}
MODE_OF_TOOL = {
    "ask_clarifying_question": "chat",
    "share_recommendation": "chat",
    "share_ideas": "brainstorm",
}
DESCRIPTIONS = {
    "ask_clarifying_question": "Chat mode. Ask the manager one clarifying question and wait. "
    "The tool result is their answer.",
    "share_recommendation": "Chat mode. Show the manager your merged recommendation once you "
    "understand the real question. Search for sources first.",
    "share_ideas": "Brainstorm mode. Show the manager a list of merged ideas. Search for sources first.",
}


def _inline(schema: dict) -> dict:
    """Pydantic schema -> strict tool schema: refs inlined, unsupported keywords dropped."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, list):
            return [walk(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return walk({**defs[node["$ref"].split("/")[-1]],
                         **{k: v for k, v in node.items() if k != "$ref"}})
        out = {}
        for key, value in node.items():
            if key in ("$defs", "minLength"):
                continue
            if key == "title" and isinstance(value, str):
                continue  # schema titles; a *property* called title is a dict, so it stays
            out[key] = walk(value)
        return out

    return walk(deepcopy(schema))


def tool_definitions() -> list[dict]:
    """The same list in every request and both modes: changing it would break replayed history."""
    tools: list[dict] = [{
        "type": "web_search_20260318",
        "name": "web_search",
        "max_uses": config.MAX_SEARCHES,
        # Direct calls keep every result URL visible to the link guard.
        "allowed_callers": ["direct"],
    }]
    for name, model in CLIENT_TOOLS.items():
        tools.append({
            "name": name,
            "description": DESCRIPTIONS[name],
            "strict": True,
            "input_schema": _inline(model.model_json_schema()),
        })
    return tools


# --- link guard -------------------------------------------------------------

def normalise(url: str) -> str | None:
    """A comparison key, or None if this is not a web link."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").removeprefix("www.")
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.startswith("utm_")])
    return f"{host}{parts.path.rstrip('/')}" + (f"?{query}" if query else "")


def _slots(payload: dict):
    """Every dict in a payload that carries a url."""
    for item in payload.get("ideas", [payload]):
        for who in ("sinek", "brown"):
            if who in item:
                yield item[who]
    yield from payload.get("further_reading", [])


def check_links(payload: dict, known: dict[str, str]) -> list[str]:
    """Swap each link for the exact one the search returned. Returns the unknown ones."""
    unknown = []
    for slot in _slots(payload):
        if not slot.get("url"):
            slot["url"] = None
            continue
        found = known.get(normalise(slot["url"]) or "")
        if found:
            slot["url"] = found
        else:
            unknown.append(slot["url"])
    return unknown


def strip_unknown_links(payload: dict, known: dict[str, str]) -> int:
    """Last resort: remove links no search returned. Returns how many were removed."""
    removed = 0
    for slot in _slots(payload):
        if slot.get("url") and not known.get(normalise(slot["url"]) or ""):
            slot["url"] = None
            removed += 1
    payload["further_reading"] = [r for r in payload.get("further_reading", []) if r["url"]]
    return removed


def missing_links(payload: dict) -> int:
    return sum(1 for slot in _slots(payload) if not slot.get("url"))
