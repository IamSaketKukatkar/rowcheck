import random
import statistics

import pytest

from rowcheck.profile import EXACT_DISTINCT_CAP, classify, profile_path


def col(profile, name):
    return profile.column(name)


@pytest.mark.parametrize(
    "text,kind",
    [
        ("42", "integer"),
        ("-7", "integer"),
        ("3.14", "float"),
        ("1e-5", "float"),
        (".5", "float"),
        ("true", "boolean"),
        ("N", "boolean"),
        ("2026-12-24", "date"),
        ("2026-12-24 10:30:00", "datetime"),
        ("2026-12-24T10:30:00.123Z", "datetime"),
        ("12/24/2026", "date"),
        ("24 Dec 2026", "date"),
        ("hello", "string"),
        ("12 apples", "string"),
        ("1.2.3", "string"),
        ("+", "string"),
    ],
)
def test_classify(text, kind):
    assert classify(text)[0] == kind


def test_types_nulls_and_blanks(make_csv):
    path = make_csv(
        "t.csv",
        "id,price,flag,day,note\n"
        "1,2.50,yes,2026-01-01,alpha\n"
        "2,,no,2026-01-02,NA\n"
        "3,7,yes,2026-01-03,   \n"
        "4,1e3,no,2026-01-04,\n",
    )
    p = profile_path(path)
    assert p.data["rows"] == 4
    assert col(p, "id")["type"] == "integer"
    assert col(p, "price")["type"] == "float"
    assert col(p, "price")["null_count"] == 1
    assert col(p, "flag")["type"] == "boolean"
    assert col(p, "day")["type"] == "date"
    assert col(p, "day")["date_range"] == {"min": "2026-01-01", "max": "2026-01-04"}
    note = col(p, "note")
    assert note["null_count"] == 2  # one empty cell and one "NA"
    assert note["blank_count"] == 1  # the cell with only spaces
    assert note["null_words"] == {"NA": 1}
    assert note["present"] == 1


def test_numeric_summary_matches_statistics_module(make_csv):
    rng = random.Random(1)
    values = [round(rng.gauss(100, 15), 2) for _ in range(2000)]
    path = make_csv("n.csv", "x\n" + "\n".join(str(v) for v in values) + "\n")
    n = col(profile_path(path), "x")["numeric"]
    assert n["min"] == min(values) and n["max"] == max(values)
    assert n["mean"] == pytest.approx(statistics.fmean(values))
    assert n["stddev"] == pytest.approx(statistics.pstdev(values))
    assert n["quantile_method"] == "exact"
    assert n["quantiles"]["p50"] == sorted(values)[(len(values) - 1) // 2]
    assert sum(n["histogram"]["counts"]) + n["histogram"]["below"] + n["histogram"][
        "above"
    ] == pytest.approx(len(values))


def test_mixed_date_formats_are_reported(make_csv):
    path = make_csv("d.csv", "when\n2026-01-05\n01/06/2026\n2026-01-07\n7 Jan 2026\n")
    c = col(profile_path(path), "when")
    assert c["patterns"]["date_formats"]["YYYY-MM-DD"] == 2
    assert len(c["patterns"]["date_formats"]) == 3
    assert any("more than one date format" in n for n in c["notes"])


def test_numbers_stored_as_text_and_stray_values(make_csv):
    rows = ["amount"] + ["10"] * 97 + ["$1,200.50", "45%", "n/a?"]
    c = col(profile_path(make_csv("a.csv", "\n".join(rows) + "\n")), "amount")
    assert c["type"] == "mostly integer"
    assert c["patterns"]["numeric_as_text"] == 2
    assert any("3 values are string, not integer" in n for n in c["notes"])


def test_spaces_case_variants_email_and_leading_zeros(make_csv):
    path = make_csv(
        "p.csv",
        "city,email,zip\n"
        "Pune,a@example.com,00501\n"
        "pune ,b@example.org,10001\n"
        " PUNE,c@example.net,02134\n"
        "Delhi,d@example.com,94105\n",
    )
    p = profile_path(path)
    city = col(p, "city")
    assert city["patterns"]["leading_or_trailing_spaces"] == 2
    assert city["patterns"]["mixed_case_duplicate_groups"] == 1
    assert set(city["patterns"]["mixed_case_duplicates"][0]) == {"Pune", "pune ", " PUNE"}
    assert col(p, "email")["patterns"]["email"] == 4
    assert col(p, "zip")["patterns"]["leading_zeros"] == 2


def test_length_counts_characters_not_bytes(make_csv):
    c = col(profile_path(make_csv("u.csv", "s\n🚕🚕\nनमस्ते\n")), "s")
    assert c["length"]["min"] == 2 and c["length"]["max"] == 6


def test_ragged_rows_show_up_in_the_profile(make_csv):
    p = profile_path(make_csv("r.csv", "a,b\n1,2\n3\n4,5,6\n"))
    assert p.data["short_rows"] == 1 and p.data["long_rows"] == 1
    assert col(p, "b")["null_count"] == 1


def test_header_only_profile(make_csv):
    p = profile_path(make_csv("h.csv", "a,b\n"))
    assert p.data["rows"] == 0
    assert col(p, "a")["type"] == "empty"


def test_high_cardinality_column_switches_to_sketches(make_csv):
    n = EXACT_DISTINCT_CAP * 3
    rng = random.Random(9)
    values = [rng.randrange(1, 10**9) for _ in range(n)]
    lines = ["id,value,group"] + [f"k{i},{v},{i % 3}" for i, v in enumerate(values)]
    p = profile_path(make_csv("big.csv", "\n".join(lines) + "\n"))
    ident = col(p, "id")
    assert ident["distinct"]["method"] == "hyperloglog"
    assert abs(ident["distinct"]["count"] - n) / n < 0.04
    assert ident["top_values_exact"] is False
    value = col(p, "value")
    assert value["numeric"]["quantile_method"] == "ddsketch"
    values.sort()
    for label, q in (("p01", 0.01), ("p50", 0.5), ("p99", 0.99)):
        truth = values[int(q * (n - 1))]
        assert abs(value["numeric"]["quantiles"][label] - truth) <= 0.0101 * truth + 1
    assert value["numeric"]["min"] == values[0] and value["numeric"]["max"] == values[-1]
    group = col(p, "group")
    assert group["distinct"] == {"count": 3, "method": "exact", "exact": True}
    assert group["value_counts"] == {"0": n // 3, "1": n // 3, "2": n // 3}


def test_spilled_column_gives_same_counts_as_exact(make_csv):
    # Same data, once below and once above the cap: totals must agree.
    n = EXACT_DISTINCT_CAP + 500
    lines = ["v,w"] + [f"{i},x" for i in range(n)] + [",x", "NA,x", " 7 ,x"]
    c = col(profile_path(make_csv("s.csv", "\n".join(lines) + "\n")), "v")
    assert c["rows"] == n + 3
    assert c["null_count"] == 2 and c["present"] == n + 1
    assert c["numeric"]["count"] == n + 1
    assert c["numeric"]["min"] == 0 and c["numeric"]["max"] == n - 1
    assert c["patterns"]["leading_or_trailing_spaces"] == 1


def test_profile_of_sqlite_table(make_db):
    path = make_db(
        "s.db",
        "CREATE TABLE t (id INTEGER, name TEXT);INSERT INTO t VALUES (1,'a'),(2,'b'),(3,NULL);",
    )
    p = profile_path(path, table="t")
    assert p.data["source"]["kind"] == "sqlite"
    assert col(p, "id")["type"] == "integer"
    assert col(p, "name")["null_count"] == 1


def test_constant_column_note_and_inf_nan(make_csv):
    p = profile_path(make_csv("c.csv", "k,x\nA,1\nA,1e999\nA,2\n"))
    assert any("the same" in n for n in col(p, "k")["notes"])
    assert col(p, "x")["patterns"]["number_too_large"] == 1
    assert col(p, "x")["numeric"]["max"] == 2
