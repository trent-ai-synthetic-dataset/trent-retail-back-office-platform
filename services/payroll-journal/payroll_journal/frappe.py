"""Frappe REST client: GET /api/resource/<DocType> with JSON filters, token auth."""

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import httpx

from .http import UpstreamError, send_with_retries

log = logging.getLogger(__name__)

PAGE_SIZE = 500

PAYROLL_ENTRY_FIELDS = [
    "name",
    "posting_date",
    "start_date",
    "end_date",
    "company",
    "currency",
    "cost_center",
    "status",
]

SALARY_SLIP_FIELDS = [
    "name",
    "employee",
    "branch",
    "department",
    "currency",
    "gross_pay",
    "total_deduction",
    "net_pay",
]


@dataclass(frozen=True)
class PayrollEntry:
    name: str
    posting_date: date
    start_date: date
    end_date: date
    company: str
    currency: str
    cost_center: str | None


@dataclass(frozen=True)
class SalarySlip:
    name: str
    employee: str
    branch: str | None
    department: str | None
    currency: str
    gross_pay: Decimal
    total_deduction: Decimal
    net_pay: Decimal


class FrappeClient:
    def __init__(self, base_url: str, api_key: str, api_secret: str, timeout: float = 30.0):
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            headers={
                "Authorization": f"token {api_key}:{api_secret}",
                "Accept": "application/json",
            },
        )

    def close(self) -> None:
        self._client.close()

    def _list(self, doctype: str, filters: list, fields: list[str]) -> Iterator[dict]:
        start = 0
        while True:
            request = self._client.build_request(
                "GET",
                f"/api/resource/{doctype}",
                params={
                    "filters": json.dumps(filters),
                    "fields": json.dumps(fields),
                    "limit_start": start,
                    "limit_page_length": PAGE_SIZE,
                    "order_by": "name asc",
                },
            )
            response = send_with_retries(self._client, request, system="frappe")
            if response.status_code != 200:
                raise UpstreamError("frappe", f"list {doctype} failed", status=response.status_code)
            page = response.json().get("data", [])
            yield from page
            if len(page) < PAGE_SIZE:
                return
            start += PAGE_SIZE

    def submitted_payroll_entries(self, since: date) -> list[PayrollEntry]:
        rows = self._list(
            "Payroll Entry",
            [["docstatus", "=", 1], ["posting_date", ">=", since.isoformat()]],
            PAYROLL_ENTRY_FIELDS,
        )
        entries = [
            PayrollEntry(
                name=row["name"],
                posting_date=date.fromisoformat(row["posting_date"]),
                start_date=date.fromisoformat(row["start_date"]),
                end_date=date.fromisoformat(row["end_date"]),
                company=row["company"],
                currency=row["currency"],
                cost_center=row.get("cost_center") or None,
            )
            for row in rows
            if row.get("status") == "Submitted"
        ]
        log.info(
            "payroll entries fetched", extra={"since": since.isoformat(), "count": len(entries)}
        )
        return entries

    def salary_slips(self, payroll_entry: str) -> list[SalarySlip]:
        rows = self._list(
            "Salary Slip",
            [["payroll_entry", "=", payroll_entry], ["docstatus", "=", 1]],
            SALARY_SLIP_FIELDS,
        )
        slips = [
            SalarySlip(
                name=row["name"],
                employee=row["employee"],
                branch=row.get("branch") or None,
                department=row.get("department") or None,
                currency=row["currency"],
                gross_pay=_money(row.get("gross_pay")),
                total_deduction=_money(row.get("total_deduction")),
                net_pay=_money(row.get("net_pay")),
            )
            for row in rows
        ]
        log.info(
            "salary slips fetched", extra={"payroll_entry": payroll_entry, "count": len(slips)}
        )
        return slips


def _money(value: object) -> Decimal:
    # Frappe serialises Currency fields as JSON numbers; go through str so a
    # float like 1234.56 does not pick up binary noise.
    return Decimal(str(value if value is not None else 0)).quantize(Decimal("0.01"))
