#!/usr/bin/env python3
"""压缩 assets/images 下的图片。

默认只处理 content.json 引用到的图片；加 --all 处理全部。

规则（与 task-11-brief-v2 的裁定一致）：
- 引用收集：递归遍历整个 content 对象，收集所有以 ``assets/images/`` 开头的字符串值，
  不硬编码字段名。
- 先 ``ImageOps.exif_transpose`` 转正，再缩放；保存时**不**传 ``exif=``，丢弃相机元数据。
- 最长边 > 2400 时 ``thumbnail((2400, 2400))``；已 <= 2400 则不缩放。
- 体积 < 400KB 的文件直接跳过。
- 格式分派：.jpg/.jpeg -> JPEG(q=82, optimize, progressive)；.png -> PNG(optimize)；
  .webp -> WEBP(q=82, method=6)；.gif/.svg/其它后缀一律跳过（GIF 可能是动图）。
- 原子写：先写同目录临时文件，用 PIL 重新打开并真正解码验证后 ``os.replace``；
  任何异常都删除临时文件、保留原图。
- 收益不足（新体积 > 原体积的 95%）时删除临时文件、保留原图。

用法：
    python tools/optimize_images.py           # 只压 content.json 引用的图
    python tools/optimize_images.py --all     # 压 assets/images 下全部文件
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
CONTENT_FILE = ROOT / "content.json"
IMAGES_DIR = ROOT / "assets" / "images"
IMAGE_PREFIX = "assets/images/"

MAX_EDGE = 2400
SKIP_BYTES = 400 * 1024
# 新体积必须 <= 原体积的 95% 才替换（整数比较，避免浮点误差）。
MIN_GAIN_NUM = 95
MIN_GAIN_DEN = 100

JPEG_SUFFIXES = frozenset({".jpg", ".jpeg"})
PNG_SUFFIXES = frozenset({".png"})
WEBP_SUFFIXES = frozenset({".webp"})


class Unsupported(Exception):
    """可预期的「这张图不能压」情形：按跳过处理并保留原图。"""


@dataclass
class Result:
    path: Path
    status: str  # "done" | "skip" | "error"
    before: int
    after: int
    note: str = ""
    size_before: tuple[int, int] | None = None
    size_after: tuple[int, int] | None = None


def referenced(content: object) -> set[str]:
    """递归收集 content 中所有以 ``assets/images/`` 开头的字符串值（去重、保持相对路径）。"""
    refs: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, str):
            if node.startswith(IMAGE_PREFIX):
                refs.add(node)
        elif isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, (list, tuple)):
            for value in node:
                walk(value)

    walk(content)
    return refs


def encoder_for(suffix: str) -> tuple[str, dict[str, object]] | None:
    """按后缀分派编码器；返回 None 表示该后缀一律跳过。"""
    if suffix in JPEG_SUFFIXES:
        return "JPEG", {"quality": 82, "optimize": True, "progressive": True}
    if suffix in PNG_SUFFIXES:
        # PNG 不认 quality，不要传。
        return "PNG", {"optimize": True}
    if suffix in WEBP_SUFFIXES:
        return "WEBP", {"quality": 82, "method": 6}
    return None


def _has_transparency(img: Image.Image) -> bool:
    if img.mode in ("RGBA", "LA"):
        return img.getchannel("A").getextrema()[0] < 255
    if img.mode == "P":
        return "transparency" in img.info
    return False


def _prepare_mode(img: Image.Image, fmt: str) -> Image.Image:
    """把图像模式调整到目标编码器能写、且尽量不丢透明通道的状态。"""
    mode = img.mode
    if fmt == "JPEG":
        if mode == "RGB":
            return img
        if _has_transparency(img):
            # JPEG 存不了 alpha；真透明就放弃，绝不静默压平。
            raise Unsupported("含透明通道，转成 JPEG 会丢失透明")
        return img.convert("RGB")
    # PNG / WEBP 都能存 alpha：原 mode 是 RGBA 就保留 RGBA。
    if mode in ("RGB", "RGBA"):
        return img
    if _has_transparency(img):
        return img.convert("RGBA")
    return img.convert("RGB")


def _recompress(
    path: Path, tmp: Path, fmt: str, save_kwargs: dict[str, object]
) -> tuple[tuple[int, int], tuple[int, int], int]:
    """把 path 重编码到 tmp，返回 (原像素尺寸, 新像素尺寸, 新字节数)。失败抛异常。"""
    src = Image.open(path)
    try:
        size_before = src.size
        # 先按 EXIF Orientation 转正，再缩放；否则依赖 EXIF 旋转的图压缩后会在页面上歪掉。
        img = ImageOps.exif_transpose(src)
    finally:
        src.close()

    if max(img.size) > MAX_EDGE:
        img.thumbnail((MAX_EDGE, MAX_EDGE))

    img = _prepare_mode(img, fmt)
    # 不传 exif=：丢弃相机元数据（既减体积，也避免泄露拍摄信息）。
    img.save(tmp, format=fmt, **save_kwargs)

    # 验证：重新打开并真正解码，确认可读且尺寸为正。
    with Image.open(tmp) as check:
        check.load()
        size_after = check.size
        if size_after[0] <= 0 or size_after[1] <= 0:
            raise ValueError(f"临时文件尺寸非法：{size_after}")

    return size_before, size_after, tmp.stat().st_size


def optimize(path: Path) -> Result:
    if not path.is_file():
        return Result(path, "skip", 0, 0, note="文件不存在")

    before = path.stat().st_size
    suffix = path.suffix.lower()
    encoder = encoder_for(suffix)
    if encoder is None:
        return Result(path, "skip", before, before, note=f"不支持的格式（{suffix or '无后缀'}）")
    if before < SKIP_BYTES:
        return Result(path, "skip", before, before, note=f"体积 {before / 1024:.0f}KB < 400KB")

    fmt, save_kwargs = encoder
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        size_before, size_after, after = _recompress(path, tmp, fmt, save_kwargs)
    except Unsupported as exc:
        tmp.unlink(missing_ok=True)
        return Result(path, "skip", before, before, note=str(exc))
    except Exception as exc:  # noqa: BLE001 —— 任何失败都必须保留原图
        tmp.unlink(missing_ok=True)
        return Result(path, "error", before, before, note=f"{type(exc).__name__}: {exc}")

    if after * MIN_GAIN_DEN > before * MIN_GAIN_NUM:
        tmp.unlink(missing_ok=True)
        return Result(
            path,
            "skip",
            before,
            before,
            note=f"收益不足（新 {after / 1024:.0f}KB > 原 {before / 1024:.0f}KB 的 95%）",
            size_before=size_before,
            size_after=size_after,
        )

    os.replace(tmp, path)
    return Result(path, "done", before, after, size_before=size_before, size_after=size_after)


def report(result: Result) -> None:
    name = result.path.name
    if result.status == "done":
        detail = ""
        if result.size_before and result.size_after:
            b, a = result.size_before, result.size_after
            detail = f"（{b[0]}×{b[1]} → {a[0]}×{a[1]}）"
        print(f"{name}: {result.before / 1024:.0f}KB → {result.after / 1024:.0f}KB{detail}")
    elif result.status == "skip":
        print(f"{name}: 跳过（{result.note}）")
    else:
        print(f"{name}: 跳过（处理失败，已保留原图：{result.note}）")


def main() -> int:
    # Windows 控制台可能是 GBK，输出里含中文与箭头；编码失败会让整轮压缩中途崩掉。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    content = json.loads(CONTENT_FILE.read_text(encoding="utf-8"))
    if "--all" in sys.argv:
        targets = sorted(p for p in IMAGES_DIR.glob("*") if p.is_file())
        scope = "assets/images 全部文件"
    else:
        targets = sorted(ROOT / ref for ref in referenced(content))
        scope = "content.json 引用的图片"

    print(f"范围：{scope}（{len(targets)} 个文件）")

    done = skipped = 0
    total_before = total_after = 0
    for path in targets:
        result = optimize(path)
        report(result)
        total_before += result.before
        total_after += result.after
        if result.status == "done":
            done += 1
        else:
            skipped += 1

    print(
        f"处理 {done} 个，跳过 {skipped} 个，"
        f"合计 前{total_before / 1048576:.2f} MB → 后{total_after / 1048576:.2f} MB"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
