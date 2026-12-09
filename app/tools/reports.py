"""get_receivables, get_revenue_report and export_data: what is owed, what was earned, and a full backup."""

from kit import Result, obj, string
from kit.text import table

from ..desk import BUCKETS, parse_date
from ..office import period
from .common import OfficeTool, amount, desk_errors


class GetReceivables(OfficeTool):
    name = "get_receivables"
    description = ("Show who owes what on a day: unpaid invoice balances in aging buckets by days past due "
                   "(not due, 0-30, 31-60, 61-90, 90+), per client and in total, and the most overdue invoices. "
                   "Use it to chase payments.")
    input_schema = obj({
        "as_of": string("The day to age on, YYYY-MM-DD; default today."),
        "client": string("Only this client (name or id)."),
    })
    read_only = True

    def run(self, args, ctx):
        with desk_errors():
            day = parse_date(args["as_of"], "as_of") if args.get("as_of") else None
            got = self.desk.receivables(day, args.get("client"))
        if not got["items"]:
            return f"Nothing is owed as of {got['as_of']}."
        cols = ["client", "currency", *BUCKETS, "total"]
        clients = [{**r, **{b: amount(r[b], r["currency"]) if r[b] != "0" else "-" for b in BUCKETS + ("total",)}}
                   for r in got["clients"]]
        totals = [{"currency": c, **{b: amount(v[b], c) for b in BUCKETS + ("total",)}} for c, v in got["totals"].items()]
        late = [i for i in got["items"] if i["days_late"] > 0][:10]
        text = [f"Receivables as of {got['as_of']}: {len(got['items'])} unpaid invoice(s).",
                table(clients, cols), "Totals:", table(totals, ["currency", *BUCKETS, "total"])]
        if late:
            text += ["Most overdue:", table([{**i, "balance": amount(i["balance"], i["currency"])} for i in late],
                                            ["number", "client", "due_date", "days_late", "balance"]),
                     "Next: mark_invoice <number> status paid when money arrives."]
        return Result("\n".join(text), data=got)


class GetRevenueReport(OfficeTool):
    name = "get_revenue_report"
    description = ("Report invoiced revenue for a period (credit notes subtract) by month, client or VAT rate, with "
                   "net, VAT and gross per currency. For CSV files for the accountant, call export_data with "
                   "what=revenue_csv.")
    input_schema = obj({
        "from": string("First day, YYYY-MM-DD; default 1 January this year."),
        "to": string("Last day, YYYY-MM-DD; default today (or 31 December of from's year)."),
        "group_by": string("month, client or vat_rate.", enum=["month", "client", "vat_rate"], default="month"),
    })
    read_only = True

    def run(self, args, ctx):
        with desk_errors():
            start, end = period(args.get("from"), args.get("to"), self.desk.today())
        report = self.office.revenue(start, end, args["group_by"])
        if not report["docs"]:
            return f"No final invoices from {start} to {end}."
        rows = [{**r, "net": amount(r["net"], r["currency"]), "vat": amount(r["vat"], r["currency"]),
                 "gross": amount(r["gross"], r["currency"])} for r in report["rows"]]
        totals = [{"currency": c, "net": amount(t["net"], c), "vat": amount(t["vat"], c), "gross": amount(t["gross"], c)}
                  for c, t in report["totals"].items()]
        text = [f"Revenue {start} to {end} by {args['group_by'].replace('_', ' ')} ({len(report['docs'])} documents).",
                table(rows, [("group", args["group_by"]), "currency", "documents", "net", "vat", "gross"]),
                "Totals:", table(totals, ["currency", "net", "vat", "gross"])]
        return Result("\n".join(text), data={"rows": report["rows"], "totals": report["totals"]})


class ExportData(OfficeTool):
    name = "export_data"
    description = ("Write files to the work folder and give back their paths: what=backup (default) is a JSON backup "
                   "of everything (business profile, clients, invoices, quotes, credit notes, lines, payments, number "
                   "counters); what=revenue_csv is the accountant's CSVs for a period (every document by VAT rate, and "
                   "the summary).")
    input_schema = obj({
        "what": string("backup or revenue_csv.", enum=["backup", "revenue_csv"], default="backup"),
        "from": string("For revenue_csv: first day, YYYY-MM-DD; default 1 January this year."),
        "to": string("For revenue_csv: last day, YYYY-MM-DD; default today."),
        "group_by": string("For revenue_csv: month, client or vat_rate.", enum=["month", "client", "vat_rate"],
                           default="month"),
    })

    def run(self, args, ctx):
        if args["what"] == "revenue_csv":
            with desk_errors():
                start, end = period(args.get("from"), args.get("to"), self.desk.today())
            report = self.office.revenue(start, end, args["group_by"])
            if not report["docs"]:
                return f"No final invoices from {start} to {end}, so no CSV was written."
            files = self.office.revenue_csv(report, start, end, args["group_by"])
            return Result(f"Revenue CSVs for {start} to {end} ({len(report['docs'])} documents):\n" + "\n".join(files),
                          data={"files": files}, files=files)
        path, data = self.office.export()
        return Result(f"Backup written: {path}\n{len(data['clients'])} clients, {len(data['documents'])} documents, "
                      f"{len(data['payments'])} payments.", data={"path": path}, files=[path])
