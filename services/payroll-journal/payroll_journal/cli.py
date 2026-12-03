"""payroll-journal CLI.

payroll-journal run [--payroll-entry NAME] [--dry-run]   one pass, exit 0/1
payroll-journal loop                                      run every POLL_INTERVAL_SECONDS
"""

import argparse
import logging
import signal
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

from . import __version__
from . import log as logsetup
from .aggregate import AggregationError, aggregate, check_mapped
from .akaunting import AkauntingClient
from .config import ConfigError, Settings
from .frappe import FrappeClient, PayrollEntry
from .health import RunStatus, serve
from .http import UpstreamError
from .journal import build_payload, transaction_number
from .state import PostedLedger

log = logging.getLogger("payroll_journal")


def process_entry(
    entry: PayrollEntry,
    *,
    frappe: FrappeClient,
    akaunting: AkauntingClient,
    ledger: PostedLedger,
    settings: Settings,
    dry_run: bool = False,
) -> int:
    """Post every cost centre of one payroll run. Returns the number of new transactions."""
    slips = frappe.salary_slips(entry.name)
    if not slips:
        log.warning("payroll entry has no submitted slips", extra={"payroll_entry": entry.name})
        return 0
    totals = aggregate(entry, slips)
    check_mapped(totals, settings.cost_centre_map)

    posted = 0
    for total in totals:
        number = transaction_number(entry.name, total.cost_centre)
        ctx = {
            "payroll_entry": entry.name,
            "cost_centre": total.cost_centre,
            "number": number,
            "headcount": total.headcount,
            "net_pay": str(total.net_pay),
        }
        if ledger.has(number):
            log.info("already posted (ledger)", extra=ctx)
            continue
        existing = akaunting.find_transaction_by_number(number)
        if existing is not None:
            ledger.record(number, payroll_entry=entry.name, transaction_id=existing.get("id"))
            log.info(
                "already posted (akaunting)", extra={**ctx, "transaction_id": existing.get("id")}
            )
            continue
        payload = build_payload(
            entry,
            total,
            account_id=settings.akaunting_payroll_account_id,
            category_id=settings.cost_centre_map[total.cost_centre],
        )
        if dry_run:
            log.info("would post", extra={**ctx, "payload": payload})
            continue
        created = akaunting.create_transaction(payload)
        ledger.record(number, payroll_entry=entry.name, transaction_id=created.get("id"))
        posted += 1
        log.info("posted", extra={**ctx, "transaction_id": created.get("id")})
    return posted


def run_once(settings: Settings, *, payroll_entry: str | None = None, dry_run: bool = False) -> int:
    frappe = FrappeClient(
        settings.frappe_url,
        settings.frappe_api_key,
        settings.frappe_api_secret,
        timeout=settings.http_timeout_seconds,
    )
    akaunting = AkauntingClient(
        settings.akaunting_url,
        settings.akaunting_user,
        settings.akaunting_password,
        settings.akaunting_company_id,
        timeout=settings.http_timeout_seconds,
    )
    ledger = PostedLedger(settings.state_file)
    try:
        since = datetime.now(UTC).date() - timedelta(days=settings.lookback_days)
        entries = frappe.submitted_payroll_entries(since)
        if payroll_entry:
            entries = [e for e in entries if e.name == payroll_entry]
            if not entries:
                raise AggregationError(
                    f"{payroll_entry} is not a submitted Payroll Entry in the last "
                    f"{settings.lookback_days} days"
                )
        posted = 0
        for entry in entries:
            posted += process_entry(
                entry,
                frappe=frappe,
                akaunting=akaunting,
                ledger=ledger,
                settings=settings,
                dry_run=dry_run,
            )
        log.info(
            "run complete", extra={"entries": len(entries), "posted": posted, "dry_run": dry_run}
        )
        return posted
    finally:
        frappe.close()
        akaunting.close()


def loop(settings: Settings) -> int:
    status = RunStatus()
    server = serve(status, settings.health_port)
    stop = threading.Event()

    def _stop(*_args: object) -> None:
        log.info("stopping")
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info("loop started", extra={"interval_s": settings.poll_interval_seconds})
    while not stop.is_set():
        started = time.monotonic()
        try:
            posted = run_once(settings)
            status.finished(True, posted=posted)
        except (AggregationError, UpstreamError) as exc:
            log.error("run failed", extra={"error": str(exc)})
            status.finished(False, error=str(exc))
        except Exception as exc:
            log.exception("run crashed")
            status.finished(False, error=f"{type(exc).__name__}: {exc}")
        elapsed = time.monotonic() - started
        stop.wait(max(0.0, settings.poll_interval_seconds - elapsed))
    server.shutdown()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="payroll-journal")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run", help="one pass over recent payroll runs")
    run_p.add_argument("--payroll-entry", help="only this Payroll Entry (e.g. HR-PRUN-2026-00011)")
    run_p.add_argument("--dry-run", action="store_true", help="log payloads, post nothing")
    sub.add_parser("loop", help="run forever on POLL_INTERVAL_SECONDS")
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    logsetup.configure(settings.log_level)

    if args.command == "loop":
        return loop(settings)
    try:
        run_once(settings, payroll_entry=args.payroll_entry, dry_run=args.dry_run)
    except (AggregationError, UpstreamError) as exc:
        log.error("run failed", extra={"error": str(exc)})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
