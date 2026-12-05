import json
import subprocess
from pathlib import Path

import pytest

from app.version import MIN_CLIENT_BUILD, VERSION, parse
from core.template_version import TEMPLATE_VERSION
from scripts import check_version

ROOT = Path(__file__).resolve().parent.parent


def test_versions_agree():
    assert check_version.main([]) == 0
    assert json.loads((ROOT / "static/app/changelog.json").read_text())[0]["version"] == VERSION
    assert json.loads((ROOT / "core/changelog.json").read_text())[0]["version"] == TEMPLATE_VERSION
    assert parse(MIN_CLIENT_BUILD) <= parse(VERSION)


def test_deploy_configs_match():
    railway = json.loads((ROOT / "railway.json").read_text())
    procfile = (ROOT / "Procfile").read_text().strip()
    assert procfile == f"web: {railway['deploy']['startCommand']}"
    assert "--no-proxy-headers" in procfile and "--workers" not in procfile
    assert "app.main:app" in procfile
    assert railway["build"]["builder"] == "RAILPACK"
    assert railway["deploy"]["healthcheckPath"] == "/health/live"
    assert railway["deploy"]["healthcheckTimeout"] == 300
    assert railway["deploy"]["restartPolicyType"] == "ON_FAILURE"


# --- the bump rules, on a scratch repository --------------------------------------

def _changelog(version):
    return json.dumps([{"version": version, "date": "2026-01-01", "changes": ["x"]}])


def _write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def _versions(app="0.1.0", template="1.0.0", is_template=True):
    return {
        "app.json": json.dumps({"is_template": is_template}),
        "app/version.py": f'VERSION = "{app}"\nMIN_CLIENT_BUILD = "0.1.0"\n',
        "static/app/changelog.json": _changelog(app),
        "core/template_version.py": f'TEMPLATE_VERSION = "{template}"\n',
        "core/changelog.json": _changelog(template),
    }


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    _write(tmp_path, {**_versions(), "core/x.py": "1", "README.md": "r"})
    git("add", "-A")
    git("commit", "-qm", "template 1.0.0")

    def stage(files):
        _write(tmp_path, files)
        git("add", "-A")
        return check_version.main(["--staged"], root=tmp_path)

    stage.git = git
    return stage


def test_template_core_change_needs_template_bump(repo):
    assert repo({"core/x.py": "2"}) == 1
    assert repo(_versions(template="1.0.1")) == 0


def test_template_tooling_change_needs_template_bump(repo):
    assert repo({"scripts/tool.py": "x"}) == 1


def test_docs_only_change_needs_no_bump(repo):
    assert repo({"README.md": "new"}) == 0


def test_creating_an_app_needs_no_bump_then_app_changes_do(repo):
    assert repo({**_versions(is_template=False), "app/routes.py": "x"}) == 0
    repo.git("commit", "-qm", "start app")
    assert repo({"core/x.py": "template update merged"}) == 1
    assert repo(_versions(app="0.1.1", is_template=False)) == 0


def test_changelog_must_lead_with_the_version(repo):
    files = _versions(template="1.0.1")
    files["core/changelog.json"] = _changelog("1.0.0")
    assert repo({**files, "core/x.py": "3"}) == 1


def test_base_mode_compares_with_a_ref(repo, tmp_path):
    repo.git("checkout", "-qb", "feature")
    _write(tmp_path, {"core/x.py": "4"})
    repo.git("commit", "-qam", "change without bump")
    assert check_version.main(["--base", "main"], root=tmp_path) == 1
    _write(tmp_path, _versions(template="1.1.0"))
    repo.git("commit", "-qam", "bump")
    assert check_version.main(["--base", "main"], root=tmp_path) == 0
