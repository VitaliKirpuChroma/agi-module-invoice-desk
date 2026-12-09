"""The office: what tools and the page share on top of the desk: PDFs written to the work folder, previews of unsaved drafts, the events the AGI hears (created, paid, overdue), revenue CSVs and the daily overdue watch."""

import csv
import datetime
import json
import re
import threading
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .calc import VAT_MODES, Line, compute
from .desk import KIND_NAMES, Desk, DeskError, parse_date
from .money import ZERO, dec, fixed
from .render_html import render_html
from .render_pdf import render_pdf
from .view import build_view


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]+", "-", text).strip(" .-") or "document"


class Office:
    def __init__(self, desk: Desk, agi, setting: Callable[[str, str], str], out_dir: Callable[..., Path],
                 log: Callable[[str], None] = print):
        self.desk = desk
        self.agi = agi
        self.setting = setting
        self.out_dir = out_dir
        self.log = log
        self._watch: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def business_of(self, detail: dict) -> dict:
        if detail.get("business"):
            return json.loads(detail["business"]) if isinstance(detail["business"], str) else detail["business"]
        return self.desk.business()

    def view(self, detail: dict) -> dict:
        return build_view(detail, self.business_of(detail), self.setting("accent_color", "#1f5fbf"), self.desk.today())

    def pdf_bytes(self, detail: dict) -> Tuple[bytes, str]:
        return render_pdf(self.view(detail), self.setting("font_path", ""),
                          "D:" + datetime.datetime.now().strftime("%Y%m%d%H%M%S"))

    def file_name(self, detail: dict) -> str:
        name = KIND_NAMES[detail["kind"]]
        return safe_name(f"{name} {detail['number'] or 'draft ' + str(detail['id'])}") + ".pdf"

    def write_pdf(self, detail: dict) -> Tuple[str, str]:
        data, note = self.pdf_bytes(detail)
        folder = self.out_dir("invoices") if detail.get("number") else self.out_dir("drafts")
        path = folder / self.file_name(detail)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        self.desk.set_pdf(detail["id"], str(path))
        return str(path), note

    def created(self, detail: dict) -> None:
        kind = KIND_NAMES[detail["kind"]]
        cur = detail["currency"]
        text = f"{kind} {detail['number']} for {detail['client_name']}: {fixed(dec(detail['totals']['gross']), cur)} {cur}"
        if detail.get("due_date") and detail["kind"] == "invoice":
            text += f", due {detail['due_date']}"
        self.agi.event("invoice_created", text, key=detail["number"], name=detail["client_name"])

    def create(self, **args) -> Tuple[dict, List[str], str]:
        detail, said = self.desk.create(**args)
        path, note = self.write_pdf(detail)
        if note:
            said.append("Font: " + note)
        if detail["status"] != "draft":
            self.created(detail)
        detail["pdf"] = path
        return detail, said, path

    def mark(self, ref: Any, status: str, **kw) -> Tuple[dict, dict]:
        detail, events = self.desk.mark(ref, status, **kw)
        if events.get("created"):
            detail["pdf"], _ = self.write_pdf(detail)
            self.created(detail)
        if events.get("paid"):
            cur = detail["currency"]
            self.agi.event("invoice_paid", f"Invoice {detail['number']} from {detail['client_name']} is paid: "
                           f"{fixed(dec(detail['totals']['gross']), cur)} {cur}", key=detail["number"],
                           name=detail["client_name"])
        credit = events.get("credit_note")
        if credit:
            credit["pdf"], _ = self.write_pdf(credit)
            self.created(credit)
        return detail, events

    def preview(self, data: dict) -> str:
        biz = self.desk.business()
        client = None
        if data.get("client"):
            try:
                client = self.desk.find_client(data["client"])
            except DeskError:
                client = None
        client = client or {"name": str(data.get("client") or "—")}
        kind = data.get("kind") if data.get("kind") in ("invoice", "quote") else "invoice"
        default_vat = dec(biz.get("vat_rate") or 0)
        lines = []
        for raw in data.get("items") or []:
            try:
                lines.append(Line.parse(raw, default_vat))
            except ValueError:
                continue
        currency = str(data.get("currency") or client.get("currency") or biz["currency"]).upper()[:3] or "EUR"
        vat_mode = data.get("vat_mode") or client.get("vat_mode") or "standard"
        vat_mode = vat_mode if vat_mode in VAT_MODES else "standard"
        rounding = self.setting("rounding", "line")
        totals = compute(lines, currency, rounding if rounding in ("line", "total") else "line", vat_mode)
        try:
            due_days = int(data.get("due_days")) if str(data.get("due_days") or "").strip() else None
        except ValueError:
            due_days = None
        if due_days is None:
            due_days = client.get("payment_days") if client.get("payment_days") is not None else biz.get("payment_days", 14)
        language = data.get("language") or client.get("language") or biz["language"]
        detail = {"id": 0, "kind": kind, "number": "", "status": "draft", "state": "draft", "currency": currency,
                  "language": language if language in ("en", "de", "fr", "es", "et") else "en",
                  "vat_mode": vat_mode, "issue_date": None, "due_days": due_days, "due_date": None,
                  "notes": data.get("notes") or "", "reference": "", "client_data": client,
                  "lines": [ln.as_dict() for ln in lines], "totals": totals.as_dict(), "paid": "0",
                  "balance": str(totals.gross)}
        return render_html(build_view(detail, biz, self.setting("accent_color", "#1f5fbf"), self.desk.today()))

    def html(self, detail: dict) -> str:
        return render_html(self.view(detail))

    def check_overdue(self, today: Optional[datetime.date] = None) -> List[dict]:
        found = self.desk.due_for_overdue_notice(today)
        for doc in found:
            name = json.loads(doc["client"]).get("name", "") if doc.get("client") else ""
            self.agi.event("invoice_overdue", f"Invoice {doc['number']} for {name} is {doc['days_late']} day{'' if doc['days_late'] == 1 else 's'} overdue: "
                           f"{fixed(dec(doc['balance']), doc['currency'])} {doc['currency']} still open "
                           f"(due {doc['due_date']})", key=doc["number"], name=name)
        return found

    def start_watch(self, every: float = 3600.0) -> None:
        if self._watch is not None:
            return

        def loop() -> None:
            last = None
            while not self._stop.is_set():
                today = self.desk.today()
                if today != last:
                    try:
                        self.check_overdue(today)
                        last = today
                    except Exception as e:
                        self.log(f"overdue check failed: {e}")
                self._stop.wait(every)
        self._watch = threading.Thread(target=loop, name="overdue-watch", daemon=True)
        self._watch.start()

    def stop_watch(self) -> None:
        self._stop.set()

    def revenue(self, start: datetime.date, end: datetime.date, group_by: str = "month") -> dict:
        docs = self.desk.revenue(start, end)
        groups: Dict[Tuple[str, str], Dict[str, Decimal]] = {}
        for doc in docs:
            t = doc["totals"]
            if group_by == "vat_rate":
                for g in t.groups:
                    key = (f"{g.rate.normalize():f}%", doc["currency"])
                    acc = groups.setdefault(key, {"net": ZERO, "vat": ZERO, "gross": ZERO, "count": ZERO})
                    acc["net"] += g.net
                    acc["vat"] += g.vat
                    acc["gross"] += g.gross
                    acc["count"] += 1
                continue
            name = doc["month"] if group_by == "month" else doc["client"]
            acc = groups.setdefault((name, doc["currency"]), {"net": ZERO, "vat": ZERO, "gross": ZERO, "count": ZERO})
            acc["net"] += t.net
            acc["vat"] += t.vat
            acc["gross"] += t.gross
            acc["count"] += 1
        rows = [{"group": k[0], "currency": k[1], "documents": int(v["count"]), "net": str(v["net"]),
                 "vat": str(v["vat"]), "gross": str(v["gross"])} for k, v in groups.items()]
        if group_by == "client":
            rows.sort(key=lambda r: (r["currency"], -Decimal(r["net"])))
        else:
            rows.sort(key=lambda r: (r["currency"], r["group"]))
        totals: Dict[str, Dict[str, Decimal]] = {}
        for doc in docs:
            acc = totals.setdefault(doc["currency"], {"net": ZERO, "vat": ZERO, "gross": ZERO})
            acc["net"] += doc["totals"].net
            acc["vat"] += doc["totals"].vat
            acc["gross"] += doc["totals"].gross
        return {"docs": docs, "rows": rows,
                "totals": {c: {k: str(v) for k, v in t.items()} for c, t in totals.items()}}

    def revenue_csv(self, report: dict, start: datetime.date, end: datetime.date, group_by: str) -> List[str]:
        folder = self.out_dir("reports")
        stem = f"revenue {start.isoformat()} to {end.isoformat()}"
        detail_path = folder / f"{stem} documents.csv"
        with open(detail_path, "w", newline="", encoding="utf-8-sig") as fh:
            out = csv.writer(fh)
            out.writerow(["number", "type", "date", "client", "client_vat_id", "currency", "vat_mode", "status",
                          "vat_rate", "net", "vat", "gross", "credits_invoice"])
            for doc in report["docs"]:
                for g in doc["totals"].groups:
                    out.writerow([doc["number"], doc["kind"], doc["issue_date"], doc["client"], doc["client_vat_id"],
                                  doc["currency"], doc["vat_mode"], doc["status"], f"{g.rate.normalize():f}",
                                  str(g.net), str(g.vat), str(g.gross), doc["ref_number"]])
        summary_path = folder / f"{stem} by {group_by}.csv"
        with open(summary_path, "w", newline="", encoding="utf-8-sig") as fh:
            out = csv.writer(fh)
            out.writerow([group_by, "currency", "documents", "net", "vat", "gross"])
            for row in report["rows"]:
                out.writerow([row["group"], row["currency"], row["documents"], row["net"], row["vat"], row["gross"]])
        return [str(detail_path), str(summary_path)]

    def export(self) -> Tuple[str, dict]:
        data = self.desk.export()
        path = self.out_dir("backups") / f"invoice-desk backup {datetime.datetime.now():%Y-%m-%d %H%M%S}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        return str(path), data


def period(start: Any, end: Any, today: datetime.date) -> Tuple[datetime.date, datetime.date]:
    first = parse_date(start, "from") if start else datetime.date(today.year, 1, 1)
    last = parse_date(end, "to") if end else datetime.date(first.year, 12, 31) if start else today
    if last < first:
        raise DeskError("'to' is before 'from'")
    return first, last
