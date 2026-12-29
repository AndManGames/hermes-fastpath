"""Join gateway admission to a single subsequent turn on the same conversation."""

from collections import OrderedDict
from dataclasses import dataclass, replace
from hashlib import sha256
from threading import Event, Lock
from time import monotonic

from .config import Settings
from .core import transcript


@dataclass(frozen=True)
class Receipt:
    source: tuple[str, str, str]
    message_id: str
    digest: bytes | None
    expires: float
    remaining: int = 1


class Admissions:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.closed = Event()
        self.lock = Lock()
        self.overflow = False
        self.receipts: OrderedDict[str, Receipt] = OrderedDict()

    def admit(
        self,
        session: str,
        platform: str,
        sender: object,
        chat: object,
        message_id: object,
        text: str,
    ) -> None:
        with self.lock:
            if (
                not session
                or not isinstance(sender, str)
                or not isinstance(chat, str)
                or not self.settings.permits(platform, sender, chat)
                or len(text) > 256
            ):
                return
            prior = self.receipts.pop(session, None)
            if len(self.receipts) >= 256:
                # An evicted message may still arrive. Fail closed for writes
                # through the rest of this activation rather than guess its ID.
                self.overflow = True
                self.receipts.popitem(last=False)
            token = ""
            if isinstance(message_id, (str, int)) and str(message_id):
                token = repr((platform, chat, sender, str(message_id)))
            # TurnInput lacks an inbound message ID. Never attribute an earlier
            # audio envelope to a later admission: overlapping turns cannot write.
            now = monotonic()
            # Expiry revokes authority, but does not prove a delayed turn ended.
            overlap = prior.remaining if prior else 0
            self.receipts[session] = Receipt(
                (platform, sender, chat),
                "" if overlap or self.overflow else token,
                # Lone surrogates must consume the slot but can never pass transcript().
                sha256(text.encode(errors="surrogatepass")).digest() if text else None,
                now + 60,
                overlap + 1,
            )

    def take(
        self, session: str, platform: str, sender: str, chat: str, message: object
    ) -> Receipt | None:
        with self.lock:
            receipt = self.receipts.get(session)
            if not receipt or receipt.source != (platform, sender, chat):
                return None
            del self.receipts[session]
            if receipt.remaining > 1:
                self.receipts[session] = replace(receipt, remaining=receipt.remaining - 1)
        if receipt.expires < monotonic() or self.closed.is_set() or not isinstance(message, str):
            return None
        parsed = transcript(message)
        if not parsed:
            return None
        if receipt.digest is None:
            return receipt if parsed[1] else None
        return (
            receipt
            if not parsed[1] and sha256(message.encode()).digest() == receipt.digest
            else None
        )
