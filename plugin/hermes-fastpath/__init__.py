"""Hermes SDK adapter. No legacy registration and no pre-authorization hooks."""

from hermes_sdk import HookContext, Plugin, SetupContext, gateway, turn
from hermes_sdk.hooks import Admitted, BlockTurn, TurnInput
from hermes_sdk.providers import interrupted

from .fastpath import __version__
from .fastpath.admission import Admissions
from .fastpath.application import build
from .fastpath.config import Settings
from .fastpath.core import Request, Router, log, transcript
from .fastpath.writer import shopping_change

plugin = Plugin()
_active: dict[int, tuple[Admissions, Router]] = {}


@plugin.setup
def setup(ctx: SetupContext) -> None:
    services = ctx.services
    try:
        settings = Settings.parse(services.settings.get("options", {}))
    except (ValueError, TypeError):
        log.error("FastPath disabled: invalid plugin options (read-only; writes must be false)")
        return
    if not settings.enabled:
        return
    base = key = ""
    if "grocy" in settings.integrations:
        base = services.secrets.get("GROCY_URL") or ""
        key = services.secrets.get("GROCY_API_KEY") or ""
    try:
        router = build(settings, services.data_dir, base, key)
    except (OSError, ValueError):
        log.error("FastPath disabled: invalid recognition resources")
        return
    gate = Admissions(settings)
    identity = id(services)
    _active[identity] = gate, router

    def cleanup() -> None:
        gate.closed.set()
        _active.pop(identity, None)

    ctx.on_cleanup(cleanup)
    log.info(
        "Hermes FastPath active; external writer=%s version=%s",
        bool(settings.writer_actions),
        __version__,
    )


@plugin.on(gateway.admitted)
def admitted(ctx: HookContext, event: Admitted) -> None:
    state = _active.get(id(ctx.services))
    if state:
        gate, _ = state
        gate.admit(
            event.session_key,
            event.platform,
            event.source_view.get("user_id"),
            event.source_view.get("chat_id"),
            event.message_id,
            event.text,
        )


@plugin.on(turn.before_start)
def before_start(ctx: HookContext, event: TurnInput) -> BlockTurn | None:
    state = _active.get(id(ctx.services))
    if not state:
        return None
    gate, router = state
    if event.parent_session_id or not event.session_id or not event.turn_id:
        router.miss("ineligible_turn")
        return None
    session = ctx.session
    origin = session.origin
    if (
        not origin
        or origin.platform != event.platform
        or not origin.user_id
        or (event.sender_id and origin.user_id != event.sender_id)
        or session.fork_origin
        or session.turn_origin
        or session.in_delegated_child()
    ):
        router.miss("ineligible_turn")
        return None
    receipt = gate.take(
        session.key, origin.platform, origin.user_id, origin.chat_id, event.user_message
    )
    if not receipt:
        router.miss(
            "normalization_failed"
            if router.diagnostics and not transcript(event.user_message)
            else "missing_admission"
        )
        return None
    request = Request(receipt.message_id, lambda: gate.closed.is_set() or interrupted())
    if gate.settings.writer_actions:
        result = shopping_change(gate, receipt, event.user_message, request)
        if result is not None:
            return BlockTurn(result)
    reply = router.route(event.user_message, request)
    if reply:
        return BlockTurn(reply)
    if (
        gate.settings.gadget_local_grocy
        and event.platform == "gadget"
        and "grocy" in router.namespaces
        and not request.cancelled()
    ):
        return _local_read_miss(router, event.user_message)
    return None


def _local_read_miss(router: Router, message: str) -> BlockTurn | None:
    # Recheck the admitted frame only. Never retry I/O or infer a negative answer.
    parsed = transcript(message)
    if not parsed or not router.engine:
        return None
    hit = router.engine(*parsed, message).candidate
    if hit and hit.intent.name in ("grocy.list", "grocy.stock", "grocy.contains"):
        return BlockTurn(
            "Das kann ich gerade nicht zuverlässig feststellen."
            if hit.intent.language == "de"
            else "I can't verify that right now."
        )
    if (
        not hit
        and "de" in router.languages
        and (router.intents is None or "grocy.contains" in router.intents)
        and any(
            f" auf {article} einkaufsliste " in f" {parsed[0]} "
            for article in ("der", "meiner", "unserer")
        )
    ):
        return BlockTurn("Das kann ich nicht eindeutig feststellen.")
    return None
