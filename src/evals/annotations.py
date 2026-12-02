"""Notes the manager writes on an answer, saved with everything needed to learn from them later.

Each note keeps the answer it is about, the rating, the model and prompt version, and,
when running locally, the conversation that led to the answer, so it can be replayed.
"""

import hashlib
import json
from pathlib import Path

from src import config, run_log
from src.session import Session

PATH = config.LOGS / "annotations.jsonl"
MAX_FILE_BYTES = 20_000_000   # hosted: stop accepting notes rather than fill the disk
QUESTION_TOOL = "ask_clarifying_question"


def prompt_version() -> str:
    """Changes whenever the prompts change, so notes can be tied to the version they judged."""
    return hashlib.sha256(config.system_prompt().encode()).hexdigest()[:12]


def _blocks(message: dict) -> list[dict]:
    content = message["content"]
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def find_item(session: Session, tool_use_id: str, index: int) -> tuple[dict, int] | None:
    """The answer as the agent wrote it, and where it sits in the conversation."""
    for position, message in enumerate(session.state.messages):
        if message["role"] != "assistant":
            continue
        for block in _blocks(message):
            if block.get("type") == "tool_use" and block.get("id") == tool_use_id:
                data = block["input"]
                if block["name"] == "share_ideas":
                    ideas = data.get("ideas", [])
                    return (ideas[index], position) if 0 <= index < len(ideas) else None
                return {k: v for k, v in data.items() if k != "user_asked_to_skip"}, position
    return None


def scenario(session: Session, before: int) -> dict | None:
    """What the manager said up to this answer, as an evaluation scenario."""
    questions, said, mode = set(), [], "chat"
    for message in session.state.messages[:before]:
        if message["role"] == "system" and "Brainstorm" in str(message["content"]):
            mode = "brainstorm"
        elif message["role"] == "system":
            mode = "chat"
        for block in _blocks(message):
            if message["role"] == "assistant" and block.get("type") == "tool_use" and block["name"] == QUESTION_TOOL:
                questions.add(block["id"])
            elif message["role"] == "user" and block.get("type") == "text":
                said.append(block["text"])
            elif message["role"] == "user" and block.get("type") == "tool_result" and block.get("tool_use_id") in questions:
                said.append(block["content"])
    return {"mode": mode, "input": said[0], "replies": said[1:]} if said else None


def save(session: Session, tool_use_id: str, index: int, kind: str, rating: int | None,
         comment: str, path: Path = PATH) -> bool:
    found = find_item(session, tool_use_id, index)
    if found is None:
        return False
    item, position = found
    if config.HOSTED and path.exists() and path.stat().st_size > MAX_FILE_BYTES:
        raise OSError("annotation log is full")
    run_log.append_jsonl(path, {
        "timestamp": run_log.now(),
        "item_key": f"{session.id}:{tool_use_id}:{index}",
        "kind": kind,
        "rating": rating,
        "comment": comment,
        "item": item,
        # Hosted, the visitor's own messages are never stored, so there is nothing to replay.
        "scenario": None if config.HOSTED else scenario(session, position),
        "model": config.MODEL,
        "prompt_version": prompt_version(),
    })
    return True


def latest(path: Path = PATH) -> list[dict]:
    """One note per answer: the last one saved."""
    notes = {}
    for row in run_log.read_jsonl(path):
        notes[row["item_key"]] = row
    return list(notes.values())
