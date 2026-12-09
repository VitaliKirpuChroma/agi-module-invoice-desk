"""setup_business, save_client and list_clients: who sends the invoices and who gets them."""

from kit import Result, integer, obj, string
from kit.text import more, table

from .. import iban as bank
from ..calc import VAT_MODES
from ..labels import LANGUAGES
from .common import OfficeTool, amounts, desk_errors


class SetupBusiness(OfficeTool):
    name = "setup_business"
    description = ("Set or change your business details printed on every invoice: name, address, VAT id, IBAN/BIC "
                   "(checked; euro invoices then get a GiroCode), logo, terms, currency, language, default VAT rate. "
                   "Only the fields given change; with none it shows the current profile.")
    input_schema = obj({
        "name": string("Business name as it appears on invoices."),
        "address": string("Postal address; use new lines between lines."),
        "email": string("Billing email shown on invoices."),
        "phone": string("Phone number shown in the footer."),
        "website": string("Website shown in the footer."),
        "vat_id": string("Your VAT identification number, like EE100000001."),
        "reg_no": string("Company registration number, shown in the footer."),
        "iban": string("Bank account IBAN for payments; validated with its check digits."),
        "bic": string("Bank BIC/SWIFT code, 8 or 11 characters."),
        "bank": string("Bank name shown with the payment details."),
        "logo": string("Full path to a PNG or JPEG logo on this PC; empty text removes it."),
        "terms": string("Payment terms line printed on invoices, like 'Payable within 14 days'."),
        "footer": string("Extra footer text, like a court registry line."),
        "currency": string("Default currency, a 3-letter code like EUR."),
        "language": string("Default invoice language.", enum=LANGUAGES),
        "payment_days": integer("Default days until an invoice is due.", minimum=0, maximum=365),
        "vat_rate": string("Default VAT rate in percent for items that give none, like 24."),
    })
    idempotent = True

    def run(self, args, ctx):
        with desk_errors():
            biz = self.desk.save_business(args) if args else self.desk.business()
        if not biz.get("name"):
            return "No business profile yet. Call setup_business with at least name, address and iban."
        rows = [{"field": k, "value": v} for k, v in biz.items() if v not in ("", None)]
        if biz.get("iban"):
            for r in rows:
                if r["field"] == "iban":
                    r["value"] = bank.format_iban(biz["iban"])
        head = "Business profile saved." if args else "Business profile."
        tips = []
        if not biz.get("iban"):
            tips.append("Add iban so invoices carry payment details (and a GiroCode for euro invoices).")
        if not biz.get("address"):
            tips.append("Add address: most countries require it on invoices.")
        return Result("\n".join([head, table(rows, ["field", "value"])] + tips), data=biz)


class SaveClient(OfficeTool):
    name = "save_client"
    description = ("Add a client or update one (matched by id, else by name): address, VAT id, email, its own "
                   "currency, language, payment days and VAT mode (reverse_charge for EU business clients abroad). "
                   "Gives back the client's id.")
    input_schema = obj({
        "name": string("The client's name (company or person)."),
        "id": integer("The client's id to update one; leave out to add or match by name.", minimum=1),
        "email": string("Billing email."),
        "address": string("Postal address; new lines between lines."),
        "vat_id": string("The client's VAT id, printed on the invoice."),
        "country": string("Two-letter country code, like DE."),
        "currency": string("Currency for this client's invoices, like USD."),
        "language": string("Invoice language for this client.", enum=LANGUAGES),
        "vat_mode": string("How VAT applies: standard, reverse_charge (B2B in another EU country) or exempt.",
                           enum=VAT_MODES),
        "payment_days": integer("Days until this client's invoices are due.", minimum=0, maximum=365),
        "notes": string("Private notes about the client (not printed)."),
    })
    idempotent = True

    def run(self, args, ctx):
        client_id = args.pop("id", None)
        with desk_errors():
            client, added = self.desk.save_client(args, client_id)
        fields = [{"field": k, "value": client[k]} for k in ("name", "email", "address", "vat_id", "country",
                                                               "currency", "language", "vat_mode", "payment_days")
                  if client.get(k) not in ("", None)]
        head = f"{'Added' if added else 'Updated'} client #{client['id']} {client['name']}."
        return Result("\n".join([head, table(fields, ["field", "value"]),
                                 f"Next: create_invoice with client \"{client['name']}\"."]), data=client)


class ListClients(OfficeTool):
    name = "list_clients"
    description = ("List clients with their id, VAT id, email, invoice count and what they still owe; filter by "
                   "a part of the name, email or VAT id. Use it to find the client for create_invoice.")
    input_schema = obj({
        "query": string("Part of a name, email or VAT id to look for.", default=""),
        "limit": integer("How many to show.", minimum=1, maximum=200, default=50),
        "offset": integer("How many to skip, for the next page.", minimum=0, default=0),
    })
    read_only = True

    def run(self, args, ctx):
        rows, total = self.desk.list_clients(args["query"], args["limit"], args["offset"])
        if not rows:
            return ("No clients match." if args["query"] else
                    "No clients yet. save_client adds one, or create_invoice adds a client by name.")
        shown = [{"id": r["id"], "name": r["name"], "vat_id": r["vat_id"], "email": r["email"],
                  "invoices": r["invoices"], "owes": amounts(r["open"]) if r["open"] else "-"} for r in rows]
        return Result("\n".join(x for x in [f"{total} client{'s' if total != 1 else ''}.",
                                            table(shown, ["id", "name", "vat_id", "email", "invoices", "owes"]),
                                            more(len(rows), total, args["offset"], "clients")] if x),
                      data={"clients": rows, "total": total})
