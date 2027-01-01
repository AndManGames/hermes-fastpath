"""Parse untrusted Grocy objects and render bounded, plain-text replies."""

import re
from dataclasses import dataclass
from decimal import Decimal
from unicodedata import normalize

from .config import positive_id

Row = dict[str, object]


def row(raw: object) -> Row:
    if not isinstance(raw, dict):
        raise ValueError("expected object")
    return raw


def identifier(raw: object) -> int:
    if isinstance(raw, str) and re.fullmatch("[1-9][0-9]{0,18}", raw):
        raw = int(raw)
    if not isinstance(raw, int) or not positive_id(raw):
        raise ValueError("invalid id")
    return raw


def index(raw: object) -> dict[int, Row]:
    if not isinstance(raw, list):
        raise ValueError("expected array")
    result = {identifier(row(r)["id"]): row(r) for r in raw}
    if len(result) != len(raw):
        raise ValueError("duplicate id")
    return result


def amount(value: object) -> Decimal:
    if not isinstance(value, (str, Decimal, int)) or not re.fullmatch(
        r"[0-9]{1,10}(?:\.[0-9]{1,10})?", str(value)
    ):
        raise ValueError("invalid amount")
    return Decimal(value)


def flag(value: object) -> bool:
    if isinstance(value, (int, str)) and str(value).lower() in {"1", "0", "true", "false"}:
        return str(value).lower() in {"1", "true"}
    raise ValueError("invalid flag")


def label(value: object) -> str:
    # Exclude markup, file paths, URL schemes, bidi/control characters and delivery directives.
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 80
        or not value.strip()
        or not all(c.isalnum() or c in " -'äöü%.,()" for c in value)
    ):
        raise ValueError("unsafe label")
    return " ".join(value.split())


def resolve(products: dict[int, Row], name: str, aliases: dict[str, int]) -> int | None:
    matches = set()
    for key, product in products.items():
        raw = product["name"]
        if not isinstance(raw, str):
            raise ValueError("invalid product")
        if " ".join(normalize("NFC", raw).casefold().split()) == name:
            matches.add(key)
    if name in aliases:
        matches.add(aliases[name])
    if len(matches) != 1:
        return None
    key = matches.pop()
    if key not in products or not flag(products[key].get("active", True)):
        return None
    label(products[key]["name"])
    return key


@dataclass(frozen=True)
class Item:
    id: int
    product: int | None
    done: bool
    quantity: Decimal
    unit: int | None
    note: object


def items(raw: object, list_id: int) -> list[Item]:
    result = []
    for key, obj in index(raw).items():
        if identifier(obj["shopping_list_id"]) != list_id:
            continue
        product = obj["product_id"]
        unit = obj.get("qu_id")
        result.append(
            Item(
                key,
                identifier(product) if product is not None else None,
                flag(obj["done"]),
                amount(obj["amount"]),
                identifier(unit) if unit is not None else None,
                obj.get("note"),
            )
        )
    return result


def quantity(value: Decimal, unit: Row | None, de: bool) -> str:
    number = format(value.normalize(), "f")
    if de:
        number = number.replace(".", ",")
    if unit is None:
        return number
    name = unit.get("name_plural") if value != 1 else None
    return number + " " + label(name or unit["name"])


def contains_reply(
    open_entries: list[Item],
    products: dict[int, Row],
    name: str,
    aliases: dict[str, int],
    de: bool,
    *,
    plural: bool = False,
) -> str | None:
    """Only a product link proves membership. Never match or speak free-text notes."""
    key = resolve(products, name, aliases)
    if key is None or "active" not in products[key]:
        return None
    present = any(entry.product == key for entry in open_entries)
    if not present and any(entry.product not in products for entry in open_entries):
        return None
    product = label(products[key]["name"])
    if de:
        verb = "stehen" if plural else "steht"
        return (
            f"Ja, {product} {verb} auf deiner Einkaufsliste."
            if present
            else f"Nein, {product} {verb} nicht auf deiner Einkaufsliste."
        )
    verb = "are" if plural else "is"
    return (
        f"Yes, {product} {verb} on your shopping list."
        if present
        else f"No, {product} {verb} not on your shopping list."
    )


def shopping_reply(
    entries: list[Item], products: dict[int, Row], units: dict[int, Row], de: bool
) -> str:
    result = []
    for entry in entries:
        if entry.done:
            continue
        unit: int | None
        if entry.product is not None:
            product = products[entry.product]
            name = label(product["name"])
            # Grocy stores stock-unit amounts. Its printable list multiplies
            # by a conversion factor before using the row's display qu_id.
            unit = identifier(product["qu_id_stock"])
        else:
            name = label(entry.note)
            unit = entry.unit
        prefix = (
            quantity(entry.quantity, units[unit] if unit else None, de) + " "
            if entry.quantity
            else ""
        )
        result.append(f"{prefix}“{name}”")
    if not result:
        return "Deine Einkaufsliste ist leer." if de else "Your shopping list is empty."
    message = (
        ("Auf deiner Einkaufsliste: " if de else "On your shopping list: ")
        + ", ".join(result)
        + "."
    )
    if len(message) > 1500:
        raise ValueError("list too long")
    return message


def stock_reply(raw: object, product: Row, de: bool) -> str:
    details = row(raw)
    unit = row(details["quantity_unit_stock"])
    if identifier(row(details["product"])["id"]) != identifier(product["id"]) or identifier(
        unit["id"]
    ) != identifier(product["qu_id_stock"]):
        raise ValueError("stock detail mismatch")
    value = quantity(amount(details["stock_amount"]), unit, de)
    name = label(product["name"])
    return f"Vorrat für “{name}”: {value}." if de else f"In stock for “{name}”: {value}."
