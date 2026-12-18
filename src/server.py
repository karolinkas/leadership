"""Web server. Locally: ./run app. Hosted (HOSTED=true): the API for the public beta."""

import json
import zlib
from contextlib import aclosing
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src import config, run_log, session as sessions
from src.agent import Agent, cost
from src.evals import annotations, eval_quality_logger
from src.models import Mode
from src.tools.miro import Miro, MiroError, board_url
from src.usage import Limit, Usage

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class Message(BaseModel):
    text: str = Field(max_length=config.MAX_INPUT_CHARS)
    mode: Mode
    memory: str | None = None
    access: str | None = Field(default=None, max_length=500)
    visitor: str = Field(default="", max_length=64)


class Note(BaseModel):
    item_id: str = Field(max_length=300)
    comment: str = Field(max_length=2000)
    rating: int | None = Field(default=None, ge=1, le=3)
    memory: str


class MiroPost(BaseModel):
    item_ids: list[str] = Field(min_length=1, max_length=20)
    memory: str


class Rating(BaseModel):
    item_id: str = Field(max_length=300)
    title: str = Field(default="", max_length=300)
    rating: int = Field(ge=1, le=3)


def create_app(agent: Agent | None = None, ready=config.has_api_key,
               ratings_path=eval_quality_logger.PATH, usage: Usage | None = None,
               notes_path=annotations.PATH, miro: Miro | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    agent = agent or Agent()
    miro = miro or Miro()
    if config.HOSTED:
        config.secret()  # fail at startup rather than on the first message
        usage = usage or Usage(config.LOGS / "usage.sqlite3")
    running: set[str] = set()

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if config.HOSTED and request.url.path == "/healthz":
            return Response("ok")
        host, origin = request.headers.get("host", ""), request.headers.get("origin")
        name = urlsplit(f"//{host}").hostname
        allowed = (config.API_HOST,) if config.HOSTED else ("127.0.0.1", "localhost")
        own_site = config.SITE_ORIGIN if config.HOSTED else f"http://{host}"
        if name not in allowed:
            return JSONResponse({"detail": "Unknown host."}, 403)
        if origin != own_site and (origin or config.HOSTED) and request.method != "GET":
            return JSONResponse({"detail": "Cross-origin requests are not allowed."}, 403)
        if request.method == "POST":
            length = request.headers.get("content-length", "")
            if not length.isdigit() or int(length) > config.MAX_BODY_BYTES:
                return JSONResponse({"detail": "This conversation has become too long. Please start a new one."}, 413)
        if config.HOSTED and request.method == "OPTIONS":
            response = Response(status_code=204)
            response.headers["Access-Control-Allow-Methods"] = "POST"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            response.headers["Access-Control-Max-Age"] = "600"
        else:
            response = await call_next(request)
        if config.HOSTED:
            response.headers["Access-Control-Allow-Origin"] = config.SITE_ORIGIN
            response.headers["Vary"] = "Origin"
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/api/health")
    async def health():
        return {"ready": ready(), "beta": config.HOSTED, "request_access": config.REQUEST_ACCESS_URL,
                "miro": config.miro_ready()}

    @app.post("/api/messages")
    async def send(message: Message, request: Request):
        text = message.text.strip()
        if not text:
            raise HTTPException(422, "The message is empty.")
        if not ready():
            raise HTTPException(503, "The mentor isn't available right now." if config.HOSTED else
                                "No API key yet. Copy .env.example to .env, add ANTHROPIC_API_KEY, and restart.")
        if config.HOSTED and message.mode != "chat":
            raise HTTPException(403, "Only chat is available in this beta.")
        session = open_session(message)
        if session.id in running:
            raise HTTPException(409, "I'm still answering your last message.")
        if usage:
            try:
                # Set by Fly's proxy; visitors cannot choose it.
                ip = request.headers.get("fly-client-ip") or (request.client.host if request.client else "")
                usage.take_message(session.id, sessions.anonymise("v:" + (message.visitor or ip)),
                                   sessions.anonymise("i:" + ip), open_grant(session.grant))
            except Limit as e:
                return JSONResponse({"detail": str(e), "request_access": e.request_access}, 429)

        async def events():
            stats: dict = {}
            running.add(session.id)
            try:
                async with aclosing(agent.run(session, text, message.mode, stats)) as run:
                    async for event in run:
                        if event["type"] == "done" and stats.get("outcome") == "ok":
                            yield sse({"type": "memory", "memory": sessions.save(session)})
                        yield sse(event)
            finally:
                running.discard(session.id)
                if usage:
                    # A cancelled answer is still billed, but its size is unknown.
                    cut_off = stats.get("outcome") not in ("ok", "error")
                    usage.add_cost(cost(stats) + (0.2 if cut_off else 0))
                    if stats.get("outcome") == "error" and not stats["output"]:
                        usage.give_back(session.id)

        return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    def open_session(message: Message) -> sessions.Session:
        try:
            if message.memory:
                return sessions.load(message.memory)
        except (sessions.BadToken, zlib.error, ValueError, KeyError, TypeError):
            raise HTTPException(410, "I can't continue this saved conversation. Please delete it and start a new one.")
        grant = message.access if config.HOSTED else None
        if grant:
            open_grant(grant)
        return sessions.Session(grant=grant)

    def open_grant(token: str | None) -> dict | None:
        if not token:
            return None
        try:
            return sessions.read_grant(token)
        except (sessions.BadToken, ValueError, KeyError):
            raise HTTPException(403, "This access link is not valid any more. Please request a new one.")

    @app.post("/api/ratings")
    async def rate(rating: Rating):
        try:
            tool_use_id, index, kind = sessions.read_rating_id(rating.item_id)
        except (sessions.BadToken, ValueError):
            raise HTTPException(404, "That idea can no longer be rated.")
        eval_quality_logger.log_rating("", f"{tool_use_id}:{index}", kind, rating.title, rating.rating, ratings_path)
        return {"ok": True}

    @app.post("/api/annotations")
    async def annotate(note: Note):
        comment = note.comment.strip()
        if not comment:
            raise HTTPException(422, "The note is empty.")
        try:
            tool_use_id, index, kind = sessions.read_rating_id(note.item_id)
            session = sessions.load(note.memory)
        except (sessions.BadToken, zlib.error, ValueError, KeyError, TypeError):
            raise HTTPException(404, "This answer can no longer be annotated.")
        try:
            saved = annotations.save(session, tool_use_id, index, kind, note.rating, comment, notes_path)
        except OSError:
            raise HTTPException(503, "Notes can't be saved right now.")
        if not saved:
            raise HTTPException(404, "This answer can no longer be annotated.")
        return {"ok": True}

    @app.post("/api/miro")
    async def post_to_miro(post: MiroPost):
        if not config.miro_ready():
            raise HTTPException(404, "Miro isn't set up. Add MIRO_TOKEN and MIRO_BOARD_ID to .env, then restart.")
        try:
            session = sessions.load(post.memory)
            ids = {item: sessions.read_rating_id(item) for item in post.item_ids}
        except (sessions.BadToken, zlib.error, ValueError, KeyError, TypeError):
            raise HTTPException(404, "These ideas can no longer be posted.")
        if session.id in running:
            raise HTTPException(409, "I'm still answering your last message.")
        ideas, key_of = [], {}
        for item, (tool_use_id, index, _kind) in ids.items():
            key = key_of[item] = f"{tool_use_id}:{index}"
            found = annotations.find_item(session, tool_use_id, index)
            if found is None or "theme" not in found[0]:  # only brainstorm ideas, as the agent wrote them
                raise HTTPException(404, "These ideas can no longer be posted.")
            if key not in session.miro_posted and key not in dict(ideas):
                ideas.append((key, found[0]))

        error, stickies = None, []
        before = len(session.miro_posted)
        try:
            running.add(session.id)
            await miro.post(ideas, session, stickies)
        except MiroError as e:
            error = str(e)
        finally:
            running.discard(session.id)
        posted = len(session.miro_posted) - before
        url = board_url(session.miro_frame)
        try:
            run_log.append_jsonl(agent.log_path, {
                "session_id": session.id, "timestamp": run_log.now(), "kind": "miro",
                "stickies_posted": posted, "miro_board_url": url, "error": error,
                "stickies": stickies,  # which sticky holds which idea: lets ratings and notes reach the board
            })
        except OSError:
            pass
        # Whatever reached the board is remembered, even when Miro failed halfway.
        return {"posted": posted, "on_board": [i for i, k in key_of.items() if k in session.miro_posted],
                "board_url": url, "error": error, "memory": sessions.save(session)}

    if not config.HOSTED:
        @app.get("/")
        async def index():
            return FileResponse(config.WEB / "index.html")

        app.mount("/static", StaticFiles(directory=config.WEB), name="static")
    return app


def sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


if __name__ == "__main__":
    import uvicorn

    if config.HOSTED:
        uvicorn.run(create_app(), host="0.0.0.0", port=8080, log_level="warning", access_log=False)
    else:
        print(f"Open http://localhost:{config.PORT}")
        if not config.has_api_key():
            print("No ANTHROPIC_API_KEY found: the page will load, but the mentor can't answer yet.")
        uvicorn.run(create_app(), host=config.BIND_HOST, port=config.PORT, log_level="warning")
