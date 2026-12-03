from decimal import Decimal

import pytest

from payroll_journal.aggregate import AggregationError, aggregate, check_mapped
from tests.conftest import slip


def test_totals_per_cost_centre(entry, slips):
    totals = aggregate(entry, slips)
    by_centre = {t.cost_centre: t for t in totals}

    assert sorted(by_centre) == ["Head Office - Leeds - TR", "Leeds Depot", "Stores - North"]
    leeds = by_centre["Leeds Depot"]
    assert leeds.headcount == 2
    assert leeds.gross_pay == Decimal("4500.00")
    assert leeds.total_deduction == Decimal("942.40")
    assert leeds.net_pay == Decimal("3557.60")
    assert leeds.slips == ["Sal Slip/EMP-0001", "Sal Slip/EMP-0002"]


def test_slip_without_branch_falls_back_to_entry_cost_centre(entry, slips):
    totals = {t.cost_centre: t for t in aggregate(entry, slips)}
    assert totals["Head Office - Leeds - TR"].net_pay == Decimal("3588.00")


def test_no_branch_and_no_entry_cost_centre_is_an_error(entry, slips):
    bare_entry = entry.__class__(**{**entry.__dict__, "cost_center": None})
    with pytest.raises(AggregationError, match="no branch"):
        aggregate(bare_entry, slips)


def test_sum_is_exact_decimal_not_float(entry):
    pennies = [slip(f"S{i:04d}", "Leeds Depot", "0.10", "0.00", "0.10") for i in range(100)]
    (total,) = aggregate(entry, pennies)
    assert total.net_pay == Decimal("10.00")


def test_currency_mismatch_is_an_error(entry):
    with pytest.raises(AggregationError, match="EUR"):
        aggregate(entry, [slip("S1", "Leeds Depot", "1", "0", "1", currency="EUR")])


def test_negative_net_pay_is_an_error(entry):
    with pytest.raises(AggregationError, match="negative"):
        aggregate(entry, [slip("S1", "Leeds Depot", "0", "50", "-50")])


def test_totals_are_sorted_by_cost_centre(entry, slips):
    assert [t.cost_centre for t in aggregate(entry, slips)] == sorted(
        t.cost_centre for t in aggregate(entry, slips)
    )


def test_check_mapped_names_every_missing_centre(entry, slips):
    totals = aggregate(entry, slips)
    with pytest.raises(AggregationError) as exc:
        check_mapped(totals, {"Leeds Depot": 13})
    assert "Head Office - Leeds - TR" in str(exc.value)
    assert "Stores - North" in str(exc.value)
    assert "Leeds Depot" not in str(exc.value)


def test_check_mapped_passes_when_complete(entry, slips):
    totals = aggregate(entry, slips)
    check_mapped(totals, {"Leeds Depot": 13, "Stores - North": 16, "Head Office - Leeds - TR": 12})
