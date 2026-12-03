"""Roll salary slips up into one line per cost centre.

The cost centre of a slip is its HRMS Branch (a store cluster, a depot or head
office). A slip with no branch falls back to the Payroll Entry's cost centre, and
if neither is set the run stops: finance would rather post nothing than post
to the wrong place.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from .frappe import PayrollEntry, SalarySlip

ZERO = Decimal("0.00")


class AggregationError(ValueError):
    pass


@dataclass
class CostCentreTotals:
    cost_centre: str
    currency: str
    headcount: int = 0
    gross_pay: Decimal = ZERO
    total_deduction: Decimal = ZERO
    net_pay: Decimal = ZERO
    slips: list[str] = field(default_factory=list)


def cost_centre_of(slip: SalarySlip, entry: PayrollEntry) -> str:
    if slip.branch:
        return slip.branch
    if entry.cost_center:
        return entry.cost_center
    raise AggregationError(
        f"salary slip {slip.name} has no branch and the payroll entry no cost centre"
    )


def aggregate(entry: PayrollEntry, slips: Iterable[SalarySlip]) -> list[CostCentreTotals]:
    totals: dict[str, CostCentreTotals] = {}
    for slip in slips:
        if slip.currency != entry.currency:
            raise AggregationError(
                f"salary slip {slip.name} is in {slip.currency}, payroll entry in {entry.currency}"
            )
        if slip.net_pay < ZERO:
            raise AggregationError(f"salary slip {slip.name} has negative net pay {slip.net_pay}")
        centre = cost_centre_of(slip, entry)
        bucket = totals.setdefault(centre, CostCentreTotals(centre, entry.currency))
        bucket.headcount += 1
        bucket.gross_pay += slip.gross_pay
        bucket.total_deduction += slip.total_deduction
        bucket.net_pay += slip.net_pay
        bucket.slips.append(slip.name)
    return sorted(totals.values(), key=lambda t: t.cost_centre)


def check_mapped(totals: Iterable[CostCentreTotals], cost_centre_map: dict[str, int]) -> None:
    missing = sorted({t.cost_centre for t in totals if t.cost_centre not in cost_centre_map})
    if missing:
        raise AggregationError(
            "cost centres missing from the map (add them to cost_centres.json): "
            + ", ".join(missing)
        )
