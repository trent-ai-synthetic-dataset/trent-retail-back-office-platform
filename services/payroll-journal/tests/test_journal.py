from decimal import Decimal

from payroll_journal.aggregate import aggregate
from payroll_journal.journal import build_payload, slug, transaction_number


def test_transaction_number_is_stable_and_safe():
    number = transaction_number("HR-PRUN-2026-00011", "Head Office - Leeds")
    assert number == "PAYJ-HR-PRUN-2026-00011-HEAD-OFFICE-LEEDS"
    assert transaction_number("HR-PRUN-2026-00011", "Head Office - Leeds") == number


def test_transaction_number_differs_per_run_and_centre():
    a = transaction_number("HR-PRUN-2026-00011", "Leeds Depot")
    b = transaction_number("HR-PRUN-2026-00012", "Leeds Depot")
    c = transaction_number("HR-PRUN-2026-00011", "Bristol Depot")
    assert len({a, b, c}) == 3


def test_slug_strips_punctuation_and_handles_empty():
    assert slug("Stores / South-West (Bristol)") == "STORES-SOUTH-WEST-BRISTOL"
    assert slug("") == "UNSET"
    assert slug("---") == "UNSET"


def test_payload_matches_akaunting_transaction_rules(entry, slips):
    totals = {t.cost_centre: t for t in aggregate(entry, slips)}
    payload = build_payload(entry, totals["Leeds Depot"], account_id=2, category_id=13)

    assert payload == {
        "type": "expense",
        "number": "PAYJ-HR-PRUN-2026-00011-LEEDS-DEPOT",
        "account_id": 2,
        "category_id": 13,
        "paid_at": "2026-11-28 00:00:00",
        "amount": "3557.60",
        "currency_code": "GBP",
        "currency_rate": 1,
        "payment_method": "offline",
        "reference": "HR-PRUN-2026-00011",
        "description": (
            "Payroll HR-PRUN-2026-00011 (2026-11-01 to 2026-11-30) for Leeds Depot: "
            "2 staff, gross 4500.00, deductions 942.40, net 3557.60"
        ),
    }


def test_payload_amount_is_net_pay_to_two_places(entry, slips):
    totals = {t.cost_centre: t for t in aggregate(entry, slips)}
    totals["Leeds Depot"].net_pay = Decimal("3557.6")
    payload = build_payload(entry, totals["Leeds Depot"], account_id=2, category_id=13)
    assert payload["amount"] == "3557.60"


def test_payload_contains_no_employee_identifiers(entry, slips):
    totals = aggregate(entry, slips)
    for total in totals:
        payload = build_payload(entry, total, account_id=2, category_id=1)
        text = " ".join(str(v) for v in payload.values())
        for slip in slips:
            assert slip.employee not in text
            assert slip.name not in text
