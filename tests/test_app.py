import json
from pathlib import Path

import pytest

from app import create_app

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client(tmp_path):
    (tmp_path / "content.json").write_text(
        (ROOT / "content.json").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "assets" / "images").mkdir(parents=True)
    app = create_app(tmp_path)
    app.config["ADMIN_TOKEN"] = "test-token"
    app.testing = True
    return app.test_client()


def test_api_requires_token(client):
    assert client.get("/api/content").status_code == 403


def test_api_accepts_header_token(client):
    resp = client.get("/api/content", headers={"X-Admin-Token": "test-token"})
    assert resp.status_code == 200
    assert "profile" in resp.get_json()


def test_put_rejects_invalid_content(client):
    resp = client.put("/api/content", json={"site": {}},
                      headers={"X-Admin-Token": "test-token"})
    assert resp.status_code == 400
    assert resp.get_json()["errors"]


def test_put_creates_backup_and_writes(client, tmp_path):
    payload = json.loads((tmp_path / "content.json").read_text(encoding="utf-8"))
    payload["profile"]["name"]["zh"] = "测试"
    resp = client.put("/api/content", json=payload, headers={"X-Admin-Token": "test-token"})
    assert resp.status_code == 200
    assert (tmp_path / ".backups").exists()
    assert json.loads((tmp_path / "content.json").read_text(encoding="utf-8"))["profile"]["name"]["zh"] == "测试"


def test_backup_restore(client, tmp_path):
    original = json.loads((tmp_path / "content.json").read_text(encoding="utf-8"))
    payload = json.loads(json.dumps(original))
    payload["profile"]["name"]["zh"] = "改过了"
    client.put("/api/content", json=payload, headers={"X-Admin-Token": "test-token"})
    backups = client.get("/api/backups", headers={"X-Admin-Token": "test-token"}).get_json()["backups"]
    assert backups
    name = backups[0]["name"]
    resp = client.post(f"/api/backups/{name}/restore", headers={"X-Admin-Token": "test-token"})
    assert resp.status_code == 200
    restored = json.loads((tmp_path / "content.json").read_text(encoding="utf-8"))
    assert restored["profile"]["name"]["zh"] == original["profile"]["name"]["zh"]


def test_upload_rejects_non_image(client):
    import io
    resp = client.post("/api/upload", data={"file": (io.BytesIO(b"not an image"), "x.txt")},
                       headers={"X-Admin-Token": "test-token"}, content_type="multipart/form-data")
    assert resp.status_code == 400


def test_upload_accepts_png(client, tmp_path):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), "red").save(buf, format="PNG")
    buf.seek(0)
    resp = client.post("/api/upload", data={"file": (buf, "My Photo.PNG")},
                       headers={"X-Admin-Token": "test-token"}, content_type="multipart/form-data")
    assert resp.status_code == 200
    assert resp.get_json()["path"].startswith("assets/images/")


# --- Ruling 33：SVG 可内含 <script>，上传后会在站点同源下执行，必须拒绝 ---

def test_upload_rejects_svg(client, tmp_path):
    import io
    payload = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
    resp = client.post("/api/upload", data={"file": (io.BytesIO(payload), "x.svg")},
                       headers={"X-Admin-Token": "test-token"}, content_type="multipart/form-data")
    assert resp.status_code == 400
    assert list((tmp_path / "assets" / "images").iterdir()) == []


# --- Ruling 37：被 content.json 引用的图片不能删，否则站点构建失败且无法找回 ---

def test_delete_rejects_referenced_image(client, tmp_path):
    name = "used.png"
    target = tmp_path / "assets" / "images" / name
    target.write_bytes(b"fake")
    content_file = tmp_path / "content.json"
    data = json.loads(content_file.read_text(encoding="utf-8"))
    data["profile"]["avatar"] = f"assets/images/{name}"
    content_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    resp = client.delete(f"/api/images/{name}", headers={"X-Admin-Token": "test-token"})
    assert resp.status_code == 409
    assert "profile.avatar" in resp.get_json()["message"]
    assert target.exists()
