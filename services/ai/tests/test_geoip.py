"""Local country lookup (specs/site-assistant-feedback, "Country from a local lookup only")."""

import logging

import pytest

from app.services import geoip


class StubReader:
    def __init__(self, records: dict):
        self.records = records

    def get(self, ip_address: str):
        if ip_address == "not-an-ip":
            raise ValueError("bad address")
        return self.records.get(ip_address)


@pytest.fixture(autouse=True)
def _reset_reader():
    yield
    geoip.set_reader(None)


def test_known_ip_maps_to_country_code():
    geoip.set_reader(StubReader({"203.0.113.7": {"country": {"iso_code": "de"}}}))
    assert geoip.country_for("203.0.113.7") == "DE"


@pytest.mark.parametrize(
    ("records", "ip"),
    [
        ({}, "198.51.100.1"),
        ({"198.51.100.1": {"continent": {"code": "EU"}}}, "198.51.100.1"),
        ({"198.51.100.1": {"country": {"iso_code": "ZZZ"}}}, "198.51.100.1"),
        ({}, "not-an-ip"),
    ],
    ids=["no-match", "no-country", "bad-code", "invalid-address"],
)
def test_unknown_lookups_return_none(records, ip):
    geoip.set_reader(StubReader(records))
    assert geoip.country_for(ip) is None


def test_missing_database_logs_one_warning_and_returns_none(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        geoip.open_reader(str(tmp_path / "absent.mmdb"))
    assert geoip.country_for("203.0.113.7") is None
    assert geoip.country_for("198.51.100.1") is None
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "geoip_database_missing" in warnings[0].getMessage()


def test_unreadable_database_returns_none(tmp_path):
    junk = tmp_path / "junk.mmdb"
    junk.write_bytes(b"not a maxmind database")
    geoip.open_reader(str(junk))
    assert geoip.country_for("203.0.113.7") is None
