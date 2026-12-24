import tomllib

from rowcheck.check import run_rules
from rowcheck.profile import profile_path
from rowcheck.rules import parse_rules
from rowcheck.store import Workspace
from rowcheck.suggest import suggest_rules, toml_string

from .conftest import EXAMPLES


def suggest_and_run(path, name="data"):
    text = suggest_rules(profile_path(path).data, name)
    rule_file = parse_rules(tomllib.loads(text))
    with Workspace() as ws:
        ws.add(name, path)
        results = run_rules(rule_file.rules, ws)
    return text, rule_file, results


def test_toml_string_round_trips_awkward_text():
    for value in [
        "plain",
        'quo"te',
        "back\\slash",
        "tab\there",
        "line\nbreak",
        "🚕 ünï",
        "\x01\x7f",
    ]:
        assert tomllib.loads(f"v = {toml_string(value)}")["v"] == value


def test_suggested_rules_parse_and_pass_on_their_own_data(make_csv):
    rows = ["id,status,amount,email,zip,day"]
    for i in range(1500):
        rows.append(
            f"{i},{('open', 'closed', 'held')[i % 3]},{i * 1.5},u{i}@example.com,"
            f"{i % 90000:05d},2026-01-{i % 28 + 1:02d}"
        )
    text, rule_file, results = suggest_and_run(make_csv("s.csv", "\n".join(rows) + "\n"))
    kinds = {
        (r.type, r.params.get("column") or tuple(r.params.get("columns", ())))
        for r in rule_file.rules
    }
    assert ("unique", ("id",)) in kinds
    assert ("accepted_values", "status") in kinds
    assert ("range", "amount") in kinds
    assert ("regex", "email") in kinds
    assert ("type", "day") in kinds
    assert ("type", "zip") not in kinds  # zero-padded: stays text, no number rules
    assert ("range", "zip") not in kinds
    assert "# confidence: high" in text and "# confidence: low" in text
    assert [r for r in results if r.status != "pass"] == []


def test_suggestions_for_hostile_column_names_are_valid_toml(make_csv):
    header = '"na""me\\x","tab\there","emoji 🚕"'
    path = make_csv("h.csv", header + "\n" + "".join(f"{i},a,b\n" for i in range(30)))
    text, rule_file, results = suggest_and_run(path)
    assert any(r.params.get("column") == 'na"me\\x' for r in rule_file.rules)
    assert all(r.status == "pass" for r in results)


def test_small_files_get_lower_confidence(make_csv):
    text = suggest_rules(profile_path(make_csv("t.csv", "a\n1\n2\n3\n")).data)
    assert "# confidence: high" not in text
    assert "weak evidence" in text


def test_empty_table_suggests_nothing_but_still_parses(make_csv):
    text = suggest_rules(profile_path(make_csv("e.csv", "a,b\n")).data)
    assert "[[rules]]" not in text
    assert tomllib.loads(text) == {"default_table": "data"}


def test_suggest_on_real_sample_passes_on_itself():
    path = str(EXAMPLES / "yellow_tripdata_2026-09_sample.csv")
    _text, rule_file, results = suggest_and_run(path, "trips")
    assert len(rule_file.rules) > 30
    assert [r.name for r in results if r.status != "pass"] == []
