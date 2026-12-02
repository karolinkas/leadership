"""The real app with a scripted agent, for looking at the UI without an API key.
   ./run demo      (then open http://localhost:4399)
The answers are canned and the source links are placeholders."""

import asyncio
import tempfile
from pathlib import Path

import uvicorn

from src.agent import Agent
from src.server import create_app
from tests.fakes import URL, FakeClient, Stream, call, idea, ideas, recommendation, reply, search, text


class SlowStream(Stream):
    async def __aiter__(self):
        await asyncio.sleep(0.8)
        async for e in super().__aiter__():
            if e.type == "text":
                for word in e.text.split(" "):
                    await asyncio.sleep(0.03)
                    yield type(e)(type="text", text=word + " ")
            else:
                await asyncio.sleep(0.5)
                yield e


class Demo(FakeClient):
    n = 0

    def stream(self, **r):
        mode = [m for m in r["messages"] if m["role"] == "system"][-1]["content"]
        last = [m for m in r["messages"] if m["role"] == "user"][-1]["content"][-1]
        said = (last.get("text") or last.get("content") or "").lower()
        Demo.n += 1
        found = search(*URL.values())
        if "fail" in said:
            raise RuntimeError("demo failure")
        if "deeper" in said:
            return SlowStream(reply(text(f"Start small. **Name one miss** this week, then ask:\n\n- What did I not see?\n- What would you have done?\n\nMore in [this piece]({URL['vuln']}) and [a made-up one](https://made.up/x). <img src=x onerror=alert(1)>")))
        if mode.startswith("Chat"):
            asked = sum(b.get("name") == "ask_clarifying_question"
                        for m in r["messages"] if m["role"] == "assistant" for b in m["content"])
            if asked < 3 and "just answer" not in said:
                q = ["What do you think people fear would happen if they spoke up?",
                     "When did someone last speak up, and how did you react?",
                     "What would you be willing to say first yourself?"][asked]
                return SlowStream(reply(call("ask_clarifying_question", {"question": q}, f"q{Demo.n}")))
            return SlowStream(reply(found, call("share_recommendation", recommendation(
                True, headline="Take the first risk yourself, in front of everyone.",
                body="People watch what happens to the first person who is honest. Be that person, and let them see that nothing bad follows.\n\nThen protect the next one who tries.",
                first_step="Open Thursday's retro with something you got wrong.",
                further_reading=[{"title": "On safety in teams", "url": URL["circle"]}]), f"r{Demo.n}")))
        return SlowStream(reply(found, call("share_ideas", ideas(
            idea(), idea(kind="reframe", title="Silence is information", text="Treat quiet meetings as a sign of what feels risky, and get curious before you get frustrated."),
            idea(kind="provocation", theme="Making it last", title="Who pays for honesty here?", text="List the last three people who disagreed with you. What happened to them?"),
            idea(kind="next_action", theme="Making it last", title="Agree on how we disagree", text="Write three behaviours on one page with the team this week.")),
            f"i{Demo.n}")))


if __name__ == "__main__":
    tmp = Path(tempfile.mkdtemp())
    print("Demo logs:", tmp, flush=True)
    uvicorn.run(create_app(Agent(Demo(), tmp / "s.jsonl"), ready=lambda: True, ratings_path=tmp / "r.csv", notes_path=tmp / "n.jsonl"),
                host="127.0.0.1", port=4399, log_level="warning")
