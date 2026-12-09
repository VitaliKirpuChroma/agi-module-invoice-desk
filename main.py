"""Invoice Desk: wires the desk (SQLite), the office (PDFs, events, overdue watch), the tools and the page into one app."""

import datetime
from pathlib import Path

from kit import App, Config, HttpAgi, ToolRegistry, serve

from app.desk import Desk
from app.office import Office
from app.routes import install
from app.tools import all_tools

HERE = Path(__file__).resolve().parent
INSTRUCTIONS = ("Invoice Desk makes numbered PDF invoices, quotes and credit notes and tracks payment. "
                "First time: setup_business (name, address, IBAN). Then create_invoice with a client name and items; "
                "mark_invoice records sending, payments and cancellations.")


def build(cfg: Config, agi=None, today=datetime.date.today, watch: bool = False) -> App:
    desk = Desk.open(cfg.data_path("invoice-desk.sqlite"), cfg.setting, cfg.data_dir, cfg.out_dir, today)
    office = Office(desk, agi if agi is not None else HttpAgi(cfg.agi_url, cfg.key), cfg.setting, cfg.out_dir)
    app = App(cfg, ToolRegistry(all_tools(office)), instructions=INSTRUCTIONS)
    app.office = office
    app.page(HERE / "ui", subtitle="Invoices, quotes and credit notes, made and tracked on this PC")
    install(app, office)
    if watch and cfg.flag("overdue_check", True):
        office.start_watch()
    return app


if __name__ == "__main__":
    serve(build(Config.from_env(module_dir=HERE), watch=True))
