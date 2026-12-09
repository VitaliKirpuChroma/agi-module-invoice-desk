"""The desk: business profile, clients and documents. Drafts have no number; finalising takes the next gap-free number in one transaction and freezes the business and client as they were; payments, sending and cancelling (a credit note, never a deletion) change status; receivables, revenue and the backup are read from here."""

import datetime
import hashlib
import json
import re
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from kit import Store

from . import iban as bank
from .calc import ROUNDINGS, VAT_MODES, Line, Totals, compute
from .labels import LANGUAGES
from .money import ZERO, dec, plain, round_money
from .numbering import DEFAULTS, check_pattern, next_number
from .pdf.images import Image, ImageError
from .schema import MIGRATIONS

KINDS = ("invoice", "quote", "credit_note")
KIND_NAMES = {"invoice": "Invoice", "quote": "Quote", "credit_note": "Credit note"}
SERIES_SETTING = {"invoice": "invoice_pattern", "quote": "quote_pattern", "credit_note": "credit_pattern"}
FILTERS = ("all", "draft", "open", "sent", "paid", "overdue", "cancelled")
BUSINESS_FIELDS = ("name", "address", "email", "phone", "website", "vat_id", "reg_no", "iban", "bic", "bank",
                   "currency", "language", "payment_days", "vat_rate", "terms", "footer", "logo")
CLIENT_FIELDS = ("name", "email", "address", "vat_id", "country", "currency", "language", "vat_mode",
                 "payment_days", "notes")
BUCKETS = ("not_due", "0-30", "31-60", "61-90", "90+")


class DeskError(ValueError):
    pass


def _iso(day: datetime.date) -> str:
    return day.isoformat()


def parse_date(value: Any, what: str = "date") -> datetime.date:
    if isinstance(value, datetime.date):
        return value
    text = str(value or "").strip()
    try:
        return datetime.date.fromisoformat(text[:10])
    except ValueError:
        raise DeskError(f"{what} must be a date like 2026-12-31 (got '{text}')") from None


def _currency(code: Any) -> str:
    text = str(code or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", text):
        raise DeskError(f"a currency is a 3-letter ISO code like EUR or USD (got '{code}')")
    return text


class Desk:
    def __init__(self, store: Store, settings: Callable[[str, str], str], data_dir: Path, out_dir: Callable[..., Path],
                 today: Callable[[], datetime.date] = datetime.date.today):
        self.store = store
        self.setting = settings
        self.data_dir = Path(data_dir)
        self.out_dir = out_dir
        self.today = today

    @classmethod
    def open(cls, path, settings, data_dir, out_dir, today=datetime.date.today) -> "Desk":
        return cls(Store(path, MIGRATIONS), settings, data_dir, out_dir, today)

    def _now(self) -> str:
        return datetime.datetime.now().isoformat(timespec="seconds")

    def business(self) -> Dict[str, Any]:
        raw = self.store.value("SELECT value FROM profile WHERE key='business'")
        data = json.loads(raw) if raw else {}
        out: Dict[str, Any] = {k: "" for k in BUSINESS_FIELDS}
        out.update({"currency": "EUR", "language": "en", "payment_days": 14, "vat_rate": "0"})
        out.update({k: v for k, v in data.items() if v not in (None,)})
        return out

    def is_setup(self) -> bool:
        return bool(self.business().get("name"))

    def save_business(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        current = self.business()
        clean: Dict[str, Any] = {}
        for key, value in changes.items():
            if key not in BUSINESS_FIELDS or value is None:
                continue
            clean[key] = value.strip() if isinstance(value, str) else value
        if "name" in clean and not clean["name"]:
            raise DeskError("the business needs a name")
        if clean.get("iban"):
            problem = bank.iban_problem(clean["iban"])
            if problem:
                raise DeskError(f"the IBAN {clean['iban']} is not valid: {problem}")
            clean["iban"] = bank.compact(clean["iban"])
        if clean.get("bic"):
            if not bank.valid_bic(clean["bic"]):
                raise DeskError(f"the BIC {clean['bic']} is not valid: 8 or 11 letters and digits, like DEUTDEFF")
            clean["bic"] = bank.compact(clean["bic"])
        if "currency" in clean:
            clean["currency"] = _currency(clean["currency"])
        if "language" in clean:
            clean["language"] = self._language(clean["language"])
        if "payment_days" in clean:
            clean["payment_days"] = self._days(clean["payment_days"])
        if "vat_rate" in clean:
            clean["vat_rate"] = plain(self._rate(clean["vat_rate"]))
        if "logo" in clean:
            clean["logo"] = self._keep_logo(clean["logo"]) if clean["logo"] else ""
        current.update(clean)
        if not current.get("name"):
            raise DeskError("the business needs a name: pass name")
        self.store.run("INSERT INTO profile(key, value) VALUES ('business', ?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(current),))
        return current

    def save_logo_bytes(self, data: bytes, name: str = "logo") -> str:
        try:
            Image.parse(data)
        except ImageError as e:
            raise DeskError(str(e)) from None
        ext = ".jpg" if data[:2] == b"\xff\xd8" else ".png"
        target = self.data_dir / "logos" / ("logo-" + hashlib.sha256(data).hexdigest()[:12] + ext)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return str(target)

    def _keep_logo(self, path: str) -> str:
        source = Path(str(path).strip().strip('"')).expanduser()
        if not source.is_file():
            raise DeskError(f"there is no logo file {path}")
        if source.stat().st_size > 8 << 20:
            raise DeskError("the logo is larger than 8 MB: use a smaller PNG or JPEG")
        return self.save_logo_bytes(source.read_bytes())

    @staticmethod
    def _language(value: Any) -> str:
        code = str(value or "").strip().lower()[:2]
        if code not in LANGUAGES:
            raise DeskError(f"the language must be one of {', '.join(LANGUAGES)} (got '{value}')")
        return code

    @staticmethod
    def _days(value: Any) -> int:
        try:
            days = int(value)
        except (TypeError, ValueError):
            raise DeskError(f"payment days must be a whole number (got '{value}')") from None
        if not 0 <= days <= 365:
            raise DeskError("payment days are from 0 to 365")
        return days

    @staticmethod
    def _rate(value: Any) -> Decimal:
        try:
            rate = dec(value, "vat_rate")
        except ValueError as e:
            raise DeskError(str(e)) from None
        if not ZERO <= rate <= Decimal(100):
            raise DeskError("a VAT rate is a percent from 0 to 100")
        return rate

    def list_clients(self, query: str = "", limit: int = 50, offset: int = 0) -> Tuple[List[dict], int]:
        like = f"%{query.strip()}%"
        where = "WHERE name LIKE ? OR email LIKE ? OR vat_id LIKE ?"
        total = self.store.value(f"SELECT COUNT(*) FROM clients {where}", (like, like, like), 0)
        rows = self.store.rows(f"SELECT * FROM clients {where} ORDER BY name COLLATE NOCASE LIMIT ? OFFSET ?",
                               (like, like, like, limit, offset))
        out = []
        for row in rows:
            client = dict(row)
            client.update(self._client_balance(row["id"]))
            out.append(client)
        return out, total

    def _client_balance(self, client_id: int) -> dict:
        open_total: Dict[str, Decimal] = {}
        count = 0
        for doc in self._docs("kind='invoice' AND status IN ('issued','sent') AND client_id=?", (client_id,)):
            balance = dec(doc["gross"]) - self._paid(doc["id"])
            if balance > 0:
                open_total[doc["currency"]] = open_total.get(doc["currency"], ZERO) + balance
                count += 1
        invoiced = self.store.value("SELECT COUNT(*) FROM documents WHERE client_id=? AND kind='invoice' "
                                    "AND status!='draft'", (client_id,), 0)
        return {"open": {k: str(v) for k, v in open_total.items()}, "open_count": count, "invoices": invoiced}

    def find_client(self, ref: Any) -> Optional[dict]:
        text = str(ref or "").strip()
        if not text:
            return None
        row = None
        if re.fullmatch(r"#?\d+", text):
            row = self.store.one("SELECT * FROM clients WHERE id=?", (int(text.lstrip("#")),))
        if row is None:
            row = self.store.one("SELECT * FROM clients WHERE name=? COLLATE NOCASE", (text,))
        if row is None:
            rows = self.store.rows("SELECT * FROM clients WHERE name LIKE ? ORDER BY name LIMIT 3", (f"%{text}%",))
            if len(rows) == 1:
                row = rows[0]
            elif len(rows) > 1:
                names = ", ".join(r["name"] for r in rows)
                raise DeskError(f"'{text}' matches more than one client ({names}): give the full name or the id")
        return dict(row) if row else None

    def save_client(self, fields: Dict[str, Any], client_id: Optional[int] = None) -> Tuple[dict, bool]:
        clean: Dict[str, Any] = {}
        for key in CLIENT_FIELDS:
            if key in fields and fields[key] is not None:
                value = fields[key]
                clean[key] = value.strip() if isinstance(value, str) else value
        if clean.get("currency"):
            clean["currency"] = _currency(clean["currency"])
        if clean.get("language"):
            clean["language"] = self._language(clean["language"])
        if clean.get("vat_mode") and clean["vat_mode"] not in VAT_MODES:
            raise DeskError(f"vat_mode is one of {', '.join(VAT_MODES)}")
        if clean.get("payment_days") not in (None, ""):
            clean["payment_days"] = self._days(clean["payment_days"])
        elif "payment_days" in clean:
            clean["payment_days"] = None
        if clean.get("country"):
            clean["country"] = clean["country"].upper()[:2] if len(clean["country"]) <= 3 else clean["country"]
        existing = None
        if client_id is not None:
            existing = self.store.one("SELECT * FROM clients WHERE id=?", (client_id,))
            if existing is None:
                raise DeskError(f"there is no client #{client_id}: list_clients shows them")
        elif clean.get("name"):
            existing = self.store.one("SELECT * FROM clients WHERE name=? COLLATE NOCASE", (clean["name"],))
        if existing is None:
            if not clean.get("name"):
                raise DeskError("a new client needs a name")
            cols = ["created"] + list(clean)
            try:
                cur = self.store.run(f"INSERT INTO clients({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                     [self._now()] + list(clean.values()))
                return dict(self.store.one("SELECT * FROM clients WHERE id=?", (cur.lastrowid,))), True
            except sqlite3.IntegrityError:
                existing = self.store.one("SELECT * FROM clients WHERE name=? COLLATE NOCASE", (clean["name"],))
                if existing is None:
                    raise
        if "name" in clean and not clean["name"]:
            raise DeskError("a client's name cannot be empty")
        if clean:
            sets = ", ".join(f"{k}=?" for k in clean)
            try:
                self.store.run(f"UPDATE clients SET {sets} WHERE id=?", list(clean.values()) + [existing["id"]])
            except Exception as e:
                if "UNIQUE" in str(e):
                    raise DeskError(f"another client is already called {clean.get('name')}") from None
                raise
        return dict(self.store.one("SELECT * FROM clients WHERE id=?", (existing["id"],))), False

    def _docs(self, where: str, params: Sequence[Any] = ()) -> List[dict]:
        return [dict(r) for r in self.store.rows(f"SELECT * FROM documents WHERE {where}", params)]

    def _paid(self, doc_id: int) -> Decimal:
        rows = self.store.rows("SELECT amount FROM payments WHERE doc_id=?", (doc_id,))
        return sum((dec(r["amount"]) for r in rows), ZERO)

    def lines(self, doc_id: int) -> List[Line]:
        rows = self.store.rows("SELECT * FROM lines WHERE doc_id=? ORDER BY pos", (doc_id,))
        return [Line(r["description"], dec(r["qty"]), dec(r["price"]), r["unit"], dec(r["discount"]),
                     dec(r["vat_rate"])) for r in rows]

    def totals(self, doc: dict) -> Totals:
        return compute(self.lines(doc["id"]), doc["currency"], doc["rounding"], doc["vat_mode"])

    def find(self, ref: Any) -> dict:
        text = str(ref or "").strip()
        if not text:
            raise DeskError("say which document: its number, like 2026-0001, or #id for a draft")
        row = self.store.one("SELECT * FROM documents WHERE number=?", (text,))
        if row is None:
            row = self.store.one("SELECT * FROM documents WHERE number=? COLLATE NOCASE", (text,))
        if row is None:
            m = re.fullmatch(r"(?:#|id:?|draft\s*#?)\s*(\d+)", text, re.I) or re.fullmatch(r"(\d+)", text)
            if m:
                row = self.store.one("SELECT * FROM documents WHERE id=?", (int(m.group(1)),))
        if row is None:
            rows = self.store.rows("SELECT number FROM documents WHERE number LIKE ? ORDER BY id DESC LIMIT 2",
                                   (f"%{text}",))
            if len(rows) == 1:
                row = self.store.one("SELECT * FROM documents WHERE number=?", (rows[0]["number"],))
        if row is None:
            raise DeskError(f"there is no invoice, quote or credit note '{text}': list_invoices shows them")
        return dict(row)

    def state(self, doc: dict, today: Optional[datetime.date] = None) -> str:
        today = today or self.today()
        status = doc["status"]
        if (doc["kind"] == "invoice" and status in ("issued", "sent") and doc.get("due_date")
                and doc["due_date"] < _iso(today) and dec(doc["gross"]) - self._paid(doc["id"]) > 0):
            return "overdue"
        return status

    def detail(self, doc: dict) -> dict:
        totals = self.totals(doc)
        paid = self._paid(doc["id"])
        gross = totals.gross
        payments = [dict(r) for r in self.store.rows("SELECT date, amount, note FROM payments WHERE doc_id=? "
                                                      "ORDER BY date, id", (doc["id"],))]
        client = json.loads(doc["client"]) if doc.get("client") else self._client_row(doc["client_id"])
        out = dict(doc)
        out.update({
            "state": self.state(doc), "client_name": client.get("name", ""), "client_data": client,
            "lines": [line.as_dict() for line in self.lines(doc["id"])], "totals": totals.as_dict(),
            "paid": str(paid), "balance": str(gross - paid if doc["kind"] == "invoice" else ZERO),
            "payments": payments, "ref_number": self._number_of(doc.get("ref_id")),
            "ref_date": self.store.value("SELECT issue_date FROM documents WHERE id=?", (doc.get("ref_id") or 0,), ""),
            "credit_notes": [r["number"] for r in self.store.rows(
                "SELECT number FROM documents WHERE ref_id=? AND kind='credit_note'", (doc["id"],))],
            "label": self.label(doc),
        })
        return out

    def label(self, doc: dict) -> str:
        return doc["number"] or f"draft #{doc['id']}"

    def _number_of(self, doc_id: Optional[int]) -> str:
        if not doc_id:
            return ""
        return self.store.value("SELECT number FROM documents WHERE id=?", (doc_id,), "") or ""

    def _client_row(self, client_id: int) -> dict:
        row = self.store.one("SELECT * FROM clients WHERE id=?", (client_id,))
        return dict(row) if row else {"name": "?"}

    def _parse_items(self, items: Sequence[dict], default_vat: Decimal) -> List[Line]:
        if not items:
            raise DeskError("an invoice needs at least one item with a description and a price")
        if len(items) > 500:
            raise DeskError("an invoice takes at most 500 items")
        out = []
        for i, raw in enumerate(items, 1):
            if not isinstance(raw, dict):
                raise DeskError(f"item {i} must be an object with description, qty and price")
            try:
                out.append(Line.parse(raw, default_vat))
            except ValueError as e:
                raise DeskError(f"item {i}: {e}") from None
        return out

    def create(self, *, kind: str = "invoice", client: Any = None, items: Sequence[dict] = (), due_days: Any = None,
               notes: str = "", draft: bool = False, currency: str = "", language: str = "", vat_mode: str = "",
               issue_date: Any = None, from_quote: str = "", draft_id: Any = None) -> Tuple[dict, List[str]]:
        said: List[str] = []
        if kind not in ("invoice", "quote"):
            raise DeskError("kind is invoice or quote; a credit note comes from cancelling an invoice")
        biz = self.business()
        if not biz.get("name"):
            raise DeskError("set up your business first: call setup_business with at least its name "
                            "(and IBAN for payment details)")
        quote = None
        if from_quote:
            quote = self.find(from_quote)
            if quote["kind"] != "quote":
                raise DeskError(f"{from_quote} is not a quote")
            if not items:
                items = [line.as_dict() for line in self.lines(quote["id"])]
            client = client or quote["client_id"]
            currency = currency or quote["currency"]
            language = language or quote["language"]
            vat_mode = vat_mode or quote["vat_mode"]
        existing = None
        if draft_id not in (None, ""):
            existing = self.find(f"#{str(draft_id).lstrip('#')}")
            if existing["status"] != "draft":
                raise DeskError(f"{self.label(existing)} is already final: it cannot be edited. "
                                f"Cancel it with mark_invoice (that makes a credit note) and make a new one")
            kind = existing["kind"]
            client = client or existing["client_id"]
        if client in (None, ""):
            raise DeskError("say who the invoice is for: a client name or id (save_client adds details)")
        row = self.find_client(client)
        if row is None:
            if isinstance(client, int) or re.fullmatch(r"#?\d+", str(client).strip()):
                raise DeskError(f"there is no client {client}: list_clients shows them")
            row, _ = self.save_client({"name": str(client).strip()})
            said.append(f"Added a new client '{row['name']}' (no address yet: save_client adds it).")
        default_vat = self._rate(biz.get("vat_rate") or 0)
        lines = self._parse_items(items, default_vat) if items or not existing else self.lines(existing["id"])
        currency = _currency(currency or (existing or {}).get("currency") or row.get("currency") or biz["currency"])
        language = self._language(language or (existing or {}).get("language") or row.get("language")
                                  or biz["language"])
        vat_mode = vat_mode or (existing or {}).get("vat_mode") or row.get("vat_mode") or "standard"
        if vat_mode not in VAT_MODES:
            raise DeskError(f"vat_mode is one of {', '.join(VAT_MODES)}")
        rounding = self.setting("rounding", "line")
        rounding = rounding if rounding in ROUNDINGS else "line"
        if due_days in (None, ""):
            due_days = (existing or {}).get("due_days")
        if due_days in (None, ""):
            due_days = row.get("payment_days") if row.get("payment_days") is not None else biz.get("payment_days", 14)
        due_days = self._days(due_days)
        issue = parse_date(issue_date, "issue_date") if issue_date else None
        totals = compute(lines, currency, rounding, vat_mode)
        if kind == "invoice" and totals.gross < 0:
            raise DeskError("an invoice's total cannot be negative: to give money back, cancel the invoice "
                            "(it makes a credit note)")
        with self.store.tx() as db:
            if existing:
                doc_id = existing["id"]
                db.execute("UPDATE documents SET client_id=?, currency=?, language=?, vat_mode=?, rounding=?, "
                           "due_days=?, notes=?, issue_date=?, net=?, vat=?, gross=? WHERE id=?",
                           (row["id"], currency, language, vat_mode, rounding, due_days,
                            notes if notes else existing["notes"], _iso(issue) if issue else existing["issue_date"],
                            str(totals.net), str(totals.vat), str(totals.gross), doc_id))
                db.execute("DELETE FROM lines WHERE doc_id=?", (doc_id,))
            else:
                cur = db.execute(
                    "INSERT INTO documents(kind, status, client_id, currency, language, vat_mode, rounding, due_days, "
                    "notes, issue_date, ref_id, net, vat, gross, created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (kind, "draft", row["id"], currency, language, vat_mode, rounding, due_days, notes or "",
                     _iso(issue) if issue else None, quote["id"] if quote else None,
                     str(totals.net), str(totals.vat), str(totals.gross), self._now()))
                doc_id = cur.lastrowid
            db.executemany("INSERT INTO lines(doc_id, pos, description, qty, unit, price, discount, vat_rate) "
                           "VALUES (?,?,?,?,?,?,?,?)",
                           [(doc_id, i, ln.description, str(ln.qty), ln.unit, str(ln.price), str(ln.discount),
                             str(ln.vat_rate)) for i, ln in enumerate(lines)])
            if not draft:
                self._finalise(db, doc_id, issue)
            if quote is not None and not draft:
                db.execute("UPDATE documents SET status='accepted' WHERE id=? AND status IN ('issued','sent')",
                           (quote["id"],))
        return self.detail(self.find(f"#{doc_id}")), said

    def _finalise(self, db, doc_id: int, issue: Optional[datetime.date] = None) -> None:
        doc = dict(db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone())
        if doc["status"] != "draft":
            return
        if not db.execute("SELECT 1 FROM lines WHERE doc_id=?", (doc_id,)).fetchone():
            raise DeskError("a document needs at least one line before it is final")
        day = issue or (parse_date(doc["issue_date"]) if doc["issue_date"] else self.today())
        kind = doc["kind"]
        pattern = self.setting(SERIES_SETTING[kind], DEFAULTS[kind])
        problem = check_pattern(pattern)
        if problem:
            raise DeskError(f"the setting {SERIES_SETTING[kind]} '{pattern}' is wrong: {problem}")
        latest = db.execute("SELECT MAX(issue_date) FROM documents WHERE kind=? AND number IS NOT NULL",
                            (kind,)).fetchone()[0]
        if latest and _iso(day) < latest:
            raise DeskError(f"numbers follow dates: the last {KIND_NAMES[kind].lower()} is dated {latest}, so this one "
                            f"cannot be dated {_iso(day)}; leave issue_date out (today) or use {latest} or later")
        number = next_number(db, kind, pattern, day)
        biz = self.business()
        client = dict(db.execute("SELECT * FROM clients WHERE id=?", (doc["client_id"],)).fetchone())
        due = day + datetime.timedelta(days=int(doc["due_days"]))
        reference = ""
        if kind == "invoice":
            try:
                reference = bank.rf_reference(number)
            except ValueError:
                reference = ""
        db.execute("UPDATE documents SET number=?, status='issued', issue_date=?, due_date=?, reference=?, "
                   "business=?, client=?, finalised=? WHERE id=?",
                   (number, _iso(day), _iso(due) if kind != "credit_note" else None, reference, json.dumps(biz),
                    json.dumps({k: client.get(k) for k in ("id", "name", "email", "address", "vat_id", "country")}),
                    self._now(), doc_id))

    def finalise(self, ref: Any, issue_date: Any = None) -> dict:
        doc = self.find(ref)
        if doc["status"] != "draft":
            raise DeskError(f"{self.label(doc)} is already final")
        with self.store.tx() as db:
            self._finalise(db, doc["id"], parse_date(issue_date, "date") if issue_date else None)
        return self.detail(self.find(f"#{doc['id']}"))

    def mark(self, ref: Any, status: str, *, date: Any = None, amount: Any = None, note: str = "") -> Tuple[dict, dict]:
        doc = self.find(ref)
        day = parse_date(date, "date") if date else self.today()
        events: Dict[str, Any] = {}
        if status == "final":
            if doc["status"] != "draft":
                raise DeskError(f"{self.label(doc)} is already final ({doc['number']})")
            out = self.finalise(f"#{doc['id']}", date)
            events["created"] = out
            return out, events
        if status == "sent":
            if doc["status"] == "draft":
                with self.store.tx() as db:
                    self._finalise(db, doc["id"], day)
                events["created"] = True
                doc = self.find(f"#{doc['id']}")
            if doc["status"] in ("cancelled",):
                raise DeskError(f"{self.label(doc)} is cancelled")
            self.store.run("UPDATE documents SET sent_date=?, status=CASE WHEN status='issued' THEN 'sent' "
                           "ELSE status END WHERE id=?", (_iso(day), doc["id"]))
        elif status == "paid":
            if doc["kind"] != "invoice":
                raise DeskError(f"only invoices are paid; {self.label(doc)} is a {KIND_NAMES[doc['kind']].lower()}")
            if doc["status"] == "draft":
                raise DeskError(f"{self.label(doc)} is a draft: make it final first (mark_invoice status final)")
            if doc["status"] == "cancelled":
                raise DeskError(f"{self.label(doc)} is cancelled: its credit note settles it")
            balance = dec(doc["gross"]) - self._paid(doc["id"])
            if balance <= 0:
                raise DeskError(f"{self.label(doc)} is already paid in full")
            try:
                value = round_money(dec(amount, "amount"), doc["currency"]) if amount not in (None, "") else balance
            except ValueError as e:
                raise DeskError(str(e)) from None
            if value <= 0:
                raise DeskError("a payment's amount must be more than zero")
            if value > balance:
                raise DeskError(f"{value} is more than the {balance} {doc['currency']} still due on {doc['number']}")
            with self.store.tx() as db:
                db.execute("INSERT INTO payments(doc_id, date, amount, note, created) VALUES (?,?,?,?,?)",
                           (doc["id"], _iso(day), str(value), note or "", self._now()))
                if value == balance:
                    db.execute("UPDATE documents SET status='paid', paid_date=? WHERE id=?", (_iso(day), doc["id"]))
                    events["paid"] = True
            events["payment"] = str(value)
        elif status == "accepted":
            if doc["kind"] != "quote":
                raise DeskError("only a quote can be accepted")
            if doc["status"] == "draft":
                with self.store.tx() as db:
                    self._finalise(db, doc["id"], day)
            self.store.run("UPDATE documents SET status='accepted' WHERE id=?", (doc["id"],))
        elif status == "cancelled":
            return self.cancel(doc, day, note)
        else:
            raise DeskError("status is one of final, sent, paid, accepted, cancelled")
        return self.detail(self.find(f"#{doc['id']}")), events

    def cancel(self, doc: dict, day: datetime.date, note: str = "") -> Tuple[dict, dict]:
        if doc["status"] == "cancelled":
            raise DeskError(f"{self.label(doc)} is already cancelled")
        if doc["kind"] == "credit_note":
            raise DeskError("a credit note cannot be cancelled: make a new invoice instead")
        if doc["status"] == "draft" or doc["kind"] == "quote":
            self.store.run("UPDATE documents SET status='cancelled', cancelled_date=? WHERE id=?", (_iso(day), doc["id"]))
            return self.detail(self.find(f"#{doc['id']}")), {}
        lines = self.lines(doc["id"])
        with self.store.tx() as db:
            cur = db.execute(
                "INSERT INTO documents(kind, status, client_id, currency, language, vat_mode, rounding, due_days, "
                "notes, ref_id, net, vat, gross, created) VALUES ('credit_note','draft',?,?,?,?,?,0,?,?,?,?,?,?)",
                (doc["client_id"], doc["currency"], doc["language"], doc["vat_mode"], doc["rounding"], note or "",
                 doc["id"], str(-dec(doc["net"])), str(-dec(doc["vat"])), str(-dec(doc["gross"])), self._now()))
            credit_id = cur.lastrowid
            db.executemany("INSERT INTO lines(doc_id, pos, description, qty, unit, price, discount, vat_rate) "
                           "VALUES (?,?,?,?,?,?,?,?)",
                           [(credit_id, i, ln.description, str(-ln.qty), ln.unit, str(ln.price), str(ln.discount),
                             str(ln.vat_rate)) for i, ln in enumerate(lines)])
            self._finalise(db, credit_id, max(day, parse_date(doc["issue_date"])))
            db.execute("UPDATE documents SET status='cancelled', cancelled_date=? WHERE id=?", (_iso(day), doc["id"]))
        credit = self.detail(self.find(f"#{credit_id}"))
        return self.detail(self.find(f"#{doc['id']}")), {"credit_note": credit}

    def list(self, status: str = "all", kind: str = "all", client: Any = None, limit: int = 50,
             offset: int = 0) -> Tuple[List[dict], int]:
        where, params = ["1=1"], []
        if kind != "all":
            where.append("kind=?")
            params.append(kind)
        if client not in (None, ""):
            row = self.find_client(client)
            if row is None:
                raise DeskError(f"there is no client '{client}'")
            where.append("client_id=?")
            params.append(row["id"])
        if status == "draft":
            where.append("status='draft'")
        elif status in ("open", "overdue"):
            where.append("kind='invoice' AND status IN ('issued','sent')")
        elif status == "sent":
            where.append("status='sent'")
        elif status == "paid":
            where.append("status='paid'")
        elif status == "cancelled":
            where.append("status='cancelled'")
        docs = self._docs(" AND ".join(where) + " ORDER BY COALESCE(issue_date, substr(created,1,10)) DESC, id DESC",
                          params)
        today = self.today()
        out = []
        for doc in docs:
            state = self.state(doc, today)
            if status == "overdue" and state != "overdue":
                continue
            if status == "sent" and state == "overdue":
                continue
            paid = self._paid(doc["id"])
            client_data = json.loads(doc["client"]) if doc["client"] else self._client_row(doc["client_id"])
            out.append({"id": doc["id"], "number": doc["number"], "label": self.label(doc), "kind": doc["kind"],
                        "state": state, "client": client_data.get("name", ""), "issue_date": doc["issue_date"],
                        "due_date": doc["due_date"], "currency": doc["currency"], "net": doc["net"],
                        "gross": doc["gross"], "paid": str(paid),
                        "balance": str(dec(doc["gross"]) - paid) if doc["kind"] == "invoice" and state not in
                        ("draft", "cancelled") else "0"})
        return out[offset:offset + limit], len(out)

    def summary(self) -> dict:
        today = self.today()
        open_by: Dict[str, Decimal] = {}
        overdue_by: Dict[str, Decimal] = {}
        counts = {"open": 0, "overdue": 0, "draft": 0}
        for doc in self._docs("kind='invoice' AND status IN ('issued','sent')"):
            balance = dec(doc["gross"]) - self._paid(doc["id"])
            if balance <= 0:
                continue
            open_by[doc["currency"]] = open_by.get(doc["currency"], ZERO) + balance
            counts["open"] += 1
            if self.state(doc, today) == "overdue":
                overdue_by[doc["currency"]] = overdue_by.get(doc["currency"], ZERO) + balance
                counts["overdue"] += 1
        counts["draft"] = self.store.value("SELECT COUNT(*) FROM documents WHERE status='draft'", (), 0)
        year = f"{today.year:04d}"
        paid_by: Dict[str, Decimal] = {}
        for row in self.store.rows("SELECT p.amount, d.currency FROM payments p JOIN documents d ON d.id=p.doc_id "
                                   "WHERE substr(p.date,1,4)=?", (year,)):
            paid_by[row["currency"]] = paid_by.get(row["currency"], ZERO) + dec(row["amount"])
        return {"open": {k: str(v) for k, v in open_by.items()}, "overdue": {k: str(v) for k, v in overdue_by.items()},
                "paid_this_year": {k: str(v) for k, v in paid_by.items()}, "counts": counts,
                "setup": self.is_setup(), "currency": self.business()["currency"], "year": today.year}

    def receivables(self, as_of: Optional[datetime.date] = None, client: Any = None) -> dict:
        day = as_of or self.today()
        where, params = "kind='invoice' AND status IN ('issued','sent','paid') AND issue_date<=?", [_iso(day)]
        if client not in (None, ""):
            row = self.find_client(client)
            if row is None:
                raise DeskError(f"there is no client '{client}'")
            where += " AND client_id=?"
            params.append(row["id"])
        per_client: Dict[Tuple[str, str], Dict[str, Decimal]] = {}
        totals: Dict[str, Dict[str, Decimal]] = {}
        items = []
        for doc in self._docs(where, params):
            paid = sum((dec(r["amount"]) for r in self.store.rows(
                "SELECT amount FROM payments WHERE doc_id=? AND date<=?", (doc["id"], _iso(day)))), ZERO)
            balance = dec(doc["gross"]) - paid
            if balance <= 0:
                continue
            late = (day - parse_date(doc["due_date"])).days
            bucket = bucket_for(late)
            name = json.loads(doc["client"]).get("name", "") if doc["client"] else ""
            key = (name, doc["currency"])
            per_client.setdefault(key, {b: ZERO for b in BUCKETS})[bucket] += balance
            totals.setdefault(doc["currency"], {b: ZERO for b in BUCKETS})[bucket] += balance
            items.append({"number": doc["number"], "client": name, "due_date": doc["due_date"], "days_late": max(0, late),
                          "bucket": bucket, "balance": str(balance), "currency": doc["currency"]})
        items.sort(key=lambda r: (-r["days_late"], r["number"]))
        clients = [{"client": k[0], "currency": k[1], **{b: str(v) for b, v in vals.items()},
                    "total": str(sum(vals.values(), ZERO))} for k, vals in sorted(per_client.items())]
        return {"as_of": _iso(day), "items": items, "clients": clients,
                "totals": {c: {**{b: str(v) for b, v in vals.items()}, "total": str(sum(vals.values(), ZERO))}
                           for c, vals in totals.items()}}

    def revenue(self, start: datetime.date, end: datetime.date) -> List[dict]:
        rows = []
        for doc in self._docs("kind IN ('invoice','credit_note') AND status!='draft' AND issue_date>=? AND issue_date<=? "
                              "ORDER BY issue_date, number", (_iso(start), _iso(end))):
            totals = self.totals(doc)
            client = json.loads(doc["client"]) if doc["client"] else {}
            rows.append({"number": doc["number"], "kind": doc["kind"], "issue_date": doc["issue_date"],
                         "month": doc["issue_date"][:7], "client": client.get("name", ""),
                         "client_vat_id": client.get("vat_id", ""), "currency": doc["currency"],
                         "vat_mode": doc["vat_mode"], "status": doc["status"], "totals": totals,
                         "ref_number": self._number_of(doc["ref_id"])})
        return rows

    def due_for_overdue_notice(self, today: Optional[datetime.date] = None) -> List[dict]:
        day = today or self.today()
        out = []
        for doc in self._docs("kind='invoice' AND status IN ('issued','sent') AND due_date<? AND overdue_told IS NULL",
                              (_iso(day),)):
            balance = dec(doc["gross"]) - self._paid(doc["id"])
            if balance <= 0:
                continue
            self.store.run("UPDATE documents SET overdue_told=? WHERE id=?", (_iso(day), doc["id"]))
            doc["balance"] = str(balance)
            doc["days_late"] = (day - parse_date(doc["due_date"])).days
            out.append(doc)
        return out

    def set_pdf(self, doc_id: int, path: str) -> None:
        self.store.run("UPDATE documents SET pdf=? WHERE id=?", (path, doc_id))

    def export(self) -> dict:
        def table(name: str) -> List[dict]:
            return [dict(r) for r in self.store.rows(f"SELECT * FROM {name} ORDER BY 1")]
        docs = table("documents")
        for doc in docs:
            for key in ("business", "client"):
                if doc.get(key):
                    doc[key] = json.loads(doc[key])
        return {"format": "invoice-desk-backup", "version": 1, "exported": self._now(), "business": self.business(),
                "clients": table("clients"), "documents": docs, "lines": table("lines"),
                "payments": table("payments"), "counters": table("counters")}


def bucket_for(days_late: int) -> str:
    if days_late < 0:
        return "not_due"
    if days_late <= 30:
        return "0-30"
    if days_late <= 60:
        return "31-60"
    if days_late <= 90:
        return "61-90"
    return "90+"
