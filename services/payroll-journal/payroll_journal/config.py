import json
import os
from dataclasses import dataclass
from pathlib import Path


class ConfigError(RuntimeError):
    pass


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set")
    return value


@dataclass(frozen=True)
class Settings:
    frappe_url: str
    frappe_api_key: str
    frappe_api_secret: str
    akaunting_url: str
    akaunting_user: str
    akaunting_password: str
    akaunting_company_id: int
    akaunting_payroll_account_id: int
    cost_centre_map: dict[str, int]
    state_file: Path
    lookback_days: int
    poll_interval_seconds: int
    health_port: int
    log_level: str
    http_timeout_seconds: float

    @classmethod
    def from_env(cls) -> "Settings":
        map_path = Path(os.environ.get("COST_CENTRE_MAP", "cost_centres.json"))
        return cls(
            frappe_url=_required("FRAPPE_URL").rstrip("/"),
            frappe_api_key=_required("FRAPPE_API_KEY"),
            frappe_api_secret=_required("FRAPPE_API_SECRET"),
            akaunting_url=_required("AKAUNTING_URL").rstrip("/"),
            akaunting_user=_required("AKAUNTING_USER"),
            akaunting_password=_required("AKAUNTING_PASSWORD"),
            akaunting_company_id=int(_required("AKAUNTING_COMPANY_ID")),
            akaunting_payroll_account_id=int(_required("AKAUNTING_PAYROLL_ACCOUNT_ID")),
            cost_centre_map=load_cost_centre_map(map_path),
            state_file=Path(os.environ.get("STATE_FILE", "/var/lib/payroll-journal/posted.json")),
            lookback_days=int(os.environ.get("LOOKBACK_DAYS", "45")),
            poll_interval_seconds=int(os.environ.get("POLL_INTERVAL_SECONDS", "900")),
            health_port=int(os.environ.get("HEALTH_PORT", "8080")),
            log_level=os.environ.get("LOG_LEVEL", "INFO"),
            http_timeout_seconds=float(os.environ.get("HTTP_TIMEOUT_SECONDS", "30")),
        )


def load_cost_centre_map(path: Path) -> dict[str, int]:
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError as exc:
        raise ConfigError(f"cost centre map not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"cost centre map is not valid JSON: {path}") from exc
    mapping: dict[str, int] = {}
    for branch, category_id in raw.items():
        if branch.startswith("_"):
            continue
        if not isinstance(category_id, int) or category_id <= 0:
            raise ConfigError(f"cost centre {branch!r} needs a positive integer category id")
        mapping[branch] = category_id
    if not mapping:
        raise ConfigError(f"cost centre map is empty: {path}")
    return mapping
