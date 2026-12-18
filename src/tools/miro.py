"""Posts approved brainstorm ideas to a Miro board as sticky notes. Local only.

Uses Miro's REST API v2 with one access token from the owner's Miro account
(MIRO_TOKEN) and one board (MIRO_BOARD_ID). Each brainstorm conversation gets
its own frame on that board, and every idea becomes one sticky note in it.
"""

import html
from datetime import date

import httpx

from src import config

API = "https://api.miro.com/v2"
COLOURS = {"idea": "light_yellow", "reframe": "light_blue",
           "provocation": "light_pink", "next_action": "light_green"}
STICKY = 200                     # sticky note width on the board
GAP = 40
ROWS_PER_FRAME = 6               # a frame holds 4 x 6 stickies; then a new frame starts
COLUMNS_PER_FRAME = 4
FRAME_GAP = 200
FRAME_TITLE = "Leadership mentor brainstorm"


class MiroError(Exception):
    """A failure with a message that is safe and useful to show the manager."""


def content(idea: dict) -> str:
    """Sticky text. Miro reads it as simple HTML, so every value is escaped."""
    e = lambda s: html.escape(str(s), quote=False)  # noqa: E731
    return (f"<p><strong>{e(idea['title'])}</strong></p><p>{e(idea['text'])}</p>"
            f"<p>Sinek: {e(idea['sinek']['concept'])} · Brown: {e(idea['brown']['concept'])}</p>")


def frame_size() -> tuple[int, int]:
    return (COLUMNS_PER_FRAME * (STICKY + GAP) + GAP, ROWS_PER_FRAME * (STICKY + GAP) + GAP)


def board_url(frame_id: str | None = None) -> str:
    url = f"https://miro.com/app/board/{config.MIRO_BOARD_ID}/"
    return f"{url}?moveToWidget={frame_id}" if frame_id else url


class Miro:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self._client = client

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=20)
        return self._client

    async def _call(self, method: str, path: str, **kw) -> dict:
        try:
            r = await self.client.request(method, f"{API}/boards/{config.MIRO_BOARD_ID}/{path}",
                                          headers={"Authorization": f"Bearer {config.MIRO_TOKEN}"}, **kw)
        except httpx.HTTPError:
            raise MiroError("I couldn't reach Miro. Check your connection and try again.") from None
        if r.status_code == 401:
            raise MiroError("Miro didn't accept MIRO_TOKEN. Check it in .env, then restart.")
        if r.status_code == 403:
            raise MiroError("MIRO_TOKEN isn't allowed to edit this board. It needs boards:read and boards:write.")
        if r.status_code == 404:
            raise MiroError("Miro couldn't find that board. Check MIRO_BOARD_ID in .env.")
        if r.status_code == 429:
            raise MiroError("Miro is rate-limiting right now. Wait a moment and try again.")
        if r.status_code >= 400:
            raise MiroError(f"Miro had a problem ({r.status_code}). Please try again.")
        return r.json() if r.content else {}

    async def _free_x(self) -> float:
        """Just right of every frame already on the board, so a new frame never covers old ones."""
        right, cursor = None, None
        for _ in range(20):  # at most 1,000 frames looked at
            page = await self._call("GET", "items", params={"type": "frame", "limit": 50,
                                                            **({"cursor": cursor} if cursor else {})})
            for item in page.get("data", []):
                x = (item.get("position") or {}).get("x", 0) + (item.get("geometry") or {}).get("width", 0) / 2
                right = x if right is None else max(right, x)
            cursor = page.get("cursor")
            if not cursor:
                break
        width, _ = frame_size()
        return 0 if right is None else right + FRAME_GAP + width / 2

    async def create_frame(self, title: str) -> str:
        width, height = frame_size()
        data = await self._call("POST", "frames", json={
            "data": {"title": f"{title} · {date.today().isoformat()}", "format": "custom", "type": "freeform"},
            "position": {"x": await self._free_x(), "y": 0},
            "geometry": {"width": width, "height": height},
        })
        return data["id"]

    async def post(self, ideas: list[dict], place, record: list | None = None) -> None:
        """One sticky per idea, in a grid inside the conversation's frame. A full frame gets a new one.

        `place` is the session: its miro_frame, miro_in_frame and miro_posted are updated after
        every step, so a failure halfway still remembers what reached the board. Each idea is
        a (key, idea) pair; the key goes into miro_posted. If given, `record` collects which
        sticky holds which idea, so feedback can be matched to the board later.
        """
        for key, idea in ideas:
            if place.miro_frame is None or place.miro_in_frame >= COLUMNS_PER_FRAME * ROWS_PER_FRAME:
                place.miro_frame, place.miro_in_frame = await self.create_frame(FRAME_TITLE), 0
            n = place.miro_in_frame
            column, row = n % COLUMNS_PER_FRAME, n // COLUMNS_PER_FRAME
            sticky = await self._call("POST", "sticky_notes", json={
                "data": {"content": content(idea), "shape": "square"},
                "style": {"fillColor": COLOURS.get(idea.get("kind"), "light_yellow")},
                # Relative to the frame's top left corner, at the sticky's centre.
                "position": {"x": GAP + STICKY / 2 + column * (STICKY + GAP),
                             "y": GAP + STICKY / 2 + row * (STICKY + GAP)},
                "geometry": {"width": STICKY},
                "parent": {"id": place.miro_frame},
            })
            place.miro_in_frame += 1
            place.miro_posted.append(key)
            if record is not None:
                record.append({"key": key, "sticky_id": sticky.get("id"), "frame_id": place.miro_frame,
                               "kind": idea.get("kind"), "title": idea.get("title")})

    async def get_sticky(self, sticky_id: str) -> dict:
        return await self._call("GET", f"sticky_notes/{sticky_id}")

    async def update_sticky(self, sticky_id: str, text: str | None = None, colour: str | None = None) -> dict:
        """New text (plain, escaped here) and/or a new colour. Position and frame stay as they are."""
        body: dict = {}
        if text is not None:
            body["data"] = {"content": "".join(f"<p>{html.escape(line, quote=False)}</p>"
                                               for line in text.strip().split("\n") if line.strip())}
        if colour is not None:
            body["style"] = {"fillColor": colour}
        return await self._call("PATCH", f"sticky_notes/{sticky_id}", json=body)

    async def delete_sticky(self, sticky_id: str) -> None:
        await self._call("DELETE", f"sticky_notes/{sticky_id}")
