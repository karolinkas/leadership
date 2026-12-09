"""A conversation. It lives in the visitor's browser as a signed, compressed blob.

The server keeps no conversation. The signature means a visitor cannot edit the
history; it is not encryption, and the visitor can read their own conversation.
"""

import base64
import hashlib
import hmac
import json
import time
import uuid
import zlib
from dataclasses import asdict, dataclass, field

from src import config


@dataclass
class State:
    """Everything a run may change. Committed only when the run ends well."""
    messages: list[dict] = field(default_factory=list)
    mode: str | None = None                                   # last mode told to the agent
    pending_results: list[dict] = field(default_factory=list)  # tool results owed to the API
    pending_question: str | None = None                        # tool_use id waiting for a reply
    questions_asked: int = 0
    recommended: bool = False

    def copy(self) -> "State":
        # Messages are never edited in place, so a shallow copy of the lists is enough.
        return State(list(self.messages), self.mode, list(self.pending_results),
                     self.pending_question, self.questions_asked, self.recommended)


@dataclass
class Session:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    state: State = field(default_factory=State)
    known_urls: dict[str, str] = field(default_factory=dict)   # normalised -> as searched
    grant: str | None = None                                   # access grant it was started with
    miro_frame: str | None = None                              # this conversation's frame on the board
    miro_in_frame: int = 0                                     # stickies already in that frame
    miro_posted: list[str] = field(default_factory=list)       # "tool_use_id:index" of posted ideas


class BadToken(Exception):
    pass


def _sign(purpose: str, data: bytes) -> str:
    mac = hmac.new(config.secret(), purpose.encode() + b"\0" + data, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def seal(purpose: str, data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=") + "." + _sign(purpose, data)


def unseal(purpose: str, token: str) -> bytes:
    try:
        body, signature = token.split(".")
        data = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    except ValueError:
        raise BadToken from None
    if not hmac.compare_digest(signature.encode(), _sign(purpose, data).encode()):
        raise BadToken
    return data


def save(session: Session) -> str:
    return seal("memory", zlib.compress(json.dumps(asdict(session), ensure_ascii=False).encode()))


def load(token: str) -> Session:
    raw = json.loads(zlib.decompress(unseal("memory", token)))  # only after the signature is checked
    return Session(raw["id"], State(**raw["state"]), raw["known_urls"], raw["grant"],
                   raw.get("miro_frame"), raw.get("miro_in_frame", 0), raw.get("miro_posted", []))


def rating_id(tool_use_id: str, index: int, kind: str) -> str:
    """Names one shown item: which tool call, which idea in it. Signed, so it can be trusted later."""
    return seal("rating", f"{tool_use_id}:{index}:{kind}".encode())


def read_rating_id(token: str) -> tuple[str, int, str]:
    tool_use_id, index, kind = unseal("rating", token).decode().split(":")
    return tool_use_id, int(index), kind


def make_grant(conversations: int, days: int) -> str:
    return seal("grant", json.dumps({"id": uuid.uuid4().hex[:12], "n": conversations,
                                     "exp": int(time.time()) + days * 86400}).encode())


def read_grant(token: str) -> dict:
    grant = json.loads(unseal("grant", token))
    if grant["exp"] < time.time():
        raise BadToken
    return grant


def anonymise(value: str) -> str:
    return _sign("visitor", value.encode())
