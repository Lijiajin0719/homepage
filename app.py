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

from flask import (Flask, abort, jsonify, make_response, redirect,
                   render_template, request, send_from_directory)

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
# 远程认证失败时 git/GitHub 的几种措辞：过期令牌、被撤销的令牌、只读令牌。
AUTH_FAIL_RE = re.compile(
    r"Authentication failed|Invalid username or token|could not read Username"
    r"|Permission to .* denied|refusing to allow", re.IGNORECASE)


def _auth_hint(stderr: str) -> str | None:
    """把认证类失败翻译成一句能照着做的提示；非认证失败返回 None。"""
    if not AUTH_FAIL_RE.search(stderr or ""):
        return None
    return "\n".join([
        "GitHub 认证失败：远程地址里的令牌已失效或没有写权限。",
        "处理方式二选一：",
        "  1) 新建一个带 Contents: Read and write 的令牌，然后执行",
        "     git remote set-url origin https://<用户名>:<新令牌>@github.com/Lijiajin0719/homepage.git",
        "  2) 改用 SSH：git remote set-url origin git@github.com:Lijiajin0719/homepage.git",
        "     （同时需要把公钥加到 GitHub）",
    ])


SAFE_NAME_RE = re.compile(r"[^a-z0-9]+")

# 本机 Python 的 mimetypes 认不出 .webp（guess_type 返回 None），客户端不显式带
# part Content-Type 时上传会被判成 application/octet-stream 而被 ALLOWED_MIME 拒掉，
# Ruling 34 的 WEBP 分支就成了死代码。补一条映射即可，svg 不在 ALLOWED_MIME 里，
# 补了也不会放行 SVG。
mimetypes.add_type("image/webp", ".webp")

# Ruling 62：本机 Windows 的注册表把 .js 映射成 text/plain，Flask 因此以
# Content-Type: text/plain 返回 /admin/*.js——module script 会被浏览器的 MIME
# 校验拦死（整页白屏），没有 nosniff 时理论上还能被嗅探成 HTML。补上标准类型。
# 后台前端仍是经典 <script src> + window.HomepageAdmin 命名空间，本轮不换回 ES module。
mimetypes.add_type("text/javascript", ".js")


def _mask_remote(remote: str) -> str:
    """I2：命中凭据时把 `scheme://user:token@host/path` 掩码成 `scheme://***@host/path`。

    只去掉 CREDENTIAL_RE 匹配到的那一段（user:token@），主机与路径原样保留，
    前端仍能看到「推到哪个仓库」。Ruling 40 只拦了「发布」，没拦「泄漏」——
    /api/status 原样返回 remote，等于把 token 送进浏览器。
    """
    match = CREDENTIAL_RE.match(remote)
    if not match:
        return remote
    scheme = remote[:remote.index("://")]
    return f"{scheme}://***@{remote[match.end():]}"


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
    # jsonify 默认按字母序重排键，会让后台每存一次就把 content.json 整体重排，
    # 产生上千行的假 diff。关掉后 GET/PUT 都保持文件里的原始键序。
    app.json.sort_keys = False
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
        # I4：常量时间比较。逐字符 `!=` 会在首个不同字符处提前返回，
        # 理论上可被时序侧信道逐字节爆破；compare_digest 消除这个差异。
        # 两边都 encode 成 bytes：compare_digest 对 str 只接受 ASCII，
        # ADMIN_TOKEN 里若有非 ASCII 字符会直接抛 TypeError 变成 500。
        if not secrets.compare_digest((supplied or "").encode("utf-8"),
                                      token.encode("utf-8")):
            return jsonify({"status": "error", "message": "未授权"}), 403
        # I5：写方法必须带 Origin 且同源。原来的 `if origin and origin != ...`
        # 在 Origin 缺失时直接放行（fail-open），实测不带 Origin 的 POST 返回 200。
        # 浏览器对非 GET/HEAD 的 fetch 一定会发 Origin，所以这里要求它存在是安全的。
        if request.method in ("POST", "PUT", "DELETE"):
            origin = request.headers.get("Origin")
            if not origin or origin != f"http://{request.host}":
                return jsonify({"status": "error", "message": "跨源请求被拒绝"}), 403
        return None

    # ---------- 读写 ----------
    def _read() -> dict:
        return load_content(content_file)

    def _content_sha() -> str:
        return hashlib.sha256(content_file.read_bytes()).hexdigest()

    def _atomic_write(data: dict) -> None:
        """临时文件 + os.replace：中途失败不会留下半截 content.json。

        I3：异常路径必须清理临时文件。Windows 下目标被编辑器占用时 os.replace
        会失败，残留的 content.json.tmp 会被下一次发布流程的 `git add -A`
        当成正常文件提交进仓库。清理后原样重新抛出，不吞异常。
        """
        tmp = content_file.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
            os.replace(tmp, content_file)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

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
        # M8：只有校验通过才写 .build-stamp。原来的写法在 check_site 之前就落章，
        # 构建被拦（errors 非空）后 /api/status 的 build_fresh 仍然是 true，
        # 前端会误以为产物是新的。顺序改成「先校验，通过才盖章」。
        report = check_site(root, content)
        if not report.errors:
            stamp_file.write_text(json.dumps({"content_sha256": _content_sha()}),
                                  encoding="utf-8")
        return jsonify({"status": "ok" if not report.errors else "error",
                        "errors": report.errors, "warnings": report.warnings})

    # M6：MAX_CONTENT_LENGTH 先于 len(raw) > MAX_UPLOAD 触发，Flask 默认给 413
    # 的 HTML 错误页，前端 resp.json() 会直接抛异常。这里补一个 JSON 错误页。
    @app.errorhandler(413)
    def _too_large(_exc):
        return jsonify({"status": "error", "message": "文件超过 8MB"}), 413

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
            # M9：秒级时间戳在同一秒内上传同名文件会静默覆盖，补毫秒（与备份名同风格）。
            now = time.time()
            name = (f"{_slugify(file.filename)}-"
                    f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}"
                    f"-{int(now * 1000) % 1000:03d}{FORMAT_EXT[fmt]}")
            # convert() 返回新对象，.format 会变成 None，所以格式必须显式传。
            img.save(images_dir / name, format=fmt, optimize=True)
        except Image.DecompressionBombError:
            # I1：DecompressionBombError 直接继承 Exception，不在下面的元组里，
            # 68 字节的 PNG 声称 30000×30000 会变成 500 + 完整 traceback 回给客户端。
            return jsonify({"status": "error", "message": "图片像素数过大，已拒绝"}), 400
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
        has_credentials = bool(CREDENTIAL_RE.match(remote))
        return jsonify({
            "status": "ok",
            "files": files,
            # I2：响应体里绝不出现凭据本体，remote_has_credentials 仍然如实报告。
            "remote": _mask_remote(remote),
            "remote_has_credentials": has_credentials,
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
        # ② 远程地址内嵌凭据：只提示，不拦。用户明确要求「发布必须成功，除非
        #    网络不通」；凭据本来就存在 .git/config 里，git 会正常用它认证。
        warnings: list[str] = []
        if CREDENTIAL_RE.match(remote):
            warnings.append("远程地址内嵌了凭据，能用但不推荐；建议改用 SSH 或凭据管理器")
        # ③ Ruling 38：任何 git 动作之前先构建 + 校验，否则会把过期的 HTML 推上线。
        content = _read()
        render_site(root, content)
        (root / "sitemap.xml").write_text(sitemap_xml(content), encoding="utf-8")
        (root / "robots.txt").write_text(robots_txt(content), encoding="utf-8")
        report = check_site(root, content)
        if report.errors:
            return jsonify({"status": "error", "errors": report.errors,
                            "warnings": report.warnings,
                            "message": "构建校验未通过，未提交也未推送，请先修复后重试"}), 400
        # M8：校验通过才写 .build-stamp，否则被拦的构建也会被标记成「新鲜」。
        stamp_file.write_text(json.dumps({"content_sha256": _content_sha()}),
                              encoding="utf-8")

        # Ruling 39：发布用当前分支，不写死 main。
        branch = _current_branch()
        if not branch:
            return jsonify({"status": "error",
                            "message": "无法确定当前分支，请先检出分支后再发布"}), 400
        # GitHub Pages 只认默认分支：在别的分支上发布能成功，但线上不会更新。
        if branch != "main":
            warnings.append(
                f"当前分支是 {branch}，不是 main；推送会成功，但 GitHub Pages 只在 main 上生效")

        steps: list[dict] = []

        def step(name: str, *args: str) -> bool:
            code, out, err = run_git(*args)
            steps.append({"step": name, "code": code, "stdout": out, "stderr": err})
            return code == 0

        if not step("fetch", "fetch", "origin"):
            hint = _auth_hint(steps[-1]["stderr"]) or "fetch 失败，请检查网络与凭据"
            return jsonify({"status": "error", "steps": steps, "message": hint}), 500

        # 本地新分支还没有 origin/<branch>：跳过 rebase，也跳过「没有改动」判断。
        has_upstream = run_git("rev-parse", "--verify", "--quiet",
                               f"origin/{branch}")[0] == 0

        _, porcelain, _ = run_git("status", "--porcelain")
        dirty = bool(porcelain.strip())
        if dirty:
            if not step("add", "add", "-A"):
                return jsonify({"status": "error", "steps": steps,
                                "message": "暂存改动失败，请查看步骤日志"}), 500
            if not step("commit", "commit", "-m", "内容更新 - 后台发布"):
                return jsonify({"status": "error", "steps": steps, "message": "提交失败"}), 500
        else:
            ahead = "1"
            if has_upstream:
                _, ahead, _ = run_git("rev-list", "--count", f"origin/{branch}..HEAD")
            if ahead.strip() == "0":
                return jsonify({"status": "ok", "steps": steps, "warnings": warnings,
                                "message": "没有需要发布的改动"})
            steps.append({"step": "commit", "code": 0,
                          "stdout": "工作区干净，跳过提交", "stderr": ""})

        if has_upstream and not step("rebase", "rebase", f"origin/{branch}"):
            # Ruling 59：冲突清单必须在 rebase --abort **之前**取。abort 会把工作区
            # 恢复到变基前，冲突标记随之消失，abort 之后再查 --diff-filter=U
            # 永远是空列表。保持用 git diff（不加 --cached）。
            _, conflicts, _ = run_git("diff", "--name-only", "--diff-filter=U")
            conflict_list = [c for c in conflicts.splitlines() if c]
            # M11：abort 的返回码要检查，否则「已放弃变基并恢复原状」可能是在撒谎。
            abort_code, abort_out, abort_err = run_git("rebase", "--abort")
            steps.append({"step": "rebase --abort", "code": abort_code,
                          "stdout": abort_out, "stderr": abort_err})
            if abort_code != 0:
                return jsonify({"status": "error", "steps": steps,
                                "conflicts": conflict_list,
                                "message": "变基失败且自动恢复也失败，请手动检查仓库状态"}), 409
            return jsonify({"status": "error", "steps": steps,
                            "conflicts": conflict_list,
                            "message": "与远程冲突，已放弃变基并恢复原状，请先手动处理冲突"}), 409

        if not step("push", "push", "-u", "origin", branch):
            hint = _auth_hint(steps[-1]["stderr"]) or "推送被拒绝，请查看步骤日志"
            return jsonify({"status": "error", "steps": steps, "message": hint}), 500

        done = ("已推送，GitHub Pages 约需 1–2 分钟生效" if branch == "main"
                else f"已推送到 {branch}；GitHub Pages 只认默认分支，线上不会更新")
        return jsonify({"status": "ok", "steps": steps, "warnings": warnings,
                        "message": done})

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

    # ---------- 预览 ----------
    # 只读地展示上一次构建产物。走同一份 _guard 鉴权（before_request），所以
    # 没带 token 一样 403。任何一段以点开头（含 ..）都直接 404：既挡目录穿越，
    # 也挡 .git / .admin-token / .backups 这类点文件；后缀白名单只放行站点产物。

    @app.get("/preview/")
    def preview_root():
        return redirect("/preview/index.html")

    @app.get("/preview/<path:filename>")
    def preview_file(filename: str):
        segments = filename.split("/")
        if any(seg.startswith(".") for seg in segments):
            abort(404)
        allowed = {".html", ".css", ".js", ".png", ".jpg", ".jpeg", ".webp",
                   ".gif", ".svg", ".ico", ".xml", ".txt", ".pdf"}
        if Path(filename).suffix.lower() not in allowed:
            abort(404)
        return send_from_directory(root, filename)

    @app.get("/assets/<path:filename>")
    def assets(filename: str):
        return send_from_directory(root / "assets", filename)

    return app


if __name__ == "__main__":
    application = create_app(ROOT)
    token = application.config["ADMIN_TOKEN"]
    (ROOT / ".admin-token").write_text(token, encoding="utf-8")
    url = f"http://127.0.0.1:5000/?token={token}"
    print(f"后台已启动： {url}")
    if "--open" in sys.argv:
        # 一键启动：等 dev server 起来再拉浏览器；Timer 是守护线程，Ctrl+C 不受影响。
        import threading
        import webbrowser

        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    application.run(host="127.0.0.1", port=5000, debug=False)
