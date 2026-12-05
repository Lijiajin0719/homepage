import shutil
import subprocess
from pathlib import Path

import pytest

from app import create_app

ROOT = Path(__file__).resolve().parent.parent

# I5：写方法现在必须带 Origin 且等于 http://{request.host}。
# Flask test client 的 Host 默认是 localhost，所以固定用 http://localhost。
ORIGIN = {"Origin": "http://localhost"}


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


def test_publish_does_not_block_embedded_credentials(repo):
    """内嵌凭据只提示、不拦截：发布必须能走完，除非网络或校验失败。"""
    root, client = repo
    _git(root, "remote", "add", "origin", "https://user:token@github.com/a/b.git")
    resp = client.post("/api/publish", headers={"X-Admin-Token": "tok", **ORIGIN})
    data = resp.get_json()
    # 沙箱缺头像等资源，构建校验会挡下；关键是它已经越过凭据闸门进入了构建。
    assert "凭据" not in (data.get("message") or "")
    assert data.get("errors") or data.get("steps") or data.get("status") == "ok"


def test_publish_without_remote_reports_missing_origin(repo):
    root, client = repo
    resp = client.post("/api/publish", headers={"X-Admin-Token": "tok", **ORIGIN})
    assert resp.status_code == 400
    assert "origin" in resp.get_json()["message"].lower()


def test_preview_lists_changed_files(repo):
    root, client = repo
    (root / "content.json").write_text(
        (root / "content.json").read_text(encoding="utf-8").replace("李佳津", "李佳津改"),
        encoding="utf-8")
    data = client.post("/api/publish/preview",
                       headers={"X-Admin-Token": "tok", **ORIGIN}).get_json()
    assert any("content.json" in f for f in data["files"])


# --- I2：/api/status 不能把远程凭据送进浏览器 ---

def test_status_masks_embedded_credentials(repo):
    root, client = repo
    _git(root, "remote", "add", "origin",
         "https://user:SECRETTOKEN@github.com/a/b.git")
    data = client.get("/api/status", headers={"X-Admin-Token": "tok"}).get_json()
    assert "SECRETTOKEN" not in data["remote"]
    assert "user" not in data["remote"]
    # 主机与路径保留，只去掉凭据段
    assert data["remote"] == "https://***@github.com/a/b.git"
    assert data["remote_has_credentials"] is True


# --- Ruling 59：冲突清单必须在 rebase --abort 之前取，否则恒为空 ---

def _seed(root: Path) -> None:
    """把内容与静态资源铺进临时目录，让 /api/publish 的构建校验能通过。"""
    root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "content.json", root / "content.json")
    for sub in ("assets", "css", "js"):
        shutil.copytree(ROOT / sub, root / sub)


def test_publish_reports_conflicts_and_restores_worktree(tmp_path):
    # 两个本地仓库：一个当 origin，一个当工作副本。全程不联网。
    upstream = tmp_path / "upstream"
    _seed(upstream)
    _git(upstream, "init", "-q", "-b", "main")
    _git(upstream, "config", "user.email", "t@t.t")
    _git(upstream, "config", "user.name", "t")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-q", "-m", "init")

    work = tmp_path / "work"
    _git(tmp_path, "clone", "-q", str(upstream), str(work))
    _git(work, "config", "user.email", "t@t.t")
    _git(work, "config", "user.name", "t")

    # 两侧改 content.json 的同一行 → rebase 必然冲突
    text = (upstream / "content.json").read_text(encoding="utf-8")
    assert "李佳津" in text
    (upstream / "content.json").write_text(
        text.replace("李佳津", "上游改", 1), encoding="utf-8")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "-q", "-m", "upstream change")

    (work / "content.json").write_text(
        text.replace("李佳津", "本地改", 1), encoding="utf-8")

    app = create_app(work)
    app.config["ADMIN_TOKEN"] = "tok"
    app.testing = True
    client = app.test_client()

    resp = client.post("/api/publish", headers={"X-Admin-Token": "tok", **ORIGIN})
    assert resp.status_code == 409, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["conflicts"], body
    assert any("content.json" in c for c in body["conflicts"])

    # abort 之后工作区必须完全恢复：没有 rebase 残留、树是干净的
    git_dir = Path(_git(work, "rev-parse", "--absolute-git-dir").stdout.strip())
    assert not (git_dir / "rebase-merge").exists()
    assert not (git_dir / "rebase-apply").exists()
    assert _git(work, "status", "--porcelain").stdout.strip() == ""
    assert "本地改" in (work / "content.json").read_text(encoding="utf-8")

