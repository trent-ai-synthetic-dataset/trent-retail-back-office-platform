"""Mocked-HTTP tests for the Frappe and Akaunting clients and the end-to-end pass."""

import base64
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from payroll_journal import frappe as frappe_mod
from payroll_journal.akaunting import AkauntingClient, AkauntingValidationError
from payroll_journal.cli import process_entry
from payroll_journal.config import Settings
from payroll_journal.frappe import FrappeClient
from payroll_journal.http import UpstreamError, send_with_retries
from payroll_journal.state import PostedLedger

FRAPPE = "http://hrms-frontend:8080"
BOOKS = "http://books:80"


class FakeFrappe:
    def __init__(self, entries: list[dict], slips: dict[str, list[dict]]):
        self.entries = entries
        self.slips = slips
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["Authorization"] == "token key:secret"
        params = request.url.params
        filters = json.loads(params["filters"])
        start = int(params["limit_start"])
        length = int(params["limit_page_length"])
        if request.url.path == "/api/resource/Payroll Entry":
            rows = self.entries
        elif request.url.path == "/api/resource/Salary Slip":
            entry_name = next(f[2] for f in filters if f[0] == "payroll_entry")
            rows = self.slips.get(entry_name, [])
        else:
            return httpx.Response(404)
        return httpx.Response(200, json={"data": rows[start : start + length]})


class FakeAkaunting:
    def __init__(self, existing: dict[str, dict] | None = None, reject: bool = False):
        self.transactions: dict[str, dict] = dict(existing or {})
        self.posted: list[dict] = []
        self.reject = reject
        self._next_id = 100

    def __call__(self, request: httpx.Request) -> httpx.Response:
        expected = base64.b64encode(b"books-bot@trentretail.example:pw").decode()
        assert request.headers["Authorization"] == f"Basic {expected}"
        assert request.url.params["company_id"] == "1"
        if request.method == "GET" and request.url.path == "/api/transactions":
            number = request.url.params["search"].removeprefix("number:")
            hits = [t for t in self.transactions.values() if t["number"] == number]
            return httpx.Response(200, json={"data": hits})
        if request.method == "POST" and request.url.path == "/api/transactions":
            payload = json.loads(request.content)
            if self.reject:
                return httpx.Response(422, json={"message": "The given data was invalid."})
            if payload["number"] in self.transactions:
                return httpx.Response(
                    422, json={"errors": {"number": ["The number has already been taken."]}}
                )
            self._next_id += 1
            created = {**payload, "id": self._next_id}
            self.transactions[payload["number"]] = created
            self.posted.append(created)
            return httpx.Response(201, json={"data": created})
        return httpx.Response(404)


def frappe_client(handler) -> FrappeClient:
    client = FrappeClient(FRAPPE, "key", "secret")
    client._client = httpx.Client(
        base_url=FRAPPE,
        headers={"Authorization": "token key:secret"},
        transport=httpx.MockTransport(handler),
    )
    return client


def akaunting_client(handler) -> AkauntingClient:
    client = AkauntingClient(BOOKS, "books-bot@trentretail.example", "pw", 1)
    client._client = httpx.Client(
        base_url=BOOKS,
        auth=httpx.BasicAuth("books-bot@trentretail.example", "pw"),
        params={"company_id": 1},
        transport=httpx.MockTransport(handler),
    )
    return client


def settings(tmp_path: Path) -> Settings:
    return Settings(
        frappe_url=FRAPPE,
        frappe_api_key="key",
        frappe_api_secret="secret",
        akaunting_url=BOOKS,
        akaunting_user="books-bot@trentretail.example",
        akaunting_password="pw",
        akaunting_company_id=1,
        akaunting_payroll_account_id=2,
        cost_centre_map={"Leeds Depot": 13, "Stores - North": 16, "Head Office - Leeds - TR": 12},
        state_file=tmp_path / "posted.json",
        lookback_days=45,
        poll_interval_seconds=900,
        health_port=0,
        log_level="INFO",
        http_timeout_seconds=5,
    )


ENTRY_ROW = {
    "name": "HR-PRUN-2026-00011",
    "posting_date": "2026-11-28",
    "start_date": "2026-11-01",
    "end_date": "2026-11-30",
    "company": "Trent Retail Ltd",
    "currency": "GBP",
    "cost_center": "Head Office - Leeds - TR",
    "status": "Submitted",
}

SLIP_ROWS = [
    {
        "name": "Sal Slip/EMP-0001",
        "employee": "EMP-0001",
        "branch": "Leeds Depot",
        "department": None,
        "currency": "GBP",
        "gross_pay": 2400.0,
        "total_deduction": 512.3,
        "net_pay": 1887.7,
    },
    {
        "name": "Sal Slip/EMP-0002",
        "employee": "EMP-0002",
        "branch": "Leeds Depot",
        "department": None,
        "currency": "GBP",
        "gross_pay": 2100.0,
        "total_deduction": 430.1,
        "net_pay": 1669.9,
    },
    {
        "name": "Sal Slip/EMP-0003",
        "employee": "EMP-0003",
        "branch": "Stores - North",
        "department": None,
        "currency": "GBP",
        "gross_pay": 1650.0,
        "total_deduction": 201.0,
        "net_pay": 1449.0,
    },
]


# --- Frappe client -----------------------------------------------------------


def test_frappe_payroll_entries_use_documented_filters():
    fake = FakeFrappe([ENTRY_ROW, {**ENTRY_ROW, "name": "X", "status": "Cancelled"}], {})
    entries = frappe_client(fake).submitted_payroll_entries(date(2026, 10, 14))

    assert [e.name for e in entries] == ["HR-PRUN-2026-00011"]
    req = fake.requests[0]
    assert req.url.path == "/api/resource/Payroll Entry"
    assert json.loads(req.url.params["filters"]) == [
        ["docstatus", "=", 1],
        ["posting_date", ">=", "2026-10-14"],
    ]
    assert "posting_date" in json.loads(req.url.params["fields"])


def test_frappe_salary_slips_page_through_results(monkeypatch):
    monkeypatch.setattr(frappe_mod, "PAGE_SIZE", 2)
    fake = FakeFrappe([], {"HR-PRUN-2026-00011": SLIP_ROWS})
    slips = frappe_client(fake).salary_slips("HR-PRUN-2026-00011")

    assert len(slips) == 3
    assert [int(r.url.params["limit_start"]) for r in fake.requests] == [0, 2]
    assert slips[0].net_pay == Decimal("1887.70")
    assert isinstance(slips[0].gross_pay, Decimal)


# --- Akaunting client ----------------------------------------------------------


def test_akaunting_find_by_number_returns_exact_match_only():
    fake = FakeAkaunting({"PAYJ-A": {"id": 7, "number": "PAYJ-A"}})
    client = akaunting_client(fake)
    assert client.find_transaction_by_number("PAYJ-A")["id"] == 7
    assert client.find_transaction_by_number("PAYJ-B") is None


def test_akaunting_422_is_a_validation_error():
    client = akaunting_client(FakeAkaunting(reject=True))
    with pytest.raises(AkauntingValidationError) as exc:
        client.create_transaction({"number": "PAYJ-X"})
    assert exc.value.status == 422


# --- retries -------------------------------------------------------------------


def test_retries_on_503_then_succeeds():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] < 3 else httpx.Response(200, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    slept: list[float] = []
    response = send_with_retries(
        client, client.build_request("GET", "http://x/"), system="t", sleep=slept.append
    )
    assert response.status_code == 200
    assert calls["n"] == 3
    assert len(slept) == 2
    assert slept[1] > slept[0] * 0.5


def test_gives_up_after_attempts_on_connection_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(UpstreamError, match="gave up after 3"):
        send_with_retries(
            client,
            client.build_request("GET", "http://x/"),
            system="t",
            attempts=3,
            sleep=lambda _s: None,
        )


def test_4xx_is_not_retried():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    response = send_with_retries(
        client, client.build_request("GET", "http://x/"), system="t", sleep=lambda _s: None
    )
    assert response.status_code == 401
    assert calls["n"] == 1


# --- end-to-end pass and idempotency -------------------------------------------


def test_process_entry_posts_one_expense_per_cost_centre(tmp_path):
    frappe = frappe_client(FakeFrappe([ENTRY_ROW], {"HR-PRUN-2026-00011": SLIP_ROWS}))
    books = FakeAkaunting()
    cfg = settings(tmp_path)
    entry = frappe.submitted_payroll_entries(date(2026, 10, 1))[0]

    posted = process_entry(
        entry,
        frappe=frappe,
        akaunting=akaunting_client(books),
        ledger=PostedLedger(cfg.state_file),
        settings=cfg,
    )

    assert posted == 2
    by_number = {t["number"]: t for t in books.posted}
    assert by_number["PAYJ-HR-PRUN-2026-00011-LEEDS-DEPOT"]["amount"] == "3557.60"
    assert by_number["PAYJ-HR-PRUN-2026-00011-LEEDS-DEPOT"]["category_id"] == 13
    assert by_number["PAYJ-HR-PRUN-2026-00011-STORES-NORTH"]["amount"] == "1449.00"
    assert by_number["PAYJ-HR-PRUN-2026-00011-STORES-NORTH"]["category_id"] == 16


def test_rerun_posts_nothing_twice(tmp_path):
    frappe = frappe_client(FakeFrappe([ENTRY_ROW], {"HR-PRUN-2026-00011": SLIP_ROWS}))
    books = FakeAkaunting()
    cfg = settings(tmp_path)
    entry = frappe.submitted_payroll_entries(date(2026, 10, 1))[0]
    kwargs = dict(frappe=frappe, akaunting=akaunting_client(books), settings=cfg)

    assert process_entry(entry, ledger=PostedLedger(cfg.state_file), **kwargs) == 2
    assert process_entry(entry, ledger=PostedLedger(cfg.state_file), **kwargs) == 0
    assert len(books.posted) == 2


def test_rerun_with_lost_ledger_checks_akaunting_first(tmp_path):
    frappe = frappe_client(FakeFrappe([ENTRY_ROW], {"HR-PRUN-2026-00011": SLIP_ROWS}))
    books = FakeAkaunting()
    cfg = settings(tmp_path)
    entry = frappe.submitted_payroll_entries(date(2026, 10, 1))[0]
    kwargs = dict(frappe=frappe, akaunting=akaunting_client(books), settings=cfg)

    process_entry(entry, ledger=PostedLedger(cfg.state_file), **kwargs)
    cfg.state_file.unlink()
    fresh = PostedLedger(cfg.state_file)

    assert process_entry(entry, ledger=fresh, **kwargs) == 0
    assert len(books.posted) == 2
    assert fresh.has("PAYJ-HR-PRUN-2026-00011-LEEDS-DEPOT")


def test_unmapped_cost_centre_posts_nothing(tmp_path):
    rows = [*SLIP_ROWS, {**SLIP_ROWS[0], "name": "Sal Slip/EMP-0009", "branch": "Isle of Wight"}]
    frappe = frappe_client(FakeFrappe([ENTRY_ROW], {"HR-PRUN-2026-00011": rows}))
    books = FakeAkaunting()
    cfg = settings(tmp_path)
    entry = frappe.submitted_payroll_entries(date(2026, 10, 1))[0]

    with pytest.raises(Exception, match="Isle of Wight"):
        process_entry(
            entry,
            frappe=frappe,
            akaunting=akaunting_client(books),
            ledger=PostedLedger(cfg.state_file),
            settings=cfg,
        )
    assert books.posted == []


def test_dry_run_posts_nothing_and_records_nothing(tmp_path):
    frappe = frappe_client(FakeFrappe([ENTRY_ROW], {"HR-PRUN-2026-00011": SLIP_ROWS}))
    books = FakeAkaunting()
    cfg = settings(tmp_path)
    entry = frappe.submitted_payroll_entries(date(2026, 10, 1))[0]
    ledger = PostedLedger(cfg.state_file)

    assert (
        process_entry(
            entry,
            frappe=frappe,
            akaunting=akaunting_client(books),
            ledger=ledger,
            settings=cfg,
            dry_run=True,
        )
        == 0
    )
    assert books.posted == []
    assert not cfg.state_file.exists()


def test_ledger_survives_reload(tmp_path):
    path = tmp_path / "posted.json"
    PostedLedger(path).record("PAYJ-1", payroll_entry="HR-PRUN-1", transaction_id=5)
    reloaded = PostedLedger(path)
    assert reloaded.has("PAYJ-1")
    assert reloaded.numbers_for("HR-PRUN-1") == ["PAYJ-1"]
