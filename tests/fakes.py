"""A scripted stand-in for the Anthropic client. No network."""

from copy import deepcopy
from types import SimpleNamespace


class NS(SimpleNamespace):
    def to_dict(self):
        def dump(v):
            if isinstance(v, SimpleNamespace):
                return {k: dump(x) for k, x in vars(v).items() if x is not None}
            return [dump(x) for x in v] if isinstance(v, list) else v
        return dump(self)


URL = {"circle": "https://simonsinek.com/circle-of-safety", "vuln": "https://brenebrown.com/vulnerability"}


def text(t):
    return NS(type="text", text=t, citations=None)


def search(*urls):
    return [NS(type="server_tool_use", id="srv", name="web_search", input={"query": "q"}),
            NS(type="web_search_tool_result", tool_use_id="srv", content=[NS(url=u, title=u) for u in urls])]


def call(name, data, id="t1"):
    return NS(type="tool_use", id=id, name=name, input=data)


def reply(*blocks, stop=None):
    flat = [b for x in blocks for b in (x if isinstance(x, list) else [x])]
    stop = stop or ("tool_use" if any(b.type == "tool_use" for b in flat) else "end_turn")
    usage = NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=3, cache_creation_input_tokens=2,
               server_tool_use=NS(web_search_requests=sum(b.type == "server_tool_use" for b in flat)))
    return NS(content=flat, stop_reason=stop, usage=usage)


class Stream:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        if isinstance(self.response, Exception):
            raise self.response
        return self

    async def __aexit__(self, *a):
        return False

    async def __aiter__(self):
        for block in self.response.content:
            yield NS(type="content_block_start", content_block=block)
            if block.type == "text":
                yield NS(type="text", text=block.text)

    async def get_final_message(self):
        return self.response


class FakeClient:
    def __init__(self, *script):
        self.script, self.requests = list(script), []
        self.beta = NS(messages=NS(stream=self.stream))

    def stream(self, **request):
        self.requests.append({**request, "messages": deepcopy(request["messages"])})
        item = self.script.pop(0)
        return Stream(item(request) if callable(item) else item)


def cite(url, concept="Circle of Safety", work="Leaders Eat Last (2014)"):
    return {"concept": concept, "work": work, "url": url}


def idea(sinek=URL["circle"], brown=URL["vuln"], **kw):
    return {"kind": "idea", "theme": "Going first", "title": "Open with your own miss",
            "text": "Say what you got wrong before asking anyone else.", "sinek": cite(sinek),
            "brown": cite(brown, "Vulnerability", "Daring Greatly (2012)"), **kw}


def ideas(*items, reading=()):
    return {"ideas": list(items) or [idea()], "further_reading": list(reading), "closing": "Which one pulls at you?"}


def recommendation(skip=False, **kw):
    return {"headline": "Go first.", "body": "One.\n\nTwo.", "first_step": "Tell one story.",
            "sinek": cite(URL["circle"]), "brown": cite(URL["vuln"], "Vulnerability", "Daring Greatly (2012)"),
            "further_reading": [], "user_asked_to_skip": skip, **kw}
