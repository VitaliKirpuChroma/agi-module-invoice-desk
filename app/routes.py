"""The page's JSON routes: summary, invoices (list, detail with preview HTML, create, mark, PDF download), live preview of an unsaved draft, clients, the business profile and logo upload, receivables and revenue."""

from functools import wraps
from pathlib import Path

from kit import HttpError, Request, Response

from .desk import DeskError, parse_date
from .office import Office, period


def _guard(fn):
    @wraps(fn)
    def run(req: Request):
        try:
            return fn(req)
        except DeskError as e:
            raise HttpError(400, str(e)) from None
    return run


def _body(req: Request) -> dict:
    data = req.json()
    if not isinstance(data, dict):
        raise HttpError(400, "send a JSON object")
    return data


def install(app, office: Office) -> None:
    desk = office.desk

    def doc(req: Request) -> dict:
        try:
            return desk.detail(desk.find(f"#{int(req.params['id'])}"))
        except (ValueError, DeskError):
            raise HttpError(404, "no such document") from None

    @_guard
    def summary(req: Request):
        return desk.summary()

    @_guard
    def invoices(req: Request):
        rows, total = desk.list(req.arg("status") or "all", req.arg("kind") or "all", req.arg("client") or None,
                                req.int_arg("limit", 100, 1, 500), req.int_arg("offset", 0, 0))
        return {"documents": rows, "total": total}

    @_guard
    def invoice(req: Request):
        d = doc(req)
        d["html"] = office.html(d)
        d.pop("business", None)
        return d

    @_guard
    def pdf(req: Request):
        d = doc(req)
        stored = Path(d["pdf"]) if d.get("pdf") and d.get("number") else None
        if stored is not None and stored.is_file():
            data = stored.read_bytes()
        else:
            data, _ = office.pdf_bytes(d)
        return Response.data(data, "application/pdf", office.file_name(d))

    @_guard
    def create(req: Request):
        data = _body(req)
        detail, said, path = office.create(
            kind=data.get("kind") or "invoice", client=data.get("client"), items=data.get("items") or [],
            due_days=data.get("due_days"), notes=data.get("notes") or "", draft=bool(data.get("draft")),
            currency=data.get("currency") or "", language=data.get("language") or "",
            vat_mode=data.get("vat_mode") or "", issue_date=data.get("issue_date") or None,
            draft_id=data.get("draft_id") or None)
        detail.pop("business", None)
        return {"document": detail, "said": said, "pdf": path}

    @_guard
    def mark(req: Request):
        data = _body(req)
        detail, events = office.mark(f"#{int(req.params['id'])}", str(data.get("status") or ""),
                                     date=data.get("date") or None, amount=data.get("amount") or None,
                                     note=data.get("note") or "")
        credit = events.get("credit_note")
        detail.pop("business", None)
        return {"document": detail, "credit_note": credit["number"] if credit else ""}

    @_guard
    def preview(req: Request):
        return {"html": office.preview(_body(req))}

    @_guard
    def clients(req: Request):
        rows, total = desk.list_clients(req.arg("query"), req.int_arg("limit", 200, 1, 500), req.int_arg("offset", 0, 0))
        return {"clients": rows, "total": total}

    @_guard
    def save_client(req: Request):
        data = _body(req)
        client_id = data.pop("id", None)
        client, added = desk.save_client(data, int(client_id) if client_id else None)
        return {"client": client, "added": added}

    @_guard
    def business(req: Request):
        return desk.business()

    @_guard
    def save_business(req: Request):
        data = _body(req)
        data.pop("logo", None)
        return desk.save_business(data)

    @_guard
    def logo(req: Request):
        if not req.body:
            raise HttpError(400, "send the logo's bytes")
        if len(req.body) > 8 << 20:
            raise HttpError(400, "the logo is larger than 8 MB")
        path = desk.save_logo_bytes(req.body)
        return desk.save_business({"logo": path})

    @_guard
    def drop_logo(req: Request):
        return desk.save_business({"logo": ""})

    @_guard
    def receivables(req: Request):
        day = parse_date(req.arg("as_of")) if req.arg("as_of") else None
        return desk.receivables(day, req.arg("client") or None)

    @_guard
    def revenue(req: Request):
        start, end = period(req.arg("from"), req.arg("to"), desk.today())
        group = req.arg("group_by") or "month"
        if group not in ("month", "client", "vat_rate"):
            raise HttpError(400, "group_by is month, client or vat_rate")
        report = office.revenue(start, end, group)
        files = office.revenue_csv(report, start, end, group) if req.arg("csv") == "1" else []
        return {"from": start.isoformat(), "to": end.isoformat(), "rows": report["rows"], "totals": report["totals"],
                "count": len(report["docs"]), "files": files}

    app.route("GET", "api/summary", summary)
    app.route("GET", "api/invoices", invoices)
    app.route("POST", "api/invoices", create)
    app.route("GET", "api/invoices/{id}", invoice)
    app.route("GET", "api/invoices/{id}/pdf", pdf)
    app.route("POST", "api/invoices/{id}/mark", mark)
    app.route("POST", "api/preview", preview)
    app.route("GET", "api/clients", clients)
    app.route("POST", "api/clients", save_client)
    app.route("GET", "api/business", business)
    app.route("POST", "api/business", save_business)
    app.route("POST", "api/logo", logo)
    app.route("POST", "api/logo/remove", drop_logo)
    app.route("GET", "api/receivables", receivables)
    app.route("GET", "api/revenue", revenue)
