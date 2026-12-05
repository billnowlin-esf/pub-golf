#!/usr/bin/env python3
"""Keep Railway's stored service settings and railway.json from drifting apart.

For Pub Golf the settings stored on each Railway service are the source of
truth (the project was created after Railway stopped using railway.json for
new projects). railway.json is the written record of what they should be.

Railway has no dashboard export, so this script builds a snapshot from
Railway's public GraphQL API:

  export --env testing [--service NAME]   write deploy/railway-settings/testing.json
  check  --env testing [--service NAME]   fetch live settings and compare, write nothing
  verify                                  compare every committed snapshot (tests do this too)

export and check need RAILWAY_API_TOKEN (an account or workspace token, sent as
a Bearer token) and RAILWAY_PROJECT_ID in the environment. Never commit the token.

Snapshots never contain secret values. They record setting values, the NAMES
of all service variables, and the values of a short allowlist of non-secret
variables. A snapshot can also be written by hand from the dashboard using the
same format; set "source": "manual".

A field Railway's API does not expose is stored as null and reported as
"unverified: check in the dashboard", not as drift.

Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT_DIR = ROOT / "deploy" / "railway-settings"
API_URL = "https://backboard.railway.com/graphql/v2"
ENVIRONMENTS = ("testing", "staging", "production")

SETTING_FIELDS = ("builder", "startCommand", "healthcheckPath", "healthcheckTimeout",
                  "restartPolicyType", "restartPolicyMaxRetries", "numReplicas")
# Variables whose VALUES may be recorded. Everything else is recorded by name only.
VALUE_ALLOWLIST = frozenset({
    "APP_ENV", "ENABLE_TEST_RESET", "LOG_PROXY_PEERS",
    "RAILWAY_DEPLOYMENT_OVERLAP_SECONDS", "RAILWAY_DEPLOYMENT_DRAINING_SECONDS",
    "BACKUP_INTERVAL_SECONDS", "SESSION_TTL_SECONDS", "LOG_LEVEL", "LOG_RETENTION_DAYS",
})
REQUIRED_VARIABLES = ("APP_ENV", "SESSION_SIGNING_KEY", "FIELD_ENCRYPTION_KEY", "BACKUP_ENCRYPTION_KEY",
                      "RAILWAY_DEPLOYMENT_OVERLAP_SECONDS", "RAILWAY_DEPLOYMENT_DRAINING_SECONDS")
TESTING_ONLY_VARIABLES = ("ENABLE_TEST_RESET", "LOG_PROXY_PEERS")
FORBIDDEN_VARIABLES = ("RAILPACK_PYTHON_VERSION", "NIXPACKS_PYTHON_VERSION")

# null for these means "could not be read", not "not set". builder and
# healthcheckTimeout are not documented API read fields; numReplicas can be
# null when replicas are configured per region.
MAY_BE_UNREADABLE = frozenset({"builder", "healthcheckTimeout", "numReplicas"})

GraphQL = Callable[[str, dict], dict]


# ---------------------------------------------------------------------------
# Comparison (pure functions; unit-tested)
# ---------------------------------------------------------------------------

def load_expected(railway_json: Path = ROOT / "railway.json") -> dict:
    cfg = json.loads(railway_json.read_text())
    deploy = cfg["deploy"]
    return {
        "settings": {
            "builder": cfg["build"]["builder"],
            "startCommand": deploy["startCommand"],
            "healthcheckPath": deploy["healthcheckPath"],
            "healthcheckTimeout": deploy["healthcheckTimeout"],
            "restartPolicyType": deploy["restartPolicyType"],
            "restartPolicyMaxRetries": deploy["restartPolicyMaxRetries"],
            "numReplicas": 1,  # SQLite: one process per volume, always
        },
        "variable_values": {
            "RAILWAY_DEPLOYMENT_OVERLAP_SECONDS": str(int(deploy["overlapSeconds"])),
            "RAILWAY_DEPLOYMENT_DRAINING_SECONDS": str(int(deploy["drainingSeconds"])),
        },
    }


def compare(expected: dict, snapshot: dict) -> tuple[list[str], list[str]]:
    """Return (drift, unverified). Drift is a failure; unverified needs a manual look."""
    drift: list[str] = []
    unverified: list[str] = []
    env = snapshot.get("environment")
    if env not in ENVIRONMENTS:
        return [f"snapshot has unknown environment {env!r}"], []

    settings = snapshot.get("settings", {})
    for name, want in expected["settings"].items():
        have = settings.get(name)
        if have is None and name in MAY_BE_UNREADABLE:
            unverified.append(f"{env}: {name} not readable from Railway; check it is {want!r} in the dashboard")
        elif have is None:
            drift.append(f"{env}: {name} is not set on the service, railway.json says {want!r}")
        elif str(have) != str(want):
            drift.append(f"{env}: {name} is {have!r}, railway.json says {want!r}")

    variables = snapshot.get("variables", {})
    names = set(variables.get("names", []))
    values = variables.get("values", {})

    leaked = set(values) - VALUE_ALLOWLIST
    if leaked:
        drift.append(f"{env}: snapshot records values of non-allowlisted variables {sorted(leaked)}; "
                     "remove them, they may be secrets")
    for name in REQUIRED_VARIABLES:
        if name not in names:
            drift.append(f"{env}: required variable {name} is not set")
    for name in FORBIDDEN_VARIABLES:
        if name in names:
            drift.append(f"{env}: {name} is set; remove it so .python-version is used")
    if env != "testing":
        for name in TESTING_ONLY_VARIABLES:
            if name in names:
                drift.append(f"{env}: {name} must only be set on testing")
    if env != "testing" and "ADMIN_BOOTSTRAP_PASSWORD" in names:
        unverified.append(f"{env}: ADMIN_BOOTSTRAP_PASSWORD is set; remove it once the owner has bootstrapped "
                          "(Admin > Logs shows bootstrap_password_still_set when it is safe to)")
    if "APP_ENV" in values and values["APP_ENV"] != env:
        drift.append(f"{env}: APP_ENV is {values['APP_ENV']!r}")
    for name, want in expected["variable_values"].items():
        if name in names and name in values and str(values[name]).strip() != want:
            drift.append(f"{env}: {name} is {values[name]!r}, railway.json says {want!r}")
    return drift, unverified


def snapshot_paths() -> list[Path]:
    return sorted(SNAPSHOT_DIR.glob("*.json")) if SNAPSHOT_DIR.is_dir() else []


# ---------------------------------------------------------------------------
# Railway API
# ---------------------------------------------------------------------------

def http_graphql(token: str) -> GraphQL:
    def call(query: str, variables: dict) -> dict:
        req = urllib.request.Request(
            API_URL,
            data=json.dumps({"query": query, "variables": variables}).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}",
                     "User-Agent": "pubgolf-settings-check"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"Railway API returned HTTP {exc.code}") from None
        # Railway can answer 200 with an errors array.
        if body.get("errors"):
            raise RuntimeError("; ".join(e.get("message", "?") for e in body["errors"]))
        return body["data"]
    return call


Q_PROJECT = """query($id: String!) { project(id: $id) {
  services { edges { node { id name } } }
  environments { edges { node { id name } } } } }"""
# Documented read fields (docs.railway.com/integrations/api/manage-services).
Q_INSTANCE = """query($s: String!, $e: String!) { serviceInstance(serviceId: $s, environmentId: $e) {
  startCommand healthcheckPath numReplicas restartPolicyType restartPolicyMaxRetries } }"""
# Not documented as read fields. Tried one at a time; null if the API refuses.
OPTIONAL_FIELDS = ("builder", "healthcheckTimeout")
Q_VARIABLES = """query($p: String!, $e: String!, $s: String) {
  variables(projectId: $p, environmentId: $e, serviceId: $s) }"""


def _pick(edges: list[dict], name: str | None, kind: str) -> dict:
    nodes = [e["node"] for e in edges]
    if name is None and len(nodes) == 1:
        return nodes[0]
    for node in nodes:
        if node["name"] == name:
            return node
    raise SystemExit(f"{kind} {name!r} not found; have {[n['name'] for n in nodes]}")


def fetch_snapshot(gql: GraphQL, project_id: str, env: str, service: str | None) -> dict:
    project = gql(Q_PROJECT, {"id": project_id})["project"]
    env_id = _pick(project["environments"]["edges"], env, "environment")["id"]
    svc = _pick(project["services"]["edges"], service, "service")
    ids = {"s": svc["id"], "e": env_id}

    settings = {f: None for f in SETTING_FIELDS}
    settings.update(gql(Q_INSTANCE, ids)["serviceInstance"])
    for field in OPTIONAL_FIELDS:
        try:
            q = f"query($s: String!, $e: String!) {{ serviceInstance(serviceId: $s, environmentId: $e) {{ {field} }} }}"
            settings[field] = gql(q, ids)["serviceInstance"][field]
        except RuntimeError:
            settings[field] = None

    raw = gql(Q_VARIABLES, {"p": project_id, "e": env_id, "s": svc["id"]})["variables"] or {}
    names = sorted(raw)
    values = {k: str(raw[k]) for k in names if k in VALUE_ALLOWLIST}
    del raw  # secret values go no further

    return {
        "environment": env,
        "service": svc["name"],
        "source": "railway-api",
        "exported_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(),
        "settings": {f: settings.get(f) for f in SETTING_FIELDS},
        "variables": {"names": names, "values": values},
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _report(drift: list[str], unverified: list[str]) -> int:
    for line in unverified:
        print(f"UNVERIFIED  {line}")
    for line in drift:
        print(f"DRIFT       {line}", file=sys.stderr)
    if not drift:
        print("OK: no drift" + (" (see UNVERIFIED lines)" if unverified else ""))
    return 1 if drift else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("export", "check"):
        p = sub.add_parser(name)
        p.add_argument("--env", required=True, choices=ENVIRONMENTS)
        p.add_argument("--service", help="service name (optional if the project has one service)")
    sub.add_parser("verify")
    args = parser.parse_args(argv)
    expected = load_expected()

    if args.cmd == "verify":
        paths = snapshot_paths()
        if not paths:
            print(f"no snapshots in {SNAPSHOT_DIR.relative_to(ROOT)}; run: export --env <env>")
            return 1
        drift, unverified = [], []
        for path in paths:
            d, u = compare(expected, json.loads(path.read_text()))
            drift += d
            unverified += u
        return _report(drift, unverified)

    token, project_id = os.environ.get("RAILWAY_API_TOKEN"), os.environ.get("RAILWAY_PROJECT_ID")
    if not token or not project_id:
        print("set RAILWAY_API_TOKEN and RAILWAY_PROJECT_ID", file=sys.stderr)
        return 2
    snap = fetch_snapshot(http_graphql(token), project_id, args.env, args.service)
    if args.cmd == "export":
        SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
        out = SNAPSHOT_DIR / f"{args.env}.json"
        out.write_text(json.dumps(snap, indent=2) + "\n")
        print(f"wrote {out.relative_to(ROOT)}; review and commit it")
    return _report(*compare(expected, snap))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
