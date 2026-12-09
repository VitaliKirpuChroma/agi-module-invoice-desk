"""The invoice as HTML for the page's live preview: the same view and the same order as the PDF (header, parties, items, totals, payment, notes, GiroCode), styled by ui/app.css."""

import base64
import html
from pathlib import Path

from .girocode import epc_qr


def _e(text) -> str:
    return html.escape(str(text or ""), quote=True)


def _logo(path: str) -> str:
    if not path:
        return ""
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError:
        return ""
    kind = "image/jpeg" if data[:2] == b"\xff\xd8" else "image/png"
    return f'<img class="inv-logo" alt="" src="data:{kind};base64,{base64.b64encode(data).decode("ascii")}">'


def render_html(view: dict) -> str:
    v = view
    accent = _e(v["accent_hex"])
    logo = _logo(v["logo"]) or f'<div class="inv-brand">{_e(v["business"]["name"])}</div>'
    meta = "".join(f"<tr><th>{_e(a)}</th><td>{_e(b)}</td></tr>" for a, b in v["meta"])
    stamp = f'<div class="inv-stamp inv-stamp--{_e(v["stamp_kind"])}">{_e(v["stamp"])}</div>' if v["stamp"] else ""

    def party(label: str, data: dict) -> str:
        lines = "".join(f"<div>{_e(x)}</div>" for x in data["lines"])
        return f'<div class="inv-party"><h4>{_e(label)}</h4><b>{_e(data["name"])}</b>{lines}</div>'

    cols = [("description", ""), ("qty", "num"), ("price", "num")]
    if v["show_discount"]:
        cols.append(("discount", "num"))
    if v["show_vat"]:
        cols.append(("vat", "num"))
    cols.append(("amount", "num"))
    head = "".join(f'<th class="{c}">{_e(v["columns"][k])}</th>' for k, c in cols)
    body = "".join("<tr>" + "".join(f'<td class="{c}">{_e(row[k])}</td>' for k, c in cols) + "</tr>"
                   for row in v["rows"]) or f'<tr><td colspan="{len(cols)}" class="inv-none">—</td></tr>'
    sums = "".join(f'<tr class="{"is-strong" if s else ""}"><th>{_e(a)}</th><td>{_e(b)}</td></tr>'
                   for a, b, s in v["sums"])
    pay = ""
    if v["payment"]:
        rows = "".join(f"<tr><th>{_e(a)}</th><td>{_e(b)}</td></tr>" for a, b in v["payment"]["rows"])
        pay = f'<h4>{_e(v["payment_label"])}</h4><table class="inv-pay">{rows}</table>'
    notes = ""
    if v["notes"]:
        notes = f'<h4>{_e(v["notes_label"])}</h4>' + "".join(f"<p>{_e(n)}</p>" for n in v["notes"])
    qr = ""
    if v["qr"]:
        try:
            qr = f'<figure class="inv-qr">{epc_qr(v["qr"]).svg(3, 4)}<figcaption>{_e(v["scan_label"])}</figcaption></figure>'
        except ValueError:
            qr = ""
    page = v["page_label"].replace("{n}", "1").replace("{total}", "1")
    return (f'<article class="inv" style="--inv-accent:{accent}">'
            f'<header class="inv-head"><div>{logo}</div><div class="inv-title"><h2>{_e(v["title"])}</h2>'
            f'<table class="inv-meta">{meta}</table>{stamp}</div></header>'
            f'<section class="inv-parties">{party(v["from_label"], v["business"])}{party(v["to_label"], v["client"])}</section>'
            f'<table class="inv-items"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'
            f'<table class="inv-sums">{sums}</table>'
            f'<section class="inv-close"><div class="inv-text">{pay}{notes}</div>{qr}</section>'
            f'<footer class="inv-foot"><span>{_e(v["footer"])}</span><span>{_e(page)}</span></footer></article>')
