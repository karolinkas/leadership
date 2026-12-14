"""The agent loop: Anthropic Messages API with tool use.

A run starts with the manager's message and yields UI events until the agent
asks a question, shares something, or finishes speaking. If anything fails, the
session goes back to how it was before the message, so it can simply be resent.
"""

import json
import logging
import re
import time
from collections.abc import AsyncIterator

import anthropic
from pydantic import ValidationError

from src import config, run_log
from src.session import Session, State, rating_id
from src.tools import brainstorm as tools

log = logging.getLogger("mentor")

MODE_NOTES = {
    "chat": "Chat mode is now active. Use ask_clarifying_question and share_recommendation; not share_ideas.",
    "brainstorm": "Brainstorm mode is now active. Use share_ideas; not ask_clarifying_question or share_recommendation.",
}


class RunError(Exception):
    """A failure with a message that is safe and useful to show the manager."""


class Agent:
    def __init__(self, client=None, log_path=None):
        self._client = client
        self._system = config.system_prompt()
        self._tools = tools.tool_definitions()
        self.log_path = log_path or config.LOGS / "sessions.jsonl"

    @property
    def client(self):
        if self._client is None:
            # The stream sends regular pings, so two silent minutes means a dead connection.
            self._client = anthropic.AsyncAnthropic(timeout=120)
        return self._client

    async def run(self, session: Session, text: str, mode: str,
                  stats: dict | None = None) -> AsyncIterator[dict]:
        state = session.state.copy()
        stats = {} if stats is None else stats
        stats.update({"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "searches": 0,
                 "link_failures": 0, "links_removed": 0, "links_missing": 0,
                 "questions": [], "ideas": 0})
        outcome, started = "cancelled", time.monotonic()
        try:
            self._add_user_turn(state, text, mode)
            async for event in self._loop(session, state, mode, stats):
                yield event
            session.state = state
            outcome = "ok"
        except RunError as e:
            outcome = "error"
            yield {"type": "error", "message": str(e)}
        except Exception as e:
            outcome = "error"
            if config.HOSTED:  # details could contain what the visitor wrote
                log.error("run failed: %s %s", type(e).__name__, getattr(e, "request_id", ""))
            else:
                log.exception("run failed")
            yield {"type": "error", "message": explain(e)}
        finally:
            stats["outcome"] = outcome
            self._write_log(session, text, mode, outcome, started, stats)
        yield {"type": "done"}

    # --- building the request -----------------------------------------------

    def _add_user_turn(self, state: State, text: str, mode: str) -> None:
        content = list(state.pending_results)
        if state.pending_question:
            content.append({"type": "tool_result", "tool_use_id": state.pending_question, "content": text})
        else:
            content.append({"type": "text", "text": text})
        state.messages.append({"role": "user", "content": content})
        state.pending_results, state.pending_question = [], None
        if state.mode != mode:
            # A new system message, so earlier history stays untouched.
            state.messages.append({"role": "system", "content": MODE_NOTES[mode]})
            state.mode = mode

    def _request(self, messages: list[dict]) -> dict:
        return {
            "model": config.MODEL,
            "max_tokens": config.MAX_TOKENS,
            "system": self._system,
            "tools": self._tools,
            "messages": messages,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": config.EFFORT},
            "cache_control": {"type": "ephemeral"},
            # If a safety classifier declines, the API retries on another Claude model.
            "fallbacks": "default",
            "betas": ["server-side-fallback-2026-07-01"],
        }

    # --- the loop -------------------------------------------------------------

    async def _loop(self, session: Session, state: State, mode: str, stats: dict):
        link_retries = 0
        for _ in range(config.MAX_STEPS):
            response = None
            async with self.client.beta.messages.stream(**self._request(state.messages)) as stream:
                async for event in stream:
                    if event.type == "text":
                        yield {"type": "text_delta", "text": event.text}
                    elif event.type == "content_block_start":
                        if event.content_block.type == "server_tool_use":
                            yield {"type": "status", "status": "searching"}
                        elif event.content_block.type == "tool_use":
                            yield {"type": "status", "status": "writing"}
                response = await stream.get_final_message()

            self._count(response, stats)
            self._remember_urls(session, response)

            if response.stop_reason == "refusal":
                raise RunError("I can't help with that one. Try putting it another way.")
            if response.stop_reason == "max_tokens":
                raise RunError("That answer ran too long and was cut off. Try a narrower question.")

            state.messages.append({"role": "assistant",
                                   "content": [b.to_dict() for b in response.content]})

            spoken = "".join(b.text for b in response.content if b.type == "text")
            if spoken.strip():
                yield self._text_event(session, response, spoken)
            if response.stop_reason == "pause_turn":
                continue  # the API picks the search up again from here

            calls = [b for b in response.content if b.type == "tool_use"]
            if not calls:
                if not spoken.strip():
                    raise RunError("The answer came back empty. Please send that again.")
                return

            results, waiting, stop = [], None, False
            for call in calls:
                result, event, link_problem = self._use_tool(
                    session, state, call, mode, stats, link_retries, waiting is not None)
                link_retries += link_problem
                if event:
                    yield event
                    stop = True
                if result is None:
                    waiting = call.id
                else:
                    results.append(result)

            if stop:
                # Results go out with the manager's next message.
                state.pending_results, state.pending_question = results, waiting
                return
            state.messages.append({"role": "user", "content": results})
        raise RunError("I went round in circles on that. Please try again.")

    def _use_tool(self, session, state, call, mode, stats, link_retries, already_waiting):
        """Returns (tool_result or None if waiting for the manager, UI event or None, link problem?)."""

        def fail(message, link_problem=False):
            return ({"type": "tool_result", "tool_use_id": call.id, "content": message, "is_error": True},
                    None, link_problem)

        model = tools.CLIENT_TOOLS.get(call.name)
        if model is None:
            return fail(f"There is no tool called {call.name}.")
        if tools.MODE_OF_TOOL[call.name] != mode:
            return fail(f"{call.name} is not available in {mode} mode.")
        try:
            payload = model.model_validate(call.input).model_dump()
        except ValidationError as e:
            problems = [{"field": ".".join(map(str, p["loc"])), "problem": p["msg"]} for p in e.errors()]
            return fail("Invalid input: " + json.dumps(problems))

        if call.name == "ask_clarifying_question":
            if already_waiting:
                return fail("Ask one question at a time.")
            if state.questions_asked >= config.MAX_QUESTIONS:
                return fail(f"You have asked {config.MAX_QUESTIONS} questions. Share your recommendation now.")
            state.questions_asked += 1
            stats["questions"].append(payload["question"])
            return None, {"type": "question", "number": state.questions_asked, **payload}, False

        if call.name == "share_recommendation":
            early = state.questions_asked < config.MIN_QUESTIONS
            if early and not state.recommended and not payload["user_asked_to_skip"]:
                return fail(f"Ask at least {config.MIN_QUESTIONS} clarifying questions first, "
                            f"unless the manager asked to skip them. Asked so far: {state.questions_asked}.")
        elif not payload["ideas"]:
            return fail("Share at least one idea.")

        unknown = tools.check_links(payload, session.known_urls)
        if unknown:
            stats["link_failures"] += len(unknown)
            if link_retries < config.MAX_LINK_RETRIES:
                return fail("These links did not come from a search result in this conversation: "
                            + json.dumps(unknown) + ". Search for them, use a link you found, or use null.",
                            link_problem=True)
            stats["links_removed"] += tools.strip_unknown_links(payload, session.known_urls)
        elif tools.missing_links(payload) and link_retries == 0:
            return fail(f"{tools.missing_links(payload)} citation(s) have no link. Search for those concepts "
                        "once more, then share again. Use null only for what you still cannot find.",
                        link_problem=True)
        stats["links_missing"] += tools.missing_links(payload)

        if call.name == "share_recommendation":
            state.questions_asked, state.recommended = 0, True
            payload["id"] = rating_id(call.id, 0, "recommendation")
            event = {"type": "recommendation", **payload}
        else:
            for i, idea in enumerate(payload["ideas"]):
                idea["id"] = rating_id(call.id, i, idea["kind"])
            stats["ideas"] += len(payload["ideas"])
            event = {"type": "ideas", **payload}
        return {"type": "tool_result", "tool_use_id": call.id, "content": "Shown to the manager."}, event, False

    # --- helpers --------------------------------------------------------------

    @staticmethod
    def _remember_urls(session: Session, response) -> None:
        for block in response.content:
            # On a search error, content is a single object instead of a list.
            if block.type == "web_search_tool_result" and isinstance(block.content, list):
                for result in block.content:
                    key = tools.normalise(result.url)
                    if key:
                        session.known_urls.setdefault(key, result.url)

    @staticmethod
    def _text_event(session: Session, response, spoken: str) -> dict:
        sources: dict[str, str] = {}
        for block in response.content:
            for c in (getattr(block, "citations", None) or []) if block.type == "text" else []:
                url = getattr(c, "url", None)
                if url and tools.normalise(url) in session.known_urls:
                    sources[url] = c.title or url
        return {"type": "text_done", "text": clean_links(spoken, session.known_urls),
                "sources": [{"title": t, "url": u} for u, t in sources.items()]}

    @staticmethod
    def _count(response, stats: dict) -> None:
        u = response.usage
        stats["input"] += u.input_tokens or 0
        stats["output"] += u.output_tokens or 0
        stats["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
        stats["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
        server = getattr(u, "server_tool_use", None)
        stats["searches"] += (getattr(server, "web_search_requests", 0) or 0) if server else 0

    def _write_log(self, session, text, mode, outcome, started, stats) -> None:
        keep = config.LOG_USER_INPUT
        try:
            run_log.append_jsonl(self.log_path, {
                "session_id": session.id,
                "timestamp": run_log.now(),
                "mode": mode,
                "outcome": outcome,
                "user_input": text if keep else None,
                "clarifying_questions": stats["questions"] if keep else len(stats["questions"]),
                "stickies_generated": stats["ideas"],
                "stickies_posted": None,   # logged separately, when the manager posts to Miro
                "miro_board_url": None,
                "latency_ms": round((time.monotonic() - started) * 1000),
                "tokens_used": {k: stats[k] for k in ("input", "output", "cache_read", "cache_write")},
                "searches": stats["searches"],
                "link_failures": stats["link_failures"],
                "links_removed": stats["links_removed"],
                "links_missing": stats["links_missing"],
                "eval_1_score": None,      # eval runs are logged in evals.jsonl
                "model": config.MODEL,
            })
        except OSError:
            log.exception("could not write the run log")


MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
BARE_URL = re.compile(r"(?<!\]\()https?://[^\s)>\]]+")


def clean_links(text: str, known: dict[str, str]) -> str:
    """Keep links the search returned; turn the rest into plain words."""
    def md(m):
        url = known.get(tools.normalise(m[2]) or "")
        return f"[{m[1]}]({url})" if url else m[1]

    def bare(m):
        raw = m[0].rstrip(".,;:!?*_")
        url = known.get(tools.normalise(raw) or "")
        return (url if url else "(link not found)") + m[0][len(raw):]

    return BARE_URL.sub(bare, MD_LINK.sub(md, text))


# Dollars per million tokens: input, output, cache read, cache write. Plus $10 per 1,000 searches.
PRICES = {"claude-opus-5-5": (4, 20, 0.2, 5), "claude-sonnet-5-5": (2, 10, 0.1, 2.5)}


def cost(stats: dict) -> float:
    """Estimate used for the daily stop. Unknown models count as the most expensive here."""
    prices = PRICES.get(config.MODEL, (10, 50, 1, 12.5))
    tokens = sum(stats.get(k, 0) * p for k, p in zip(("input", "output", "cache_read", "cache_write"), prices))
    return tokens / 1e6 + stats.get("searches", 0) * 0.01


def explain(e: Exception) -> str:
    if config.HOSTED and not isinstance(e, (anthropic.RateLimitError, anthropic.APIConnectionError)):
        return "The mentor isn't available right now. Please try again later."
    if isinstance(e, anthropic.AuthenticationError):
        return "The API key was not accepted. Check ANTHROPIC_API_KEY in .env, then restart."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "This API key is not allowed to use that model or feature."
    if isinstance(e, anthropic.RateLimitError):
        return "Too many requests right now. Wait a moment and send it again."
    if isinstance(e, anthropic.BadRequestError):
        return f"The API rejected the request: {e.message}"
    if isinstance(e, anthropic.APIConnectionError):
        return "I couldn't reach the Claude API. Check your connection and send it again."
    if isinstance(e, anthropic.APIStatusError):
        return f"The Claude API had a problem ({e.status_code}). Please send it again."
    return "Something went wrong. Please send it again; details are in the terminal."
