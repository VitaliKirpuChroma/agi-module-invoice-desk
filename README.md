<p align="center">
  <a href="https://www.sinnon.net"><img src=".github/logo.svg" width="84" height="84" alt="SINNON.NET AGI"></a>
</p>

<h1 align="center">Invoice Desk</h1>

<p align="center"><b>Correct, good-looking PDF invoices made on your own PC: gap-free numbers, VAT done right, a QR code your clients scan to pay, and you always know who still owes you.</b></p>

<p align="center">
  <a href="../../actions/workflows/ci.yml"><img src="../../actions/workflows/ci.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <a href="https://www.sinnon.net"><img src="https://img.shields.io/badge/for-SINNON.NET%20AGI-1f5fbf" alt="For SINNON.NET AGI"></a>
</p>

<p align="center">
  <a href="https://www.sinnon.net"><b>sinnon.net</b></a> ·
  <a href="../../issues/new?template=request.yml">Request a module or a feature</a> ·
  <a href="../../issues/new?template=problem.yml">Something does not work</a>
</p>

Stop paying a monthly fee to send a PDF. Invoice Desk gives your AGI a
complete invoicing desk that runs on your PC, with nothing to install
beyond Python:

- **Invoices from one sentence.** "Invoice Acme 12 hours of design at 95
  and the hosting" gives you a numbered, finished PDF in your work folder.
- **Numbers your tax office accepts.** Every invoice, quote and credit
  note gets the next number in its series, in date order, with no gaps,
  even when several are made at once. Drafts stay unnumbered until you
  finish them.
- **VAT done right.** Exact decimal money, discounts, VAT per line and a
  summary by rate, rounding per line or per total, reverse charge and
  VAT-exempt notes, the right decimals for each currency.
- **Paid faster.** Euro invoices carry a GiroCode (EPC SEPA QR) and an
  RF creditor reference: your client's banking app fills in everything.
- **Nothing gets lost.** Mark invoices sent and paid (also in parts), see
  what is overdue, age your receivables 0–30/31–60/61–90/90+ days.
  Cancelling never deletes: it issues a credit note.
- **Ready for your accountant.** Revenue by month, client or VAT rate,
  with CSVs of every document.
- **Looks professional** in English, German, French, Spanish or Estonian,
  with your logo, and any alphabet (a TrueType font is embedded when
  needed). Long invoices run onto more pages with page numbers.

The page in your AGI shows your invoices with their status, an editor
with a live preview of the invoice, clients, reports and your business
details.

## Try it

Ask your AGI:

- "Set up my business for invoices: Northwind Studio OÜ, Tartu mnt 1,
  Tallinn, VAT EE100000001, IBAN EE38 2200 2210 2014 5685, 24% VAT."
- "Invoice Acme GmbH for 3 days of workshop at 900 euros a day, due in
  30 days, and tell me the total."
- "Who owes me money, and how late are they? Mark 2026-0004 as paid."

## Tools

| Tool | What it does |
|---|---|
| `create_invoice` | Makes an invoice or quote from a client and items: numbered PDF at once, or a draft |
| `list_invoices` | Lists documents with status, totals and balance; filters by status, kind, client |
| `get_invoice` | One document in full: lines, VAT by rate, payments, PDF path |
| `mark_invoice` | Final, sent, paid (also partly), accepted, or cancelled (makes a credit note) |
| `save_client` | Adds or updates a client: address, VAT id, currency, language, VAT mode |
| `list_clients` | Clients with what each still owes |
| `setup_business` | Your name, address, VAT id, IBAN/BIC, logo, terms, defaults |
| `get_receivables` | Unpaid balances by days past due, per client |
| `get_revenue_report` | Revenue by month, client or VAT rate |
| `export_data` | A JSON backup of everything, or the accountant's revenue CSVs |

## Settings

| Setting | Default | What it does |
|---|---|---|
| `invoice_pattern` | `{YYYY}-{seq:04}` | Invoice numbers: `{YYYY}`, `{YY}`, `{MM}`, `{DD}` and one `{seq}`; with the year in it, the count restarts each year |
| `quote_pattern` | `Q{YYYY}-{seq:03}` | Quote numbers |
| `credit_pattern` | `CN{YYYY}-{seq:03}` | Credit note numbers |
| `rounding` | `line` | Round VAT per line, or once per rate on the total |
| `accent_color` | `#1f5fbf` | Colour of the title and table header |
| `font_path` | empty | A `.ttf` used for text outside Western European characters (default: Arial or DejaVu Sans when found) |
| `overdue_check` | `true` | Check daily for overdue invoices and send `invoice_overdue` |

## Events

| Event | When |
|---|---|
| `invoice_created` | An invoice, quote or credit note is made final (key: its number) |
| `invoice_paid` | An invoice is paid in full |
| `invoice_overdue` | An invoice passes its due date unpaid (once per invoice, checked daily) |

Automations start on them as `agi.invoice_desk.<event>`, for example
"when an invoice is overdue, draft a friendly reminder".

## Privacy

Everything stays on your PC. Clients, invoices and payments are kept in a
SQLite file in the module's data folder; PDFs, CSV reports and backups go
to your work folder (`Invoice Desk\invoices`, `reports`, `backups`).
Nothing is sent anywhere: the only messages leave to your own AGI (the
three events above). Final invoices keep a copy of your business and
client details as they were, so later edits never change an issued
invoice.

## Layout

```
main.py              wires the desk, the office, the tools and the page
module.json          id, run, settings, events
app/
  money.py calc.py   Decimal money, currency decimals, line and VAT arithmetic
  numbering.py       number patterns and the gap-free counter
  iban.py            IBAN/BIC checks, ISO 11649 RF references
  qr.py girocode.py  QR encoder (byte mode, level M, versions 1-40) and the EPC payload
  labels.py          words, dates and number formats in five languages
  schema.py desk.py  SQLite schema; clients, documents, payments, receivables, revenue
  office.py          PDFs to the work folder, previews, events, CSVs, the overdue watch
  view.py            what an invoice shows, shared by the PDF and the preview
  render_pdf.py      the invoice layout on PDF pages
  render_html.py     the same layout as HTML for the page
  pdf/               the PDF writer: objects and xref, AFM widths, TrueType CID fonts, PNG/JPEG
  routes.py          the page's JSON routes
  tools/             the ten tools
ui/                  the page (app.js, app.css)
kit/                 the module kit (a copy)
tests/               unit tests
```

## Tests

```
python -m unittest -v
```

They cover the PDF structure (xref offsets, stream lengths, text), font
widths and wrapping, PNG/JPEG reading, embedded fonts, the QR encoder
(against reference matrices and an independent decoder that checks the
Reed-Solomon codes), IBAN and RF checks, VAT math and rounding, numbering
under concurrent creation, credit notes, aging, every tool and the page's
routes. No network is used.

## License

MIT, see `LICENSE`.
