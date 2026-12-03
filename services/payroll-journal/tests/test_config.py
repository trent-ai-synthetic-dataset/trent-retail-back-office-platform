import json

import pytest

from payroll_journal.config import ConfigError, Settings, load_cost_centre_map

REQUIRED = {
    "FRAPPE_URL": "http://hrms-frontend:8080/",
    "FRAPPE_API_KEY": "k",
    "FRAPPE_API_SECRET": "s",
    "AKAUNTING_URL": "http://books:80",
    "AKAUNTING_USER": "u",
    "AKAUNTING_PASSWORD": "p",
    "AKAUNTING_COMPANY_ID": "1",
    "AKAUNTING_PAYROLL_ACCOUNT_ID": "2",
}


def test_settings_from_env(monkeypatch, tmp_path):
    mapping = tmp_path / "cc.json"
    mapping.write_text(json.dumps({"_comment": "x", "Leeds Depot": 13}))
    for k, v in REQUIRED.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("COST_CENTRE_MAP", str(mapping))

    cfg = Settings.from_env()
    assert cfg.frappe_url == "http://hrms-frontend:8080"
    assert cfg.cost_centre_map == {"Leeds Depot": 13}
    assert cfg.lookback_days == 45


def test_missing_required_var_is_a_config_error(monkeypatch, tmp_path):
    for k, v in REQUIRED.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AKAUNTING_PASSWORD")
    with pytest.raises(ConfigError, match="AKAUNTING_PASSWORD"):
        Settings.from_env()


def test_cost_centre_map_rejects_bad_ids(tmp_path):
    path = tmp_path / "cc.json"
    path.write_text(json.dumps({"Leeds Depot": "13"}))
    with pytest.raises(ConfigError, match="positive integer"):
        load_cost_centre_map(path)


def test_cost_centre_map_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_cost_centre_map(tmp_path / "nope.json")


def test_shipped_cost_centre_map_is_valid():
    from pathlib import Path

    mapping = load_cost_centre_map(Path(__file__).resolve().parents[1] / "cost_centres.json")
    assert "Leeds Depot" in mapping
