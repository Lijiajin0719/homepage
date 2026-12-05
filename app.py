#!/usr/bin/env python3
"""个人主页本地管理后台。

只监听 127.0.0.1；所有 /api/* 需要 token；写接口校验同源。
"""
from __future__ import annotations

import hashlib
import io
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

from flask import (Flask, jsonify, make_response, render_template, request,
                   send_from_directory)

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sitekit.content import load_content, validate  # noqa: E402
from sitekit.render import render_site  # noqa: E402
from sitekit.checks import check_site  # noqa: E402
from sitekit.seo import robots_txt, sitemap_xml  # noqa: E402

# Ruling 33：SVG 可以内含 <script>。上传的 SVG 会被提交并发布到 GitHub Pages，
# 在站点同源下执行脚本，所以这里整体不收 svg（mimetype 与后缀两处都不收）。
ALLOWED_MIME = {"image/jpeg", "image/png", "image/gif", "image/webp"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp"}

# Ruling 34：PIL 由扩展名推断保存格式，统一存成 .png 会把 JPEG 无损重编码成 PNG
# （体积反而变大）。改为按 Image.open() 得到的 img.format 决定扩展名与保存格式。
FORMAT_EXT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif"}

MAX_UPLOAD = 8 * 1024 * 1024
MAX_EDGE = 2400
BACKUP_KEEP = 20

# Ruling 40：简报的 ^https://[^/]*@ 漏掉 http://user:pass@host。
CREDENTIAL_RE = re.compile(r"^https?://[^/]*@")
SAFE_NAME_RE = re.compile(r"[^a-z0-9]+")

# 本机 Python 的 mimetypes 认不出 .webp（guess_type 返回 None），客户端不显式带
# part Content-Type 时上传会被判成 application/octet-stream 而被 ALLOWED_MIME 拒掉，
# Ruling 34 的 WEBP 分支就成了死代码。补一条映射即可，svg 不在 ALLOWED_MIME 里，
# 补了也不会放行 SVG。
mimetypes.add_type("image/webp", ".webp")


def _slugify(name: str) -> str:
    stem = Path(name).stem.lower()
    return SAFE_NAME_RE.sub("-", stem).strip("-") or "image"


def _find_refs(node, target: str, path: str = "", out: list[str] | None = None) -> list[str]:
    """递归遍历 content，收集所有「值恰好等于 target」的字段路径。"""
    if out is None:
        out = []
    if isinstance(node, dict):
        for key, value in node.items():
            _find_refs(value, target, f"{path}.{key}" if path else key, out)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            _find_refs(value, target, f"{path}[{i}]", out)
    elif isinstance(node, str) and node == target:
        out.append(path)
    return out


def create_app(root: Path) -> Flask:
    app = Flask(__name__, template_folder=str(root / "templates"))
    app.config["ROOT"] = root
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD + 1024
    app.config["ADMIN_TOKEN"] = os.environ.get("ADMIN_TOKEN") or secrets.token_urlsafe(32)

    content_file = root / "content.json"
    backups_dir = root / ".backups"
    images_dir = root / "assets" / "images"
    stamp_file = root / ".build-stamp"

    # ---------- 鉴权 ----------
    @app.before_request
    def _guard():
        token = app.config["ADMIN_TOKEN"]
        supplied = (request.headers.get("X-Admin-Token")
                    or request.args.get("token")
                    or request.cookies.get("admin_token"))
        if supplied != token:
            return jsonify({"status": "error", "message": "未授权"}), 403
        if request.method in ("POST", "PUT", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and origin != f"http://{request.host}":
                return jsonify({"status": "error", "message": "跨源请求被拒绝"}), 403
        return None

    # ---------- 读写 ----------
    def _read() -> dict:
        return load_content(content_file)

    def _content_sha() -> str:
        return hashlib.sha256(content_file.read_bytes()).hexdigest()

    def _atomic_write(data: dict) -> None:
        """临时文件 + os.replace：中途失败不会留下半截 content.json。"""
        tmp = content_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, content_file)

    def _backup() -> str:
        """把当前 content.json 备份一份，返回备份文件名。

        Ruling 36：文件名带毫秒，time.strftime('%Y%m%d-%H%M%S') 在同一秒内保存
        两次会互相覆盖。极端情况下同一毫秒内仍会撞名，再补一个 -N 后缀兜底。
        """
        backups_dir.mkdir(exist_ok=True)
        now = time.time()
        base = (f"content-{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}"
                f"-{int(now * 1000) % 1000:03d}")
        name = f"{base}.json"
        n = 1
        while (backups_dir / name).exists():
            name = f"{base}-{n}.json"
            n += 1
        (backups_dir / name).write_text(content_file.read_text(encoding="utf-8"), encoding="utf-8")
        files = sorted(backups_dir.glob("content-*.json"))
        for old in files[:-BACKUP_KEEP]:
            old.unlink()
        return name

    def _build_fresh() -> bool:
        """/api/status 与 /api/publish/preview 共用的构建新鲜度判定。"""
        if not (stamp_file.exists() and content_file.exists()):
            return False
        try:
            recorded = json.loads(stamp_file.read_text(encoding="utf-8")).get("content_sha256")
        except (OSError, ValueError):
            return False
        return recorded == _content_sha()

    @app.get("/api/content")
    def api_get_content():
        return jsonify(_read())

    @app.put("/api/content")
    def api_put_content():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"status": "error", "message": "请求体必须是 JSON 对象"}), 400
        try:
            errors = validate(data)
        except Exception as exc:  # 结构离谱到 validate 自己都崩了（500 → 400）
            return jsonify({"status": "error", "errors": [f"内容结构无法解析：{exc}"]}), 400
        if errors:
            return jsonify({"status": "error", "errors": errors}), 400
        name = _backup()
        _atomic_write(data)
        return jsonify({"status": "ok", "backup": name})

    @app.get("/api/backups")
    def api_backups():
        backups_dir.mkdir(exist_ok=True)
        items = [{"name": p.name, "mtime": p.stat().st_mtime}
                 for p in sorted(backups_dir.glob("content-*.json"), reverse=True)]
        return jsonify({"status": "ok", "backups": items})

    @app.post("/api/backups/<name>/restore")
    def api_restore(name: str):
        if "/" in name or "\\" in name or not name.startswith("content-"):
            return jsonify({"status": "error", "message": "非法备份名"}), 400
        src = backups_dir / name
        if not src.is_file():
            return jsonify({"status": "error", "message": "备份不存在"}), 404
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return jsonify({"status": "error", "message": f"备份无法读取：{exc}"}), 400
        try:
            errors = validate(data)
        except Exception as exc:
            return jsonify({"status": "error", "errors": [f"备份结构无法解析：{exc}"]}), 400
        if errors:
            return jsonify({"status": "error", "errors": errors}), 400
        # Ruling 35：回滚本身也要可逆——先把「当前」内容备份一份，再原子写。
        # 简报直接 _write(data) 覆盖，用户回滚后才发现想要的是刚才那版就找不回来了。
        backup = _backup()
        _atomic_write(data)
        return jsonify({"status": "ok", "backup": backup})

    # ---------- 构建 ----------
    @app.post("/api/build")
    def api_build():
        content = _read()
        render_site(root, content)
        (root / "sitemap.xml").write_text(sitemap_xml(content), encoding="utf-8")
        (root / "robots.txt").write_text(robots_txt(content), encoding="utf-8")
        # 写 .build-stamp：否则 /api/status 的 build_fresh 永远是 False
        # （简报漏了这一行，Ruling 38 的 build_fresh 就没有意义了）。
        stamp_file.write_text(json.dumps({"content_sha256": _content_sha()}), encoding="utf-8")
        report = check_site(root, content)
        return jsonify({"status": "ok" if not report.errors else "error",
                        "errors": report.errors, "warnings": report.warnings})

    # ---------- 图片 ----------
    @app.get("/api/images")
    def api_images():
        images_dir.mkdir(parents=True, exist_ok=True)
        files = sorted(p.name for p in images_dir.iterdir()
                       if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)
        return jsonify({"status": "ok", "images": files})

    @app.post("/api/upload")
    def api_upload():
        file = request.files.get("file")
        if not file or not file.filename:
            return jsonify({"status": "error", "message": "没有文件"}), 400
        if file.mimetype not in ALLOWED_MIME:
            return jsonify({"status": "error", "message": f"不支持的类型：{file.mimetype}"}), 400
        raw = file.read()
        if len(raw) > MAX_UPLOAD:
            return jsonify({"status": "error", "message": "文件超过 8MB"}), 400

        from PIL import Image, UnidentifiedImageError

        try:
            img = Image.open(io.BytesIO(raw))
            fmt = img.format
            if not fmt or fmt not in FORMAT_EXT:
                # Ruling 34：img.format 为 None 或不在白名单里 → 400。
                return jsonify({"status": "error",
                                "message": f"不支持的图片格式：{fmt or '无法识别'}"}), 400
            img.thumbnail((MAX_EDGE, MAX_EDGE))
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            if fmt == "JPEG" and img.mode != "RGB":
                img = img.convert("RGB")
            images_dir.mkdir(parents=True, exist_ok=True)
            name = f"{_slugify(file.filename)}-{int(time.time())}{FORMAT_EXT[fmt]}"
            # convert() 返回新对象，.format 会变成 None，所以格式必须显式传。
            img.save(images_dir / name, format=fmt, optimize=True)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            return jsonify({"status": "error", "message": f"图片无法处理：{exc}"}), 400
        return jsonify({"status": "ok", "path": f"assets/images/{name}"})

    @app.delete("/api/images/<name>")
    def api_delete_image(name: str):
        if "/" in name or "\\" in name:
            return jsonify({"status": "error", "message": "非法文件名"}), 400
        target = images_dir / name
        if not target.is_file():
            return jsonify({"status": "error", "message": "文件不存在"}), 404
        # Ruling 37：图片被 content.json 引用时删不得——文件删掉后站点会构建失败，
        # 而且已经找不回来了。先递归找出所有引用它字段路径，409 并把路径告诉用户。
        rel = f"assets/images/{name}"
        try:
            content = _read()
        except (OSError, ValueError):
            content = {}
        refs = _find_refs(content, rel)
        if refs:
            return jsonify({"status": "error",
                            "message": f"图片仍被内容引用，不能删除：{'、'.join(refs)}"}), 409
        target.unlink()
        return jsonify({"status": "ok"})

    # ---------- git（Ruling 41：按 Step 3 的闭包实现，Interfaces 段作废）----------
    def run_git(*args: str) -> tuple[int, str, str]:
        proc = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        # 只去尾部空白：简报的 .strip() 会吃掉 `git status --porcelain` 行首的
        # 状态码空格（" M content.json" → "M content.json"），让 line[3:] 少切一个
        # 字符，变成 "ontent.json"。
        return proc.returncode, proc.stdout.rstrip(), proc.stderr.strip()

    def _remote_url() -> str:
        code, out, _ = run_git("remote", "get-url", "origin")
        return out if code == 0 else ""

    def _current_branch() -> str:
        code, out, _ = run_git("rev-parse", "--abbrev-ref", "HEAD")
        if code != 0 or not out or out == "HEAD":  # 空仓库或游离 HEAD
            return ""
        return out

    @app.get("/api/status")
    def api_status():
        _, out, _ = run_git("status", "--porcelain")
        files = [line for line in out.splitlines() if line]
        remote = _remote_url()
        return jsonify({
            "status": "ok",
            "files": files,
            "remote": remote,
            "remote_has_credentials": bool(CREDENTIAL_RE.match(remote)),
            "build_fresh": _build_fresh(),
        })

    @app.post("/api/publish/preview")
    def api_publish_preview():
        _, out, _ = run_git("status", "--porcelain")
        files = [line[3:] for line in out.splitlines() if line]
        _, diff, _ = run_git("diff", "--stat")
        # Ruling 38：额外带上 build_fresh，前端据此提示「先构建再发布」。
        return jsonify({"status": "ok", "files": files, "diff_stat": diff,
                        "build_fresh": _build_fresh()})

    @app.post("/api/publish")
    def api_publish():
        # ① 没有 origin
        remote = _remote_url()
        if not remote:
            return jsonify({"status": "error", "message": "没有配置 origin 远程仓库"}), 400
        # ② 远程地址内嵌凭据
        if CREDENTIAL_RE.match(remote):
            return jsonify({"status": "error",
                            "message": "远程地址内嵌了凭据，请改用 SSH 或凭据管理器后再发布"}), 400
        # ③ Ruling 38：任何 git 动作之前先构建 + 校验，否则会把过期的 HTML 推上线。
        content = _read()
        render_site(root, content)
        (root / "sitemap.xml").write_text(sitemap_xml(content), encoding="utf-8")
        (root / "robots.txt").write_text(robots_txt(content), encoding="utf-8")
        stamp_file.write_text(json.dumps({"content_sha256": _content_sha()}), encoding="utf-8")
        report = check_site(root, content)
        if report.errors:
            return jsonify({"status": "error", "errors": report.errors,
                            "warnings": report.warnings,
                            "message": "构建校验未通过，未提交也未推送，请先修复后重试"}), 400

        # Ruling 39：发布用当前分支，不写死 main。
        branch = _current_branch()
        if not branch:
            return jsonify({"status": "error",
                            "message": "无法确定当前分支，请先检出分支后再发布"}), 400

        steps: list[dict] = []

        def step(name: str, *args: str) -> bool:
            code, out, err = run_git(*args)
            steps.append({"step": name, "code": code, "stdout": out, "stderr": err})
            return code == 0

        if not step("fetch", "fetch", "origin"):
            return jsonify({"status": "error", "steps": steps,
                            "message": "fetch 失败，请检查网络与凭据"}), 500

        # 本地新分支还没有 origin/<branch>：跳过 rebase，也跳过「没有改动」判断。
        has_upstream = run_git("rev-parse", "--verify", "--quiet",
                               f"origin/{branch}")[0] == 0

        _, porcelain, _ = run_git("status", "--porcelain")
        dirty = bool(porcelain.strip())
        if dirty:
            step("add", "add", "-A")
            if not step("commit", "commit", "-m", "内容更新 - 后台发布"):
                return jsonify({"status": "error", "steps": steps, "message": "提交失败"}), 500
        else:
            ahead = "1"
            if has_upstream:
                _, ahead, _ = run_git("rev-list", "--count", f"origin/{branch}..HEAD")
            if ahead.strip() == "0":
                return jsonify({"status": "ok", "steps": steps,
                                "message": "没有需要发布的改动"})
            steps.append({"step": "commit", "code": 0,
                          "stdout": "工作区干净，跳过提交", "stderr": ""})

        if has_upstream and not step("rebase", "rebase", f"origin/{branch}"):
            run_git("rebase", "--abort")
            _, conflicts, _ = run_git("diff", "--name-only", "--diff-filter=U")
            return jsonify({"status": "error", "steps": steps,
                            "conflicts": [c for c in conflicts.splitlines() if c],
                            "message": "与远程冲突，已放弃变基并恢复原状，请先手动处理冲突"}), 409

        if not step("push", "push", "-u", "origin", branch):
            return jsonify({"status": "error", "steps": steps,
                            "message": "推送被拒绝，请查看步骤日志"}), 500

        return jsonify({"status": "ok", "steps": steps,
                        "message": "已发布，GitHub Pages 约需 1–2 分钟生效"})

    # ---------- 静态 ----------
    @app.get("/")
    def admin_page():
        # Ruling 1：_guard 读 admin_token cookie，但没有任何地方写它，后台会 403 全部接口。
        # 这里做 token bootstrap：?token= 正确才下发 cookie 并渲染外壳，否则 403。
        token = app.config["ADMIN_TOKEN"]
        if request.args.get("token") != token:
            return jsonify({"status": "error", "message": "未授权"}), 403
        resp = make_response(render_template("admin.html"))
        resp.set_cookie("admin_token", token, httponly=True, samesite="Strict")
        return resp

    @app.get("/admin/<path:filename>")
    def admin_static(filename: str):
        # admin/ 目录在 T10 之前不存在，此时 send_from_directory 自然 404。
        return send_from_directory(root / "admin", filename)

    @app.get("/assets/<path:filename>")
    def assets(filename: str):
        return send_from_directory(root / "assets", filename)

    return app


if __name__ == "__main__":
    application = create_app(ROOT)
    token = application.config["ADMIN_TOKEN"]
    (ROOT / ".admin-token").write_text(token, encoding="utf-8")
    print(f"后台已启动： http://127.0.0.1:5000/?token={token}")
    application.run(host="127.0.0.1", port=5000, debug=False)
