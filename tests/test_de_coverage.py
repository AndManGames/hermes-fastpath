"""German built-in coverage additions and scope contrasts; no live handlers."""

from pathlib import Path

from fastpath.grammar import compile_packs, parse_pack
from fastpath.recognition import Status, recognize


def voice(text: str) -> str:
    return f'"{text}"\n[User sent audio: fixture.wav]'


def test_german_resource_growth_is_bounded_and_versioned():
    pack = parse_pack(Path("plugin/hermes-fastpath/fastpath/languages/de.json").read_bytes())
    snapshot = compile_packs()
    assert pack["revision"] == 3
    assert len(pack["rules"]) <= 256
    assert snapshot.count <= 4096
    assert max(map(len, snapshot.frames.values())) <= 128


def test_german_everyday_clock_and_calendar_families():
    cases = {
        "clock.time": (
            "Kannst du mir sagen, wie spät es ist?",
            "Könntest du mir bitte sagen wie spät es gerade ist?",
            "Nenn mir die aktuelle Uhrzeit.",
            "Wie viel Uhr haben wir?",
            "Wie ist die aktuelle Uhrzeit?",
            "Sag mir wie spät es ist.",
            "Was ist die Uhrzeit jetzt?",
            "Wie lautet die aktuelle Uhrzeit?",
        ),
        "clock.date": (
            "Wie lautet das aktuelle Datum?",
            "Welches Datum ist heute?",
            "Könntest du mir sagen welches Datum heute ist?",
            "Was haben wir heute für ein Datum?",
            "Nenn mir bitte das heutige Datum.",
            "Sag mir welches Datum heute ist.",
        ),
        "clock.weekday": (
            "Kannst du mir sagen welcher Wochentag heute ist?",
            "Was ist der heutige Wochentag?",
            "Welcher Wochentag ist es heute?",
            "Sag mir den Wochentag von heute.",
            "Welcher Tag ist heute?",
            "Welchen Tag haben wir heute?",
        ),
    }
    snapshot = compile_packs()
    for intent, utterances in cases.items():
        for utterance in utterances:
            decision = recognize(utterance, snapshot)
            assert decision.status is Status.MATCH, (utterance, decision)
            assert decision.candidate.intent.name == intent
            audio = recognize(voice(utterance), snapshot)
            assert audio.status is Status.MATCH, (utterance, audio)
            assert audio.candidate.intent.name == intent


def test_german_explicit_shopping_and_single_product_stock():
    snapshot = compile_packs()
    for utterance in (
        "Was müssen wir noch kaufen?",
        "Was sollen wir noch einkaufen?",
        "Was brauchen wir noch zum Einkaufen?",
        "Was steht auf der Liste für den Einkauf?",
        "Lies mir den Inhalt der Einkaufsliste vor.",
        "Prüfe bitte unsere Einkaufsliste.",
    ):
        result = recognize(utterance, snapshot)
        assert result.status is Status.MATCH, (utterance, result)
        assert result.candidate.intent.name == "grocy.list"
    for utterance, product in (
        ("Welche Menge von Milch haben wir auf Lager?", "milch"),
        ("Wie viele Eier sind vorrätig?", "eier"),
        ("Zeige mir den Lagerbestand von Reis.", "reis"),
        ("Wie viel Kaffee haben wir übrig?", "kaffee"),
        ("Kannst du den Bestand von Tee prüfen?", "tee"),
    ):
        result = recognize(utterance, snapshot)
        assert result.status is Status.MATCH, (utterance, result)
        assert result.candidate.intent.name == "grocy.stock"
        assert result.candidate.intent.slots == (product,)


def test_german_ambiguous_and_out_of_scope_still_abstain():
    snapshot = compile_packs()
    for utterance in (
        "Was ist auf meiner Liste?",
        "Was fehlt uns noch?",
        "Wie spät ist das?",
        "Wie spät war es gestern?",
        "Welcher Wochentag ist morgen?",
        "Wie viel haben wir noch?",
        "Wie viele Milch sind abgelaufen?",
        "Haben wir Milch?",
        "Was fehlt auf der Liste?",
        "Lies nicht die Einkaufsliste vor.",
        "Wenn ich nach dem Datum frage, was sagst du?",
        "Wie viel Milch und Eier sind da?",
    ):
        assert not recognize(utterance, snapshot).candidate, utterance


def test_new_german_rules_do_not_enable_disputed_voice_or_mutations():
    snapshot = compile_packs()
    assert not recognize(voice("Wie spät ist das?"), snapshot).candidate
    for utterance in (
        voice("Lies die Einkaufsliste und füge Milch hinzu."),
        voice("Setze keine Milch auf die Einkaufsliste."),
    ):
        assert not recognize(utterance, snapshot).candidate
