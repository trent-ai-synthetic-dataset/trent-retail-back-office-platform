"""Map a cost-centre total onto an Akaunting expense transaction.

Idempotency key = the transaction `number`, built from the Payroll Entry name and
the cost centre. Akaunting enforces `number` unique per company, so even a race
between two runs ends with one transaction, not two.
"""

import re
from decimal import Decimal

from .aggregate import CostCentreTotals
from .frappe import PayrollEntry

NUMBER_PREFIX = "PAYJ"
PAYMENT_METHOD = "offline"


def slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-").upper()
    return cleaned or "UNSET"


def transaction_number(entry_name: str, cost_centre: str) -> str:
    return f"{NUMBER_PREFIX}-{slug(entry_name)}-{slug(cost_centre)}"


def build_payload(
    entry: PayrollEntry,
    totals: CostCentreTotals,
    *,
    account_id: int,
    category_id: int,
) -> dict:
    period = f"{entry.start_date.isoformat()} to {entry.end_date.isoformat()}"
    return {
        "type": "expense",
        "number": transaction_number(entry.name, totals.cost_centre),
        "account_id": account_id,
        "category_id": category_id,
        "paid_at": f"{entry.posting_date.isoformat()} 00:00:00",
        "amount": _amount(totals.net_pay),
        "currency_code": totals.currency,
        "currency_rate": 1,
        "payment_method": PAYMENT_METHOD,
        "reference": entry.name,
        "description": (
            f"Payroll {entry.name} ({period}) for {totals.cost_centre}: "
            f"{totals.headcount} staff, gross {totals.gross_pay}, "
            f"deductions {totals.total_deduction}, net {totals.net_pay}"
        ),
    }


def _amount(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))
