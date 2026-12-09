"""What the tools share: the office they act on, amounts written for the agent, and desk errors turned into tool errors."""

from contextlib import contextmanager
from decimal import Decimal
from typing import Dict, Iterator

from kit import Tool, ToolError

from ..desk import DeskError
from ..labels import fmt_money
from ..money import dec


def amount(value, currency: str) -> str:
    return fmt_money(dec(value), currency, "en")


def amounts(by_currency: Dict[str, str]) -> str:
    if not by_currency:
        return "0"
    return ", ".join(amount(v, c) for c, v in sorted(by_currency.items()))


@contextmanager
def desk_errors() -> Iterator[None]:
    try:
        yield
    except DeskError as e:
        raise ToolError(str(e)) from None


class OfficeTool(Tool):
    def __init__(self, office):
        self.office = office
        self.desk = office.desk


STATE_WORDS = {"draft": "draft", "issued": "open", "sent": "sent", "paid": "paid", "overdue": "OVERDUE",
               "cancelled": "cancelled", "accepted": "accepted"}


def state_word(doc: dict) -> str:
    state = doc.get("state") or doc.get("status")
    word = STATE_WORDS.get(state, state)
    if doc.get("kind") == "invoice" and state in ("issued", "sent", "overdue") and dec(doc.get("paid") or 0) > Decimal(0):
        word += ", part paid"
    if doc.get("kind") == "credit_note":
        word = "credit note"
    return word
