"""create_invoice, list_invoices, get_invoice and mark_invoice: making documents and following them until they are paid or cancelled."""

from kit import Result, ToolError, array, boolean, integer, mapping, number, obj, string
from kit.text import more, table

from .. import iban as bank
from ..desk import FILTERS, KIND_NAMES
from ..labels import LANGUAGES
from ..calc import VAT_MODES
from .common import OfficeTool, amount, desk_errors, state_word

ITEM = mapping("One line of the invoice.", {
    "description": string("What was delivered."),
    "qty": number("Quantity; default 1."),
    "unit": string("Unit, like h, pcs, day."),
    "price": number("Unit price before VAT (net)."),
    "discount": number("Discount in percent, 0-100."),
    "vat_rate": number("VAT rate in percent; default from the business profile."),
}, required=["description", "price"])


def summary_text(d: dict, path: str = "") -> str:
    cur = d["currency"]
    t = d["totals"]
    kind = KIND_NAMES[d["kind"]]
    lines = [f"{kind} {d['label']} for {d['client_name']} ({state_word(d)})."]
    facts = [{"what": "net", "value": amount(t["net"], cur)}]
    for g in t["vat_groups"]:
        facts.append({"what": f"VAT {g['rate']}%", "value": amount(g["vat"], cur)})
    facts.append({"what": "total", "value": amount(t["gross"], cur)})
    if d["kind"] == "invoice" and d["status"] not in ("draft", "cancelled"):
        facts.append({"what": "paid", "value": amount(d["paid"], cur)})
        facts.append({"what": "balance", "value": amount(d["balance"], cur)})
    if d.get("issue_date"):
        facts.append({"what": "date", "value": d["issue_date"]})
    if d.get("due_date"):
        facts.append({"what": "valid until" if d["kind"] == "quote" else "due", "value": d["due_date"]})
    if d.get("reference"):
        facts.append({"what": "reference", "value": bank.format_rf(d["reference"])})
    if d["vat_mode"] != "standard":
        facts.append({"what": "VAT mode", "value": d["vat_mode"]})
    if d.get("ref_number"):
        facts.append({"what": "credits invoice", "value": d["ref_number"]})
    if d.get("credit_notes"):
        facts.append({"what": "credit notes", "value": ", ".join(d["credit_notes"])})
    lines.append(table(facts, ["what", "value"]))
    if path or d.get("pdf"):
        lines.append(f"PDF: {path or d['pdf']}")
    return "\n".join(lines)


class CreateInvoice(OfficeTool):
    name = "create_invoice"
    description = ("Make an invoice (or a quote with kind=quote) from a client and items; it is final at once with "
                   "the next gap-free number and a PDF unless draft=true. An unknown client name is added. "
                   "Gives back the number, totals with VAT by rate, and the PDF path.")
    input_schema = obj({
        "client": string("The client's name or id (not needed with from_quote or draft_id)."),
        "items": array("The lines: description, qty, unit, price (net), discount %, vat_rate %.", ITEM, min_items=1),
        "kind": string("invoice or quote.", enum=["invoice", "quote"], default="invoice"),
        "draft": boolean("Keep it as an unnumbered draft to finish later.", default=False),
        "due_days": integer("Days until due (a quote: valid for); default from client or business.",
                            minimum=0, maximum=365),
        "notes": string("A note printed on it, like a project name or PO number."),
        "issue_date": string("Issue date YYYY-MM-DD; default today."),
        "currency": string("3-letter currency; default from client or business."),
        "language": string("Language of the document.", enum=LANGUAGES),
        "vat_mode": string("standard, reverse_charge or exempt; default from the client.", enum=VAT_MODES),
        "from_quote": string("A quote's number to turn into this invoice (copies its items when none are given)."),
        "draft_id": integer("A draft's id to replace and, unless draft=true, finalise.", minimum=1),
    })

    def run(self, args, ctx):
        if not args.get("items") and not args.get("from_quote") and not args.get("draft_id"):
            raise ToolError("give items (each with description and price), or from_quote, or draft_id")
        if not args.get("client") and not args.get("from_quote") and not args.get("draft_id"):
            raise ToolError("say who it is for: client (a name or id)")
        with desk_errors():
            detail, said, path = self.office.create(
                kind=args["kind"], client=args.get("client"), items=args.get("items") or [], due_days=args.get("due_days"),
                notes=args.get("notes", ""), draft=args["draft"], currency=args.get("currency", ""),
                language=args.get("language", ""), vat_mode=args.get("vat_mode", ""),
                issue_date=args.get("issue_date"), from_quote=args.get("from_quote", ""),
                draft_id=args.get("draft_id"))
        text = [summary_text(detail, path)] + said
        if detail["status"] == "draft":
            text.append(f"Next: create_invoice with draft_id {detail['id']} and client to change it, or mark_invoice "
                        f"invoice \"#{detail['id']}\" status final to number it.")
        elif detail["kind"] == "invoice":
            text.append(f"Next: mark_invoice {detail['number']} status sent once it is sent, paid when the money comes.")
        return Result("\n".join(text), data=detail, files=[path])


class ListInvoices(OfficeTool):
    name = "list_invoices"
    description = ("List invoices, quotes and credit notes newest first, with status, totals and balance; filter by "
                   "status (draft, open, sent, paid, overdue, cancelled), kind or client.")
    input_schema = obj({
        "status": string("Which ones: all, draft, open (unpaid), sent, paid, overdue, cancelled.", enum=FILTERS,
                         default="all"),
        "kind": string("invoice, quote, credit_note or all.", enum=["all", "invoice", "quote", "credit_note"],
                       default="all"),
        "client": string("Only this client's (name or id)."),
        "limit": integer("How many to show.", minimum=1, maximum=200, default=30),
        "offset": integer("How many to skip, for the next page.", minimum=0, default=0),
    })
    read_only = True

    def run(self, args, ctx):
        with desk_errors():
            rows, total = self.desk.list(args["status"], args["kind"], args.get("client"), args["limit"], args["offset"])
        if not rows:
            if args["status"] == "all" and args["kind"] == "all" and not args.get("client"):
                return "No invoices yet. create_invoice makes one."
            return "None match."
        shown = [{"number": r["label"], "kind": r["kind"].replace("_", " "), "client": r["client"],
                  "date": r["issue_date"] or "", "due": r["due_date"] or "",
                  "total": amount(r["gross"], r["currency"]), "balance": amount(r["balance"], r["currency"]),
                  "status": state_word(r)} for r in rows]
        return Result("\n".join(x for x in [
            f"{total} document{'s' if total != 1 else ''}.",
            table(shown, ["number", "kind", "client", "date", "due", "total", "balance", "status"]),
            more(len(rows), total, args["offset"], "documents")] if x), data={"documents": rows, "total": total})


class GetInvoice(OfficeTool):
    name = "get_invoice"
    description = ("Show one invoice, quote or credit note by number (or #id for a draft): lines, VAT by rate, "
                   "payments, balance, status and its PDF path; pdf=true writes the PDF again.")
    input_schema = obj({
        "invoice": string("Its number, like 2026-0007, or #id for a draft."),
        "pdf": boolean("Write its PDF again (also for drafts) and give the path.", default=False),
    }, required=["invoice"])
    read_only = True

    def run(self, args, ctx):
        with desk_errors():
            d = self.desk.detail(self.desk.find(args["invoice"]))
        path = ""
        files = []
        if args["pdf"] or not d.get("pdf"):
            path, _ = self.office.write_pdf(d)
            files.append(path)
        cur = d["currency"]
        lines = [{"#": i + 1, "description": ln["description"], "qty": f"{ln['qty']} {ln['unit']}".strip(),
                  "price": ln["price"], "disc": f"{ln['discount']}%" if ln["discount"] not in ("0", "0.0") else "",
                  "vat": f"{ln['vat_rate']}%", "net": amount(net, cur)}
                 for i, (ln, net) in enumerate(zip(d["lines"], d["totals"]["lines"]))]
        text = [summary_text(d, path), table(lines, ["#", "description", "qty", "price", "disc", "vat", "net"])]
        if d["payments"]:
            text.append("Payments:\n" + table([{"date": p["date"], "amount": amount(p["amount"], cur), "note": p["note"]}
                                               for p in d["payments"]], ["date", "amount", "note"]))
        if d.get("notes"):
            text.append(f"Notes: {d['notes']}")
        return Result("\n".join(text), data=d, files=files)


class MarkInvoice(OfficeTool):
    name = "mark_invoice"
    description = ("Change a document's status: final (number a draft), sent, paid (records a payment; give amount "
                   "for a partial one), accepted (a quote) or cancelled (a final invoice gets a credit note; nothing "
                   "is deleted). Gives back the new status and balance.")
    input_schema = obj({
        "invoice": string("Its number, like 2026-0007, or #id for a draft."),
        "status": string("final, sent, paid, accepted or cancelled.",
                         enum=["final", "sent", "paid", "accepted", "cancelled"]),
        "date": string("When it happened, YYYY-MM-DD; default today."),
        "amount": number("For paid: the amount received; default the whole balance.", minimum=0),
        "note": string("For paid: a note such as the bank reference; for cancelled: the reason, printed on the credit note."),
    }, required=["invoice", "status"])

    def run(self, args, ctx):
        with desk_errors():
            d, events = self.office.mark(args["invoice"], args["status"], date=args.get("date"),
                                         amount=args.get("amount"), note=args.get("note", ""))
        cur = d["currency"]
        files = []
        head = {"final": f"{d['label']} is final.", "sent": f"{d['label']} is marked sent.",
                "accepted": f"Quote {d['label']} is accepted.", "cancelled": f"{d['label']} is cancelled."}.get(
            args["status"], "")
        if args["status"] == "paid":
            head = (f"Recorded {amount(events['payment'], cur)} on {d['label']}: "
                    + ("paid in full." if events.get("paid") else f"{amount(d['balance'], cur)} still open."))
        text = [head, summary_text(d)]
        credit = events.get("credit_note")
        if credit:
            files.append(credit["pdf"])
            text.append(f"Credit note {credit['number']} cancels it: {amount(credit['totals']['gross'], cur)}, "
                        f"PDF: {credit['pdf']}")
            if float(d["paid"]) > 0:
                text.append(f"{amount(d['paid'], cur)} was already paid on it: refund it or keep it as credit.")
        if args["status"] == "accepted":
            text.append(f"Next: create_invoice with from_quote \"{d['number']}\" and client \"{d['client_name']}\".")
        return Result("\n".join(text), data=d, files=files)
