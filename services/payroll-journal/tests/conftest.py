from datetime import date
from decimal import Decimal

import pytest

from payroll_journal.frappe import PayrollEntry, SalarySlip


@pytest.fixture
def entry() -> PayrollEntry:
    return PayrollEntry(
        name="HR-PRUN-2026-00011",
        posting_date=date(2026, 11, 28),
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 30),
        company="Trent Retail Ltd",
        currency="GBP",
        cost_center="Head Office - Leeds - TR",
    )


def slip(name: str, branch: str | None, gross: str, ded: str, net: str, currency: str = "GBP"):
    return SalarySlip(
        name=name,
        employee=f"EMP-{name[-4:]}",
        branch=branch,
        department=None,
        currency=currency,
        gross_pay=Decimal(gross),
        total_deduction=Decimal(ded),
        net_pay=Decimal(net),
    )


@pytest.fixture
def slips() -> list[SalarySlip]:
    return [
        slip("Sal Slip/EMP-0001", "Leeds Depot", "2400.00", "512.30", "1887.70"),
        slip("Sal Slip/EMP-0002", "Leeds Depot", "2100.00", "430.10", "1669.90"),
        slip("Sal Slip/EMP-0003", "Stores - North", "1650.00", "201.00", "1449.00"),
        slip("Sal Slip/EMP-0004", None, "5200.00", "1612.00", "3588.00"),
    ]
