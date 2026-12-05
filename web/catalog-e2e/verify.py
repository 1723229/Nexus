import csv
import datetime
import decimal
import io
import json
import re
import sys
from html.parser import HTMLParser


class H(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = {}

    def handle_starttag(self, t, a):
        self.tags.setdefault(t, []).append(dict(a))


def ok(q, msg):
    if not q:
        raise AssertionError(msg)


def check(key, txt, tr, tool_result):
    def has(*ss):
        return all(x.lower() in txt.lower() for x in ss)

    def used(s):
        return any(
            (s in x.get("title", "") or s in x.get("input", ""))
            and x.get("status") == "completed"
            and not x.get("error")
            for x in tr
        )

    if key == "csv":
        ok(
            list(csv.reader(io.StringIO(txt)))
            == [
                ["name", "note"],
                ["Reed, Mia", 'She said "yes"'],
                ["Bo", "first line\nsecond line"],
            ],
            "RFC 4180 fields",
        )
    if key == "calculator":
        v = json.loads(txt, parse_float=decimal.Decimal)
        x = (
            decimal.Decimal("138.75") * 8 + decimal.Decimal("64.25") * 3
        ) * decimal.Decimal("1.075")
        ok(
            v["raw"] == x
            and v["rounded"] == x.quantize(decimal.Decimal(".01"))
            and used("calc.py"),
            "Independent decimal arithmetic, skill script",
        )
    if key == "timezone":
        ok(has("UTC", "Asia/Kolkata", "23:45", "05:15"), "Timezones + time")
        dates = re.findall(r"\d{4}-\d\d-\d\d", txt)
        ok(
            any(
                (datetime.date.fromisoformat(x) - datetime.date.fromisoformat(y)).days
                == 1
                for x in dates
                for y in dates
            ),
            "Next-day rollover",
        )
    if key == "git":
        ok(
            has("pending-note.txt", "untracked") and used("git_status"),
            "New file is untracked",
        )
    if key == "sqlite":
        ok(json.loads(txt) == {"North": 59, "South": 13}, "SUM grouped values")
    if key == "graph":
        ok(
            has("Cedar-271", "Orchid-418", "reviews")
            and used("create_entities")
            and used("create_relations")
            and (used("read_graph") or used("open_nodes") or used("search_nodes"))
            and used("kg.py"),
            "entities, relation, reread and bundled script",
        )
    if key == "public-html":
        h = H()
        h.feed(txt)
        ok(
            all(t in h.tags for t in ["html", "title", "main", "h1"])
            and h.tags["html"][0].get("lang")
            and any(
                a.get("href") == "https://www.rfc-editor.org/rfc/rfc8259.txt"
                for a in h.tags.get("a", [])
            )
            and has("Bray", "JavaScript Object Notation", "Data Interchange Format"),
            "RFC metadata, source href and HTML semantics",
        )
    if key == "architecture":
        def strings(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, list):
                for child in value:
                    yield from strings(child)
            elif isinstance(value, dict):
                yield from strings(list(value.values()))

        titles = {
            title.strip()
            for string in strings(tool_result)
            for title in re.findall(r"^- \d+ ([^\n]+)$", string, re.M)
        }
        cited = [title for title in titles if title.casefold() in txt.casefold()]
        ok(
            has("flask", "## Context", "## Decision") and len(cited) >= 2
            and used("adr-template.md"),
            "Actual Flask sections & ADR template",
        )
    if key == "conversion":
        ok(
            re.search(r"^# Orchid inspection", txt, re.M)
            and "**Lot AZ-421**" in txt
            and all(re.search(r"^[*-] " + z, txt, re.M) for z in ["North", "South"]),
            "heading, emphasis and list survive conversion",
        )
    if key == "planning":
        ok(
            has("Deliverable", "Owner", "Acceptance")
            and len([l for l in txt.splitlines() if l.startswith("|")]) >= 5
            and has("receipt"),
            "3 owned acceptance rows",
        )
    if key == "roundtrip":
        d = json.loads(txt)
        ok(
            d == {"id": "QA-481", "enabled": False, "qty": 0}
            and type(d["enabled"]) is bool
            and type(d["qty"]) is int,
            "Native JSON types and value after SSE",
        )
    if key == "tiers":
        ok(
            all(
                re.search(r"\|\s*" + z + r"\s*\|[^\n]*?" + m, txt, re.I)
                for z, m in [
                    ("Hot", "Online"),
                    ("Cool", "Online"),
                    ("Cold", "Online"),
                    ("Archive", "Offline"),
                ]
            )
            and "https://learn.microsoft.com/" in txt
            and used("table_maker.py"),
            "4 tier/access pairs, upstream URL and real table script",
        )


payload = json.load(sys.stdin)
check(payload["key"], payload["text"], payload["calls"], payload.get("toolResult"))
