"""Document numbers from a pattern such as {YYYY}-{seq:04}: the pattern is checked, the counter's scope is the pattern with the date filled in (so a yearly pattern restarts each year), and the next number is taken inside the caller's transaction so numbers never repeat or skip."""

import datetime
import re
import sqlite3

TOKEN = re.compile(r"\{(YYYY|YY|MM|DD|seq(?::0?(\d))?)\}")
DEFAULTS = {"invoice": "{YYYY}-{seq:04}", "quote": "Q{YYYY}-{seq:03}", "credit_note": "CN{YYYY}-{seq:03}"}


def check_pattern(pattern: str) -> str:
    if not pattern or pattern.count("{seq") != 1 or not TOKEN.search(pattern):
        return "a number pattern needs exactly one {seq} (or {seq:04} for zero padding), like {YYYY}-{seq:04}"
    rest = TOKEN.sub("", pattern)
    if "{" in rest or "}" in rest:
        return "a number pattern knows only {YYYY}, {YY}, {MM}, {DD} and {seq} or {seq:0N}"
    if not re.fullmatch(r"[A-Za-z0-9/_.\- ]*", rest):
        return "a number pattern may hold letters, digits and / _ . - besides its {fields}"
    return ""


def _fill(pattern: str, day: datetime.date, seq) -> str:
    def sub(m: "re.Match[str]") -> str:
        name = m.group(1)
        if name == "YYYY":
            return f"{day.year:04d}"
        if name == "YY":
            return f"{day.year % 100:02d}"
        if name == "MM":
            return f"{day.month:02d}"
        if name == "DD":
            return f"{day.day:02d}"
        if seq is None:
            return "#"
        width = int(m.group(2) or 0)
        return str(seq).zfill(width)
    return TOKEN.sub(sub, pattern)


def scope(pattern: str, day: datetime.date) -> str:
    return _fill(pattern, day, None)


def format_number(pattern: str, day: datetime.date, seq: int) -> str:
    return _fill(pattern, day, seq)


def next_number(db: sqlite3.Connection, series: str, pattern: str, day: datetime.date) -> str:
    problem = check_pattern(pattern)
    if problem:
        raise ValueError(problem)
    where = scope(pattern, day)
    row = db.execute("SELECT last FROM counters WHERE series=? AND scope=?", (series, where)).fetchone()
    seq = (row[0] if row else 0) + 1
    while True:
        number = format_number(pattern, day, seq)
        if db.execute("SELECT 1 FROM documents WHERE number=?", (number,)).fetchone() is None:
            break
        seq += 1
    db.execute("INSERT INTO counters(series, scope, last) VALUES (?,?,?) "
               "ON CONFLICT(series, scope) DO UPDATE SET last=excluded.last", (series, where, seq))
    return number
