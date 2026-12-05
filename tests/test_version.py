import json
import re
from pathlib import Path

from app.version import MIN_CLIENT_BUILD, VERSION, parse
from scripts import check_version

ROOT = Path(__file__).resolve().parent.parent


def test_versions_agree():
    assert check_version.main([]) == 0
    client = (ROOT / "static/js/version.js").read_text()
    assert re.search(r'CLIENT_BUILD = "([^"]+)"', client).group(1) == VERSION
    assert json.loads((ROOT / "static/changelog.json").read_text())[0]["version"] == VERSION
    assert parse(MIN_CLIENT_BUILD) <= parse(VERSION)


def test_deploy_configs_match():
    railway = json.loads((ROOT / "railway.json").read_text())
    procfile = (ROOT / "Procfile").read_text().strip()
    assert procfile == f"web: {railway['deploy']['startCommand']}"
    assert "--no-proxy-headers" in procfile and "--workers" not in procfile
    assert railway["build"]["builder"] == "RAILPACK"
    assert railway["deploy"]["healthcheckPath"] == "/health/live"
    assert railway["deploy"]["healthcheckTimeout"] == 300
    assert railway["deploy"]["restartPolicyType"] == "ON_FAILURE"
