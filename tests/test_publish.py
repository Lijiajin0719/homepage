import subprocess
from pathlib import Path

import pytest

from app import create_app

ROOT = Path(__file__).resolve().parent.parent


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "content.json").write_text(
        (ROOT / "content.json").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "assets" / "images").mkdir(parents=True)
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@t.t")
    _git(tmp_path, "config", "user.name", "t")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "init")
    app = create_app(tmp_path)
    app.config["ADMIN_TOKEN"] = "tok"
    app.testing = True
    return tmp_path, app.test_client()


def test_status_reports_clean_tree(repo):
    root, client = repo
    data = client.get("/api/status", headers={"X-Admin-Token": "tok"}).get_json()
    assert data["files"] == []
    assert data["remote_has_credentials"] is False


def test_status_flags_embedded_credentials(repo):
    root, client = repo
    _git(root, "remote", "add", "origin", "https://user:token@github.com/a/b.git")
    data = client.get("/api/status", headers={"X-Admin-Token": "tok"}).get_json()
    assert data["remote_has_credentials"] is True


def test_publish_refuses_embedded_credentials(repo):
    root, client = repo
    _git(root, "remote", "add", "origin", "https://user:token@github.com/a/b.git")
    resp = client.post("/api/publish", headers={"X-Admin-Token": "tok"})
    assert resp.status_code == 400
    assert "凭据" in resp.get_json()["message"]


def test_publish_without_remote_reports_missing_origin(repo):
    root, client = repo
    resp = client.post("/api/publish", headers={"X-Admin-Token": "tok"})
    assert resp.status_code == 400
    assert "origin" in resp.get_json()["message"].lower()


def test_preview_lists_changed_files(repo):
    root, client = repo
    (root / "content.json").write_text(
        (root / "content.json").read_text(encoding="utf-8").replace("李佳津", "李佳津改"),
        encoding="utf-8")
    data = client.post("/api/publish/preview", headers={"X-Admin-Token": "tok"}).get_json()
    assert any("content.json" in f for f in data["files"])
