import random

from rowcheck.diff import categorical_drift, diff_profiles, key_diff, numeric_drift
from rowcheck.profile import profile_path
from rowcheck.sketches import DDSketch
from rowcheck.store import Workspace


def sketch_of(values):
    s = DDSketch()
    for v in values:
        s.add(v)
    return s


def test_numeric_drift_same_distribution_is_stable():
    rng = random.Random(1)
    a = sketch_of(rng.gauss(50, 10) for _ in range(20_000))
    b = sketch_of(rng.gauss(50, 10) for _ in range(20_000))
    d = numeric_drift(a, b)
    assert d["psi"] < 0.01 and d["statistic"] < 0.03 and d["bins"] == 10


def test_numeric_drift_shifted_distribution_is_major():
    rng = random.Random(2)
    a = sketch_of(rng.gauss(50, 10) for _ in range(20_000))
    b = sketch_of(rng.gauss(62, 10) for _ in range(20_000))
    d = numeric_drift(a, b)
    assert d["psi"] > 0.25 and d["statistic"] > 0.3 and d["p_value"] < 1e-9


def test_categorical_drift_new_and_vanished_values():
    d = categorical_drift({"a": 50, "b": 50, "old": 5}, {"a": 48, "b": 52, "new": 9})
    assert d["new_values"] == ["new"] and d["vanished_values"] == ["old"]
    assert d["test"] == "chi-square" and d["dof"] == 3
    same = categorical_drift({"a": 500, "b": 500}, {"a": 1000, "b": 1000})
    assert same["psi"] == 0 and same["new_value_count"] == 0


def test_diff_profiles_schema_rows_nulls_and_types(make_csv):
    old = make_csv(
        "old.csv",
        "id,status,amount,gone\n" + "".join(f"{i},ok,{i % 50},x\n" for i in range(400)),
    )
    new = make_csv(
        "new.csv",
        "id,amount,status,extra\n"
        + "".join(
            f"{i},{'' if i % 4 == 0 else 'n' + str(i)},{'ok' if i % 2 else 'held'},y\n"
            for i in range(600)
        ),
    )
    d = diff_profiles(profile_path(old), profile_path(new))
    assert d["row_change"] == 200 and d["row_change_pct"] == 50.0
    assert d["schema"]["added"] == ["extra"] and d["schema"]["removed"] == ["gone"]
    assert d["schema"]["reordered"] and d["schema_changed"]
    assert d["schema"]["type_changes"] == [{"column": "amount", "old": "integer", "new": "string"}]
    by_name = {c["name"]: c for c in d["columns"]}
    assert by_name["amount"]["verdict"] == "major"
    assert any("missing values went from" in r for r in by_name["amount"]["reasons"])
    assert by_name["status"]["drift"]["new_values"] == ["held"]
    assert by_name["status"]["verdict"] == "major"  # half the rows moved category
    assert d["worst_verdict"] == "major"


def test_diff_of_identical_files_is_stable(make_csv):
    text = "id,v\n" + "".join(f"{i},{i * 7 % 100}\n" for i in range(500))
    d = diff_profiles(profile_path(make_csv("a.csv", text)), profile_path(make_csv("b.csv", text)))
    assert d["worst_verdict"] == "stable" and not d["schema_changed"] and d["row_change"] == 0


def test_key_diff_added_removed_changed(make_csv):
    old = make_csv("old.csv", "id,name,qty\n1,a,5\n2,b,6\n3,c,7\n4,d,\n")
    new = make_csv("new.csv", "id,name,qty\n1,a,5\n2,B,6\n4,d,9\n5,e,1\n6,f,2\n")
    with Workspace() as ws:
        ws.add("old", old)
        ws.add("new", new)
        k = key_diff(ws, ["id"])
    assert (k["added"], k["removed"], k["changed"]) == (2, 1, 2)
    assert k["changed_by_column"] == {"name": 1, "qty": 1}
    assert sorted(r[0] for r in k["added_sample"]) == [5, 6]
    assert k["removed_sample"] == [[3]]
    changes = {tuple(item["key"]): item["changes"] for item in k["changed_sample"]}
    assert changes[(2,)] == {"name": ["b", "B"]}
    assert changes[(4,)] == {"qty": [None, 9]}  # NULL -> 9 counts as a change
    assert k["duplicate_keys_old"] == 0 and "NOT EXISTS" in k["sql"]["added"]


def test_key_diff_composite_key_and_duplicates(make_csv):
    old = make_csv("old.csv", "a,b,v\n1,x,1\n1,y,2\n1,y,2\n")
    new = make_csv("new.csv", "a,b,v\n1,x,1\n1,y,3\n2,x,9\n")
    with Workspace() as ws:
        ws.add("old", old)
        ws.add("new", new)
        k = key_diff(ws, ["a", "b"])
    assert k["duplicate_keys_old"] == 1 and k["duplicate_keys_new"] == 0
    assert k["added"] == 1 and k["removed"] == 0


def test_new_and_vanished_values_use_singular_and_plural(tmp_path):
    old = tmp_path / "old.csv"
    new = tmp_path / "new.csv"
    old.write_text("kind\n" + "a\n" * 40 + "b\n" * 40 + "c\n" * 20, encoding="utf-8")
    new.write_text("kind\n" + "a\n" * 40 + "d\n" * 30 + "e\n" * 30, encoding="utf-8")
    from rowcheck.diff import diff_profiles
    from rowcheck.profile import profile_path

    result = diff_profiles(profile_path(str(old)), profile_path(str(new)))
    reasons = " | ".join(result["columns"][0]["reasons"])
    assert "2 new values:" in reasons
    assert "2 values no longer appear:" in reasons

    new.write_text("kind\n" + "a\n" * 40 + "b\n" * 30 + "z\n" * 30, encoding="utf-8")
    result = diff_profiles(profile_path(str(old)), profile_path(str(new)))
    reasons = " | ".join(result["columns"][0]["reasons"])
    assert "1 new value:" in reasons
    assert "1 value no longer appears:" in reasons
