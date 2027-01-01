"""Check GitHub-only examples and proposed policy. These do not query or change GitHub."""

import json
import re
import subprocess
import sys
from pathlib import Path

import yaml
from fastpath.grammar import compile_packs
from fastpath.recognition import recognize

HERE = Path(__file__).resolve().parent
README = (HERE / "README.md").read_text(encoding="utf-8")


def test_quick_demo_matches_readme():
    actual = subprocess.check_output(  # noqa: S603 - fixed local demo with no user input
        [sys.executable, "-IB", HERE / "demo.py"], encoding="utf-8", timeout=30
    )
    expected = README.split("$ python -IB .github/demo.py\n")[1].split("```")[0]
    assert actual.splitlines() == expected.splitlines()
    assert max(map(len, actual.splitlines())) <= 36  # Keep the first demo readable on mobile.


def test_all_documented_routes_in_both_languages():
    snapshot = compile_packs()
    intents = [
        "clock.time",
        "clock.date",
        "clock.weekday",
        "calculator.calculate",
        "grocy.list",
        "grocy.stock",
        "grocy.contains",
    ]
    table = README.split("## Supported commands")[1].split("\n\n")[1]
    for row, intent in zip(table.splitlines()[2:], intents, strict=True):
        _, _, english, german, _ = row.split("|")
        for lang, sentence in (("en", english.strip()), ("de", german.strip())):
            for msg in (sentence, f'"{sentence}"\n[User sent audio: fixture.wav]'):
                hit = recognize(msg, snapshot).candidate
                assert hit and (hit.intent.name, hit.intent.language) == (intent, lang)


def test_local_links_and_issue_forms():
    for doc in [*HERE.glob("*.md"), HERE.parent / "README.md"]:
        text = doc.read_text(encoding="utf-8")
        for url in re.findall(r'\]\(([^ )]+)\)|(?:src|href)="([^"]+)"', text):
            link = url[0] or url[1]
            if "?template=" in link:
                assert (HERE / "ISSUE_TEMPLATE" / link.split("?template=")[1]).is_file()
            if link.startswith("https://"):
                continue
            path, _, anchor = link.partition("#")
            target = (doc.parent / path).resolve() if path else doc
            assert target.is_relative_to(HERE.parent) and target.exists(), link
            if anchor:
                headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.M)
                assert anchor in {t.lower().replace(" ", "-") for t in headings}, link
    for form in (HERE / "ISSUE_TEMPLATE").glob("*.yml"):
        obj = yaml.safe_load(form.read_bytes())
        if form.stem == "config":
            assert obj["blank_issues_enabled"] is False
        else:
            assert obj["name"] and obj["description"] and obj["body"]
            ids = [row["id"] for row in obj["body"] if row["type"] != "markdown"]
            assert len(ids) == len(set(ids)) > 0


def test_ci_measures_runtime_by_path_for_both_sdk_and_standalone_imports():
    workflow = yaml.safe_load((HERE / "workflows/ci.yml").read_bytes())
    commands = [
        step["run"] for step in workflow["jobs"]["test"]["steps"] if "--cov=" in step.get("run", "")
    ]
    assert len(commands) == 2
    for command in commands:
        assert "--cov=plugin/hermes-fastpath/fastpath " in command
        assert "--cov-fail-under=90" in command


def test_owner_gate_cannot_override_ci():
    def rule(name, target, ref):
        obj = json.loads((HERE / "rulesets" / f"{name}.json").read_bytes())
        assert obj["enforcement"] == "active" and obj["target"] == target
        assert obj["conditions"] == {"ref_name": {"include": [ref], "exclude": []}}
        return obj["bypass_actors"], {r["type"]: r.get("parameters") for r in obj["rules"]}

    workflow = yaml.safe_load((HERE / "workflows/ci.yml").read_bytes())
    assert workflow["permissions"] == {"contents": "read"}
    check = workflow["jobs"]["verify"]
    assert check["needs"] == "test" and check["if"] == "always()"
    bypass, main = rule("main", "branch", "refs/heads/main")
    assert not bypass and {"deletion", "non_fast_forward"} <= main.keys()
    assert main["pull_request"]["allowed_merge_methods"] == ["merge"]
    assert main["pull_request"]["required_review_thread_resolution"]
    status = main["required_status_checks"]
    assert status["strict_required_status_checks_policy"]
    assert status["required_status_checks"] == [{"context": check["name"], "integration_id": 15368}]
    owner = {"actor_type": "User", "actor_id": 60507629}
    bypass, restriction = rule("owner-merge", "branch", "refs/heads/main")
    assert restriction == {"update": None}
    assert bypass == [dict(owner, bypass_mode="pull_request")]
    bypass, creation = rule("release-creation", "tag", "refs/tags/v*")
    assert creation == {"creation": None} and bypass == [dict(owner, bypass_mode="always")]
    bypass, protected = rule("immutable-tags", "tag", "refs/tags/v*")
    assert not bypass and protected.keys() == {"update", "deletion"}
