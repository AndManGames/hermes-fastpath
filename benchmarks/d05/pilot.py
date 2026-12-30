"""D05 pilot contracts. No live transport, credentials or main-run authorization."""

import json
from datetime import UTC, datetime
from http.client import HTTPConnection
from time import monotonic

from .plan import schedule

MODEL = "openai/gpt-5-mini-2025-08-07"
PROMPT = (
    "Answer briefly in English. Use UTC. Always use utc_now for the current time "
    "or date, shopping_list for the shopping list and product_stock for stock. "
    "Use only the requested tool and answer from its result."
)
INPUT_LIMIT = 8192
OUTPUT_LIMIT = 256
# Integer micro-USD at the proposed ceiling rates. No credit for cache hits.
RESERVATION = INPUT_LIMIT // 4 + 2 * OUTPUT_LIMIT
CAP = 250_000


def schemas():
    tools = []
    for name, description in (
        ("utc_now", "Read the current UTC date and time."),
        ("shopping_list", "Read all open entries on shopping list 2."),
        ("product_stock", "Read the current stock of one product by name."),
    ):
        fields = {"name": {"type": "string"}} if name == "product_stock" else {}
        params = dict(
            type="object", properties=fields, required=list(fields), additionalProperties=False
        )
        tools.append(
            dict(
                type="function",
                function=dict(name=name, description=description, strict=True, parameters=params),
            )
        )
    return tools


def read_tool(port, tool, args):
    """Only the D05 loopback fixture; no redirects, URL arguments or credentials from env."""

    def get(path):
        conn = HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            conn.request("GET", "/api/" + path, headers={"GROCY-API-KEY": "fixture"})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("fixture unavailable")
            return json.loads(response.read())
        finally:
            conn.close()

    if tool == "utc_now" and args == {}:
        return datetime.now(UTC).isoformat(timespec="seconds")
    if tool == "shopping_list" and args == {}:
        products = {p["id"]: p for p in get("objects/products")}
        units = {u["id"]: u for u in get("objects/quantity_units")}
        entries = []
        for row in get("objects/shopping_list"):
            if row["shopping_list_id"] == 2 and not row["done"]:
                product = products[row["product_id"]]
                entries.append(
                    dict(
                        product=product["name"],
                        amount=row["amount"],
                        unit=units[product["qu_id_stock"]]["name"],
                    )
                )
        return entries
    if (
        tool == "product_stock"
        and isinstance(args, dict)
        and set(args) == {"name"}
        and isinstance(args["name"], str)
    ):
        products = [
            p for p in get("objects/products") if p["name"].casefold() == args["name"].casefold()
        ]
        if len(products) != 1 or products[0]["id"] != 8:
            raise ValueError("unknown fixture product")
        row = get("stock/products/8")
        return dict(
            product=row["product"]["name"],
            amount=row["stock_amount"],
            unit=row["quantity_unit_stock"]["name"],
        )
    raise ValueError("unexpected tool or arguments")


class Stop(RuntimeError):
    """Abort the pilot, never retry."""


class Pilot:
    """Single serial rehearsal. Reservations survive failures; never resume a stopped run."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.queue = list(schedule("pilot"))
        self.starts = []
        self.reserved = 0
        self.last = None
        self.stopped = False

    def require(self, condition):
        if self.stopped or not condition:
            self.stopped = True
            raise Stop("pilot halted")

    def turn(self, assignment, handler):
        now = self.clock()
        self.require(self.queue and self.queue[0] == assignment)
        self.require(self.last is None or now - self.last >= 30)
        self.queue.pop(0)
        self.last = now
        usage = dict(main_calls=0, input_tokens=0, output_tokens=0, cached_tokens=0)
        active = True

        def dispatch(input_bound, send):
            # Bound must come from the trusted adapter, not model output or user input.
            now = self.clock()
            self.require(active and now - self.last < 60 and usage["main_calls"] < 2)
            self.require(type(input_bound) is int and 0 < input_bound <= INPUT_LIMIT)
            self.require(self.reserved + RESERVATION <= CAP and len(self.starts) < 24)
            self.require(sum(now - t < 60 for t in self.starts) < 4)
            self.starts.append(now)
            self.reserved += RESERVATION
            usage["main_calls"] += 1
            try:
                reply = send(
                    model=MODEL,
                    max_completion_tokens=OUTPUT_LIMIT,
                    reasoning={"effort": "minimal"},
                    stream=False,
                )
                data = reply["usage"]
                inp, out = data["prompt_tokens"], data["completion_tokens"]
                self.require(type(inp) is int and 0 < inp <= input_bound)
                self.require(type(out) is int and 0 <= out <= OUTPUT_LIMIT)
                cached = (data.get("prompt_tokens_details") or {}).get("cached_tokens")
                self.require(cached is None or type(cached) is int and 0 <= cached <= inp)
                usage["input_tokens"] += inp
                usage["output_tokens"] += out
                if cached is None:
                    usage["cached_tokens"] = None
                elif usage["cached_tokens"] is not None:
                    usage["cached_tokens"] += cached
                self.require(self.clock() - self.last < 60)
                return reply
            except Exception:
                self.stopped = True
                raise

        try:
            handler(dispatch)
            self.require(self.clock() - self.last < 60)
            return usage
        except Exception:
            self.stopped = True
            raise
        finally:
            active = False
