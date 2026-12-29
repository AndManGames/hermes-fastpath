"""One operation, two bounded decimals. Never interpret natural language as code."""

import re
from decimal import Decimal, localcontext

from .core import Intent


def _numbers(language: str) -> dict[str, int]:
    if language == "de":
        small = (
            "null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn "
            "vierzehn fünfzehn sechzehn siebzehn achtzehn neunzehn"
        ).split()
        tens = "zwanzig dreissig vierzig fünfzig sechzig siebzig achtzig neunzig".split()
    else:
        small = (
            "zero one two three four five six seven eight nine ten eleven twelve thirteen "
            "fourteen fifteen sixteen seventeen eighteen nineteen"
        ).split()
        tens = "twenty thirty forty fifty sixty seventy eighty ninety".split()
    values = {word: n for n, word in enumerate(small)}
    for i, word in enumerate(tens, 2):
        values[word] = i * 10
        for digit in range(1, 10):
            if language == "de":
                values[("ein" if digit == 1 else small[digit]) + "und" + word] = i * 10 + digit
            else:
                for sep in (" ", "-"):
                    values[word + sep + small[digit]] = i * 10 + digit
    if language == "de":
        values.update(hundert=100, einhundert=100, tausend=1000, eintausend=1000)
    else:
        values.update({"one hundred": 100, "one thousand": 1000})
    return values


_WORDS = {lang: _numbers(lang) for lang in ("de", "en")}
_PREFIXES = {
    "de": (
        "was ist das ergebnis von ",
        "wie viel sind ",
        "wieviel sind ",
        "wie viel ergibt ",
        "wieviel ergibt ",
        "was ergibt ",
        "was ist ",
        "wie viel ist ",
        "wieviel ist ",
        "kannst du bitte berechnen ",
        "kannst du mir ausrechnen ",
        "wie viel macht ",
        "wieviel macht ",
        "was macht ",
        "wie viel gibt ",
        "wie lautet das ergebnis von ",
        "rechne mir bitte ",
        "rechne mir ",
        "rechne mal ",
        "berechne mir bitte ",
        "berechne mir ",
        "rechnen wir ",
        "berechne bitte ",
        "rechne bitte ",
        "berechne ",
        "rechne ",
    ),
    "en": (
        "what is the result of ",
        "what's the result of ",
        "what do you get when ",
        "what do you get for ",
        "what do i get for ",
        "what is the answer to ",
        "what's the answer to ",
        "tell me the result of ",
        "tell me what is ",
        "tell me what's ",
        "how much are ",
        "how much would ",
        "can you please calculate ",
        "could you please calculate ",
        "would you calculate ",
        "could you compute ",
        "can you compute ",
        "can you please work out ",
        "could you please work out ",
        "what does ",
        "how much is ",
        "what is ",
        "what's ",
        "could you calculate ",
        "can you calculate ",
        "could you work out ",
        "can you work out ",
        "could you tell me what is ",
        "could you tell me what's ",
        "can you tell me what is ",
        "can you tell me what's ",
        "calculate please ",
        "compute please ",
        "figure out ",
        "how much does ",
        "calculate ",
        "compute ",
        "work out ",
    ),
}
_OPS = {
    "de": {
        "plus": "+",
        "minus": "-",
        "mal": "*",
        "multipliziert mit": "*",
        "dividiert durch": "/",
        "geteilt durch": "/",
        "durch": "/",
        "prozent von": "percent_of",
        "% von": "percent_of",
    },
    "en": {
        "plus": "+",
        "minus": "-",
        "times": "*",
        "multiplied with": "*",
        "multiplied by": "*",
        "divided by": "/",
        "percent of": "percent_of",
        "% of": "percent_of",
    },
}
_SYMBOLS = {"+": "+", "-": "-", "−": "-", "*": "*", "×": "*", "x": "*", "/": "/", "÷": "/"}


def _number(text: str, language: str) -> str | None:
    if text in _WORDS[language]:
        return str(_WORDS[language][text])
    separator = "," if language == "de" else r"\."
    if re.fullmatch(r"-?(?:0|[1-9][0-9]{0,8})(?:" + separator + r"[0-9]{1,6})?", text):
        # A single group of three is easily confused with digit grouping.
        if re.search(r"[.,][0-9]{3}$", text):
            return None
        return text.replace(",", ".")
    return None


_PAIRS: dict[str, dict[str, tuple[str, ...]]] = {
    "de": {
        **{
            start + " ": (" berechnen", " ausrechnen")
            for start in (
                "kannst du",
                "könntest du",
                "kannst du bitte",
                "könntest du bitte",
                "kannst du mir",
                "kannst du mir bitte",
                "könntest du mir",
            )
        },
        **{
            start + " ": (" ist", " ergibt", " sind")
            for start in (
                "sag mir was",
                "sag mir wie viel",
                "kannst du mir sagen was",
                "kannst du mir sagen wie viel",
            )
        },
    },
    "en": {
        start + " ": (" is", " comes to", " equals")
        for start in (
            "can you tell me what",
            "could you tell me what",
            "tell me what",
            "do you know what",
        )
    },
}


def _framing(text: str, language: str) -> tuple[str, str] | None:
    """Extract only a reviewed calculator prefix and harmless polite suffix."""
    if language not in _PREFIXES:
        return None
    if language == "de":
        text = text.removeprefix("bitte ")
    else:
        text = text.removeprefix("please ")
    for prefix, endings in _PAIRS[language].items():
        if text.startswith(prefix) and text.endswith(endings):
            end = next(part for part in endings if text.endswith(part))
            return prefix, text[len(prefix) : -len(end)]
    for prefix in _PREFIXES[language]:
        if text.startswith(prefix):
            expression = text[len(prefix) :]
            for suffix in (" bitte", " für mich") if language == "de" else (" please", " for me"):
                if expression.endswith(suffix):
                    expression = expression[: -len(suffix)]
                    break
            if prefix in ("what does ", "how much does ", "how much would "):
                for ending in (" equal", " come to", " make", " be"):
                    if expression.endswith(ending):
                        expression = expression.removesuffix(ending)
                        break
                else:
                    return None
            elif prefix.startswith("rechne "):
                expression = expression.removesuffix(" aus")
            return prefix, expression
    return None


def reserved(text: str) -> bool:
    """Reserve malformed calculator-shaped asks without capturing ordinary reads."""
    if re.match(r"(?:das ist )?[0-9]", text):
        return True
    for lang, prefixes in _PREFIXES.items():
        body = text.removeprefix("bitte " if lang == "de" else "please ")
        for prefix, endings in _PAIRS[lang].items():
            if body.startswith(prefix) and body.endswith(endings):
                first = body[len(prefix) :].partition(" ")[0]
                if first in _WORDS[lang] or first[:1] in "0123456789-+":
                    return True
        for prefix in prefixes:
            if not body.startswith(prefix):
                continue
            expression = body[len(prefix) :]
            first = expression.partition(" ")[0]
            calculator_verb = any(
                verb in prefix.split()
                for verb in (
                    "calculate",
                    "compute",
                    "work",
                    "figure",
                    "rechne",
                    "berechne",
                    "berechnen",
                    "ausrechnen",
                )
            )
            return calculator_verb or first in _WORDS[lang] or first[:1] in "0123456789-+"
    return False


def recognize(text: str, language: str) -> Intent | None:
    if len(text) > 100:
        return None
    framed = _framing(text, language)
    if framed is None:
        return None
    return expression(framed[1], language)


def expression(text: str, language: str) -> Intent | None:
    """Parse one existing bounded arithmetic expression without natural framing."""
    if len(text) > 100 or language not in _PREFIXES:
        return None
    normalized = text.replace("%", " %").replace("  ", " ")
    return _expression(normalized, language)


def voice_alias(text: str, language: str, *, preferred: str) -> Intent | None:
    # Only the observed ASR substitution on a numeric sum, never arbitrary statements.
    if language == "de" and re.fullmatch(r"das ist [0-9]{1,9} plus [0-9]{1,9}", text):
        return _expression(text.removeprefix("das ist "), language)
    # Neutral numeric voice fragments have no language cue. Never infer division
    # or subtraction from a possible date, range, or fraction.
    if language == preferred and re.fullmatch(r"[0-9]{1,9}(?: plus | ?[+*×x] ?)[0-9]{1,9}", text):
        return _expression(text, language)
    return None


def _expression(expression: str, language: str) -> Intent | None:
    for phrase, operation in _OPS[language].items():
        left, sep, right = expression.partition(" " + phrase + " ")
        if sep:
            op = operation
            break
    else:
        symbols = re.fullmatch(r"(-?[0-9.,]+) ?([-+*/×÷−x]) ?(-?[0-9.,]+)", expression)
        if not symbols:
            return None
        if expression.startswith(("0x", "-0x")):
            return None
        left, symbol, right = symbols.groups()
        op = _SYMBOLS[symbol]
    a, b = _number(left, language), _number(right, language)
    return Intent("calculator.calculate", language, (a, op, b)) if a and b else None


def calculate(intent: Intent) -> str:
    left, op, right = intent.slots
    a, b = Decimal(left), Decimal(right)
    de = intent.language == "de"
    with localcontext() as ctx:
        ctx.prec = 34
        match op:
            case "+":
                result = a + b
            case "-":
                result = a - b
            case "*":
                result = a * b
            case "/":
                if not b:
                    return (
                        "Division durch null ist nicht definiert."
                        if de
                        else "Division by zero is undefined."
                    )
                ctx.prec = 12
                result = a / b
            case "percent_of":
                result = a * b / 100
            case _:
                raise ValueError("unsupported operation")
        value = format(result.normalize(), "f") if result else "0"
    return f"Das Ergebnis ist {value.replace('.', ',')}." if de else f"The result is {value}."
