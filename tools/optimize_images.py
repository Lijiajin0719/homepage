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
    python tools/optimize_images.py                 # 只压 content.json 引用的图（立即执行）
    python tools/optimize_images.py --all --yes     # 压 assets/images 下全部文件（不可逆、有损）
    python tools/optimize_images.py --all           # 只打印计划并 exit 1，不写任何文件
    python tools/optimize_images.py --all --dry-run # 只打印计划，不写任何文件；
                                                    # 全部可处理时 exit 0，有文件「处理会失败」时 exit 1

A2：`--all` 是不可逆的有损批量重写，所以必须显式给 `--yes` 才执行；单独给 `--all`
只会打印计划并以 exit 1 结束。不用 `input()` 交互确认——脚本可能被非交互调用，会挂住。

A5：解析器用 ``allow_abbrev=False``。默认的缩写匹配会把 `--a --y` 当成 `--all --yes`，
绕过 A2 的确认闸门直接执行不可逆重写，所以必须关掉。
"""
from __future__ import annotations

import argparse
import contextlib
import io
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


def _load_prepared(path: Path, fmt: str) -> tuple[Image.Image, tuple[int, int]]:
    """打开 path，按 EXIF 转正、必要时缩放、把模式调到编码器能写。

    返回 (待保存的图像, 原像素尺寸)。失败抛异常（Unsupported / 其它）。
    """
    src = Image.open(path)
    try:
        size_before = src.size
        # 先按 EXIF Orientation 转正，再缩放；否则依赖 EXIF 旋转的图压缩后会在页面上歪掉。
        img = ImageOps.exif_transpose(src)
    finally:
        src.close()

    if max(img.size) > MAX_EDGE:
        img.thumbnail((MAX_EDGE, MAX_EDGE))

    return _prepare_mode(img, fmt), size_before


def _verify_encoded(source: Path | io.BytesIO) -> tuple[int, int]:
    """重新打开已编码的产物并**真正解码**，确认可读且像素尺寸为正；返回解码后的尺寸。

    A5：写盘路径（``_recompress``）与计划路径（``_predict_size``）共用这一步。
    计划阶段如果不做这个校验，``--dry-run`` 就会对一张「真跑会判 error」的图预测
    ``will_write=True``——预测错了等于没预测。失败抛异常。
    """
    with Image.open(source) as check:
        check.load()
        size = check.size
        if size[0] <= 0 or size[1] <= 0:
            raise ValueError(f"临时文件尺寸非法：{size}")
    return size


def _recompress(
    path: Path, tmp: Path, fmt: str, save_kwargs: dict[str, object]
) -> tuple[tuple[int, int], tuple[int, int], int]:
    """把 path 重编码到 tmp，返回 (原像素尺寸, 新像素尺寸, 新字节数)。失败抛异常。"""
    img, size_before = _load_prepared(path, fmt)
    # 不传 exif=：丢弃相机元数据（既减体积，也避免泄露拍摄信息）。
    img.save(tmp, format=fmt, **save_kwargs)

    # 验证：重新打开并真正解码，确认可读且尺寸为正。
    size_after = _verify_encoded(tmp)

    return size_before, size_after, tmp.stat().st_size


def _predict_size(path: Path, fmt: str, save_kwargs: dict[str, object]) -> int:
    """在内存里重编码一遍，返回压缩后的字节数；**不写任何文件**。

    A2 的计划阶段用它算「预计从多少字节到多少字节」，所以 dry-run 不会在
    assets/images 里留下任何痕迹（连临时文件都没有）。
    A5：与 ``_recompress`` 一样对编码产物做重开解码校验，保证预测与真跑同尺。
    """
    img, _ = _load_prepared(path, fmt)
    buf = io.BytesIO()
    img.save(buf, format=fmt, **save_kwargs)
    data = buf.getvalue()
    _verify_encoded(io.BytesIO(data))
    return len(data)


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
        try:
            size_before, size_after, after = _recompress(path, tmp, fmt, save_kwargs)
        except Unsupported as exc:
            return Result(path, "skip", before, before, note=str(exc))
        except Exception as exc:  # noqa: BLE001 —— 任何失败都必须保留原图
            return Result(path, "error", before, before, note=f"{type(exc).__name__}: {exc}")

        if after * MIN_GAIN_DEN > before * MIN_GAIN_NUM:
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
    finally:
        # A1：清理必须挂在 finally 上。原来的两个 except 分支不捕获
        # KeyboardInterrupt / SystemExit，Ctrl-C 打断 img.save 会把
        # assets/images/x.jpg.tmp 留在仓库里，随后被发布流程的 `git add -A` 提交。
        # os.replace 成功后 tmp 已不存在（tmp 与 path 是两个不同路径），
        # missing_ok=True 让这一步对成功路径无害，绝不会误删目标文件。
        #
        # A5：但这一步自己也可能抛 OSError——Windows 上临时文件常被杀毒软件 /
        # 索引服务锁住，unlink 会抛 PermissionError。finally 里抛出的异常会
        # **顶替掉**正在传播的原始异常：用户按 Ctrl-C 看到的会是 PermissionError
        # 而不是 KeyboardInterrupt，调用方再也认不出「用户中断」。清理是尽力而为，
        # 绝不能取代原始异常，所以整个 unlink 包进 contextlib.suppress(OSError)。
        # （PermissionError 与 FileNotFoundError 都是 OSError 子类；
        #   missing_ok=True 本就覆盖「文件已不存在」这一支。）
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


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


@dataclass
class PlanItem:
    """A2 计划阶段的一条预测：这张图会不会被改写、预计从多少字节到多少字节。"""

    path: Path
    before: int
    after: int
    note: str
    will_write: bool
    # A5：真跑会判 status="error" 的文件（编码产物重开解码失败）。
    # 单独成字段而不是靠 note 里的「处理会失败」字样做子串匹配，
    # dry-run 的退出码才判得稳。
    will_fail: bool = False


def plan_item(path: Path) -> PlanItem:
    """预测 optimize(path) 的结果，全程只读、在内存里编码，不写任何文件。"""
    if not path.is_file():
        return PlanItem(path, 0, 0, "文件不存在", False)

    before = path.stat().st_size
    suffix = path.suffix.lower()
    encoder = encoder_for(suffix)
    if encoder is None:
        return PlanItem(path, before, before, f"不支持的格式（{suffix or '无后缀'}）", False)
    if before < SKIP_BYTES:
        return PlanItem(path, before, before, f"体积 {before / 1024:.0f}KB < 400KB", False)

    fmt, save_kwargs = encoder
    try:
        after = _predict_size(path, fmt, save_kwargs)
    except Unsupported as exc:
        # 真跑也是 skip（不是失败），所以 will_fail 保持 False。
        return PlanItem(path, before, before, str(exc), False)
    except Exception as exc:  # noqa: BLE001 —— 计划阶段同样不能因坏图而崩掉
        return PlanItem(
            path,
            before,
            before,
            f"处理会失败：{type(exc).__name__}: {exc}",
            False,
            will_fail=True,
        )

    if after * MIN_GAIN_DEN > before * MIN_GAIN_NUM:
        return PlanItem(
            path,
            before,
            before,
            f"收益不足（新 {after / 1024:.0f}KB > 原 {before / 1024:.0f}KB 的 95%）",
            False,
        )
    return PlanItem(path, before, after, "", True)


def report_plan(item: PlanItem) -> None:
    name = item.path.name
    if item.will_write:
        print(f"{name}: 预计 {item.before / 1024:.0f}KB → {item.after / 1024:.0f}KB")
    else:
        print(f"{name}: 跳过（{item.note}）")


def _resolve_target(ref: str) -> Path | None:
    """A4：把 content.json 里的相对引用解析成绝对路径；越界则警告并返回 None。

    content.json 里出现 `assets/images/../../x.jpg` 时，`ROOT / ref` 会落到仓库根
    （`../../../` 则直接落到仓库外），optimize() 里的 os.replace 就会把文件写到
    assets/images 之外。sitekit/content.py 的 _check_relpath 只管 publications[].pdf，
    管不到这里，所以在这里自己把住：以 assets/images 为唯一允许的根。
    只警告跳过、不 raise——其它文件仍要继续处理。
    """
    candidate = (ROOT / ref).resolve()
    base = IMAGES_DIR.resolve()
    if not candidate.is_relative_to(base):
        print(f"警告：跳过越界引用 {ref}（解析为 {candidate}，不在 {base} 内）")
        return None
    return candidate


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="optimize_images.py",
        description="压缩 assets/images 下的图片（默认只处理 content.json 引用到的图片）。",
        # A5：allow_abbrev 默认 True，会把 `--a` / `--al` 当成 `--all`、`--y` 当成
        # `--yes`，于是 `--a --y` 就能绕过 A2 的确认闸门跑完整的不可逆有损重写。
        # 参数必须写全称。
        allow_abbrev=False,
    )
    parser.add_argument(
        "--all", action="store_true",
        help="处理 assets/images 下的全部文件（不可逆的有损重写，必须再加 --yes 才执行）",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="只打印计划，不写任何文件；全部可处理时 exit 0，有文件会失败时 exit 1",
    )
    parser.add_argument(
        "--yes", action="store_true",
        help="确认执行 --all 的不可逆有损重写",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    # Windows 控制台可能是 GBK，输出里含中文与箭头；编码失败会让整轮压缩中途崩掉。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    args = _parse_args(sys.argv[1:] if argv is None else argv)

    content = json.loads(CONTENT_FILE.read_text(encoding="utf-8"))
    if args.all:
        targets = sorted(p for p in IMAGES_DIR.glob("*") if p.is_file())
        scope = "assets/images 全部文件"
    else:
        resolved = [_resolve_target(ref) for ref in sorted(referenced(content))]
        targets = [path for path in resolved if path is not None]
        scope = "content.json 引用的图片"

    print(f"范围：{scope}（{len(targets)} 个文件）")

    # A2：--dry-run 永远只读；--all 没带 --yes 时也只读并以 exit 1 结束，
    # 因为这是不可逆的有损重写，不能靠「忘了加参数」就悄悄跑掉。
    if args.dry_run or (args.all and not args.yes):
        items = [plan_item(path) for path in targets]
        for item in items:
            report_plan(item)
        writes = sum(1 for item in items if item.will_write)
        will_fail = sum(1 for item in items if item.will_fail)
        total_before = sum(item.before for item in items)
        total_after = sum(item.after for item in items)
        print(
            f"计划：处理 {writes} 个，跳过 {len(items) - writes} 个，"
            f"合计 前{total_before / 1048576:.2f} MB → 后{total_after / 1048576:.2f} MB"
        )
        if args.dry_run:
            print("--dry-run：未写入任何文件。")
            if will_fail:
                # A5：dry-run 的退出码必须能预判真跑的退出码，否则脚本化调用方
                # 拿到 exit 0 却会在真跑时拿到 exit 1。仍然不写任何文件。
                print(f"有 {will_fail} 个文件处理会失败（真跑会保留原图并 exit 1）")
                return 1
            return 0
        print("这是不可逆的有损重写，确认请加 --yes（本次未写入任何文件）。")
        return 1

    done = skipped = failed = 0
    total_before = total_after = 0
    for path in targets:
        result = optimize(path)
        report(result)
        total_before += result.before
        total_after += result.after
        if result.status == "done":
            done += 1
        elif result.status == "error":
            failed += 1
        else:
            skipped += 1

    print(
        f"处理 {done} 个，跳过 {skipped} 个，"
        f"合计 前{total_before / 1048576:.2f} MB → 后{total_after / 1048576:.2f} MB"
    )
    if failed:
        # A3：有文件处理失败时不能悄悄 exit 0。
        print(f"有 {failed} 个文件处理失败（已保留原图）")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
