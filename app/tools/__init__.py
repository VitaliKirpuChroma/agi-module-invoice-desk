"""The module's tools, in the order the agent reads them."""

from .business import ListClients, SaveClient, SetupBusiness
from .invoices import CreateInvoice, GetInvoice, ListInvoices, MarkInvoice
from .reports import ExportData, GetReceivables, GetRevenueReport


def all_tools(office):
    return [cls(office) for cls in (CreateInvoice, ListInvoices, GetInvoice, MarkInvoice, SaveClient, ListClients,
                                    SetupBusiness, GetReceivables, GetRevenueReport, ExportData)]
