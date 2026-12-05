"""railway.json is the written record; Railway's stored settings are the truth.

The snapshot tests compare every committed export in deploy/railway-settings/
with railway.json. Create them with `scripts/railway_settings.py export`.
The remaining tests check the comparison and export logic itself.
"""

import copy
import json
import warnings

import pytest

from scripts import railway_settings as rs

EXPECTED = rs.load_expected()


def good_snapshot(env="testing"):
    names = ["APP_ENV", "SESSION_SIGNING_KEY", "FIELD_ENCRYPTION_KEY", "BACKUP_ENCRYPTION_KEY",
             "RAILWAY_DEPLOYMENT_OVERLAP_SECONDS", "RAILWAY_DEPLOYMENT_DRAINING_SECONDS", "TRUSTED_PROXIES"]
    return {
        "environment": env,
        "source": "manual",
        "settings": dict(EXPECTED["settings"]),
        "variables": {
            "names": sorted(names + (["ENABLE_TEST_RESET"] if env == "testing" else [])),
            "values": {"APP_ENV": env, **EXPECTED["variable_values"]},
        },
    }


# --- committed snapshots ------------------------------------------------------

@pytest.mark.parametrize("path", rs.snapshot_paths() or [None], ids=lambda p: p.name if p else "none")
def test_committed_snapshot_matches_railway_json(path):
    if path is None:
        pytest.skip("no Railway settings snapshots yet: run scripts/railway_settings.py export --env <env>")
    snapshot = json.loads(path.read_text())
    assert path.stem == snapshot["environment"]
    drift, unverified = rs.compare(EXPECTED, snapshot)
    for line in unverified:
        warnings.warn(f"UNVERIFIED {line}", stacklevel=1)
    assert drift == []


# --- comparison logic ----------------------------------------------------------

@pytest.mark.parametrize("env", rs.ENVIRONMENTS)
def test_matching_snapshot_has_no_drift(env):
    assert rs.compare(EXPECTED, good_snapshot(env)) == ([], [])


@pytest.mark.parametrize("mutate, expect", [
    (lambda s: s["settings"].update(startCommand="uvicorn app.main:app --workers 2"), "startCommand"),
    (lambda s: s["settings"].update(startCommand=None), "startCommand is not set"),
    (lambda s: s["settings"].update(healthcheckPath="/health/ready"), "healthcheckPath"),
    (lambda s: s["settings"].update(healthcheckTimeout=100), "healthcheckTimeout"),
    (lambda s: s["settings"].update(restartPolicyType="ALWAYS"), "restartPolicyType"),
    (lambda s: s["settings"].update(restartPolicyMaxRetries=10), "restartPolicyMaxRetries"),
    (lambda s: s["settings"].update(numReplicas=2), "numReplicas"),
    (lambda s: s["settings"].update(builder="NIXPACKS"), "builder"),
    (lambda s: s["variables"]["names"].remove("FIELD_ENCRYPTION_KEY"), "FIELD_ENCRYPTION_KEY is not set"),
    (lambda s: s["variables"]["names"].append("RAILPACK_PYTHON_VERSION"), "RAILPACK_PYTHON_VERSION"),
    (lambda s: s["variables"]["values"].update(APP_ENV="production"), "APP_ENV"),
    (lambda s: s["variables"]["values"].update(RAILWAY_DEPLOYMENT_OVERLAP_SECONDS="60"), "OVERLAP"),
    (lambda s: s["variables"]["values"].update(SESSION_SIGNING_KEY="x"), "may be secrets"),
])
def test_drift_is_detected(mutate, expect):
    snap = copy.deepcopy(good_snapshot())
    mutate(snap)
    drift, _ = rs.compare(EXPECTED, snap)
    assert any(expect in line for line in drift), drift


def test_testing_only_flags_rejected_elsewhere():
    snap = good_snapshot("production")
    snap["variables"]["names"].append("LOG_PROXY_PEERS")
    drift, _ = rs.compare(EXPECTED, snap)
    assert any("LOG_PROXY_PEERS must only be set on testing" in d for d in drift)


def test_unreadable_fields_are_unverified_not_drift():
    snap = good_snapshot()
    snap["settings"].update(builder=None, healthcheckTimeout=None, numReplicas=None)
    drift, unverified = rs.compare(EXPECTED, snap)
    assert drift == [] and len(unverified) == 3


# --- export -------------------------------------------------------------------

def fake_railway(optional_fields_work: bool):
    def gql(query, variables):
        if "project(id:" in query:
            return {"project": {
                "services": {"edges": [{"node": {"id": "svc1", "name": "pub-golf"}}]},
                "environments": {"edges": [{"node": {"id": "env-t", "name": "testing"}},
                                           {"node": {"id": "env-p", "name": "production"}}]},
            }}
        if "variables(" in query:
            assert variables == {"p": "proj", "e": "env-t", "s": "svc1"}
            return {"variables": {
                "APP_ENV": "testing", "SESSION_SIGNING_KEY": "TOP-SECRET-1",
                "FIELD_ENCRYPTION_KEY": "TOP-SECRET-2", "BACKUP_ENCRYPTION_KEY": "TOP-SECRET-3",
                "RAILWAY_DEPLOYMENT_OVERLAP_SECONDS": "0", "RAILWAY_DEPLOYMENT_DRAINING_SECONDS": "15",
                "ENABLE_TEST_RESET": "1",
            }}
        if "startCommand" in query:
            return {"serviceInstance": {
                "startCommand": EXPECTED["settings"]["startCommand"], "healthcheckPath": "/health/live",
                "numReplicas": 1, "restartPolicyType": "ON_FAILURE", "restartPolicyMaxRetries": 5,
            }}
        for field in rs.OPTIONAL_FIELDS:
            if field in query:
                if not optional_fields_work:
                    raise RuntimeError(f"Cannot query field \"{field}\"")
                return {"serviceInstance": {field: EXPECTED["settings"][field]}}
        raise AssertionError(query)
    return gql


@pytest.mark.parametrize("optional_fields_work", [True, False])
def test_export_never_records_secret_values(optional_fields_work):
    snap = rs.fetch_snapshot(fake_railway(optional_fields_work), "proj", "testing", None)
    text = json.dumps(snap)
    assert "TOP-SECRET" not in text
    assert "SESSION_SIGNING_KEY" in snap["variables"]["names"]
    drift, unverified = rs.compare(EXPECTED, snap)
    assert drift == []
    assert len(unverified) == (0 if optional_fields_work else 2)


def test_leftover_bootstrap_password_is_a_reminder_outside_testing():
    prod = good_snapshot("production")
    prod["variables"]["names"].append("ADMIN_BOOTSTRAP_PASSWORD")
    drift, unverified = rs.compare(EXPECTED, prod)
    assert drift == [] and any("ADMIN_BOOTSTRAP_PASSWORD" in u for u in unverified)
    testing = good_snapshot("testing")
    testing["variables"]["names"].append("ADMIN_BOOTSTRAP_PASSWORD")
    assert rs.compare(EXPECTED, testing) == ([], [])
