"""Consistency checks for the shipped historical atlas. No download needed."""
import base64
import csv
import json
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / "site"


def unpack(name):
    text = (SITE / name).read_text(encoding="utf8")
    return json.loads(text.split(" = ", 1)[1].strip().removesuffix(";"))


def test_accounting_and_activity():
    data = unpack("atlas.js")
    activity = unpack("presence.js")
    with (SITE / "askubuntu.csv").open(encoding="utf8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(data) == len(activity) == 87
    assert [sum(r[k] for r in data) for k in (
        "answers", "question_comments", "answer_comments", "total", "same", "cross",
    )] == [280102, 327513, 356822, 964437, 237776, 726661]
    ever = 0
    for i, (r, row, encoded) in enumerate(zip(data, rows, activity, strict=True)):
        assert r["month"] == f"{2009+i//12}-{i%12+1:02d}"
        assert row == {k: str(v) for k, v in r.items() if k != "graph"}
        assert r["total"] == r["same"] + r["cross"] == r["answers"] + r["question_comments"] + r["answer_comments"]
        active = int.from_bytes(base64.b64decode(encoded, validate=True), "little")
        assert active.bit_count() == r["active"]
        assert (active & ~ever).bit_count() == r["new"]
        ever |= active
        assert ever == (1 << r["seen"]) - 1
        g = r["graph"]
        assert len(g["nodes"]) <= 6 * 37
        assert len(set(node[0] for node in g["nodes"])) == len(g["nodes"])
        for person, group, degree in g["nodes"]:
            assert active >> person & 1
            assert 0 <= group < g["hubs"] <= 6
            assert 1 <= degree < r["active"]
        assert len({(a, b) for a, b, *_ in g["links"]}) == len(g["links"])
        assert sum(ab + ba for a, b, ab, ba in g["links"]) <= r["cross"]
        for a, b, ab, ba in g["links"]:
            assert 0 <= a < g["hubs"] and a < b < len(g["nodes"])
            assert min(ab, ba) >= 0 and ab + ba > 0
    assert ever.bit_count() == 159316
