"""tools/optimize_images.py 的护栏回归测试。

对应阶段一收尾批次：
- A1：任何异常路径（含 KeyboardInterrupt）都不许把 *.tmp 留在 assets/images 里。
- A2：--all 是不可逆的有损重写，必须 --all --yes 才执行；--dry-run 只读。
- A3：有文件处理失败时 main() 必须返回 1。
- A4：content.json 里的越界引用（assets/images/../../evil.jpg）必须被跳过。
- A5（本批）：参数缩写不许绕过 --yes 闸门；finally 里的清理不许顶替原始异常；
  dry-run 的预测必须与真跑同尺（重开解码校验），dry-run 的退出码必须能预判真跑。

所有用例都在 pytest 的 tmp_path 里跑，绝不碰仓库的 assets/images。
"""
import json
import os
from pathlib import Path

import pytest
from PIL import Image

from tools import optimize_images as oi


# 一段确定读不回来的「JPEG」字节：SOI + APP0 之后全是 0。
# 用来模拟「文件在但重开解码必然失败」，不依赖随机数，测试不会偶发变绿。
UNREADABLE_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 2048


def _make_image(path: Path, size=(3000, 2000)) -> Path:
    """生成一张 > 400KB、且压缩后明显变小的 JPEG（噪点图压不动，所以体积够大）。"""
    img = Image.effect_noise(size, 60).convert("RGB")
    img.save(path, format="JPEG", quality=95)
    assert path.stat().st_size >= oi.SKIP_BYTES, "测试图必须 >= 400KB 才会被处理"
    return path


def _make_corrupt(path: Path) -> Path:
    """生成一个 > 400KB、后缀 .jpg 但内容损坏的文件（内容不是任何可解码的图）。"""
    path.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * (500 * 1024))
    assert path.stat().st_size >= oi.SKIP_BYTES
    return path


@pytest.fixture
def fake_repo(tmp_path, monkeypatch):
    """一个假仓库：content.json + assets/images/ 两张图，模块常量全部指向它。"""
    images = tmp_path / "assets" / "images"
    images.mkdir(parents=True)
    _make_image(images / "keep.jpg")
    _make_image(images / "extra.jpg", size=(2600, 1700))
    (tmp_path / "content.json").write_text(
        json.dumps({"research": [{"image": "assets/images/keep.jpg"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(oi, "ROOT", tmp_path)
    monkeypatch.setattr(oi, "CONTENT_FILE", tmp_path / "content.json")
    monkeypatch.setattr(oi, "IMAGES_DIR", images)
    return tmp_path


def _snapshot(directory: Path) -> dict:
    return {p.name: (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(directory.iterdir())}


# ---------- A1：临时文件不许残留 ----------

def test_keyboard_interrupt_leaves_no_tmp_and_keeps_original(tmp_path, monkeypatch):
    src = _make_image(tmp_path / "a.jpg")
    original = src.read_bytes()

    def interrupted_save(self, fp, *args, **kwargs):
        # 模拟 Ctrl-C 打断在 img.save 写盘中途：临时文件已经建出来了。
        Path(fp).write_bytes(b"partial")
        raise KeyboardInterrupt

    monkeypatch.setattr(Image.Image, "save", interrupted_save)

    with pytest.raises(KeyboardInterrupt):
        oi.optimize(src)

    assert not (tmp_path / "a.jpg.tmp").exists(), "KeyboardInterrupt 之后临时文件没被清掉"
    assert src.read_bytes() == original, "原图被改动了"


def test_system_exit_also_leaves_no_tmp(tmp_path, monkeypatch):
    src = _make_image(tmp_path / "b.jpg")

    def interrupted_save(self, fp, *args, **kwargs):
        Path(fp).write_bytes(b"partial")
        raise SystemExit(1)

    monkeypatch.setattr(Image.Image, "save", interrupted_save)

    with pytest.raises(SystemExit):
        oi.optimize(src)

    assert list(tmp_path.glob("*.tmp")) == []


def test_success_path_leaves_no_tmp_and_keeps_target(tmp_path):
    src = _make_image(tmp_path / "c.jpg")
    before = src.stat().st_size

    result = oi.optimize(src)

    assert result.status == "done"
    assert result.after < before
    # finally 里的 unlink(missing_ok=True) 绝不能误删已经 os.replace 好的目标文件。
    assert src.exists()
    assert src.stat().st_size == result.after
    assert list(tmp_path.glob("*.tmp")) == []


def test_skip_path_leaves_no_tmp(tmp_path):
    small = tmp_path / "small.jpg"
    Image.new("RGB", (10, 10), (1, 2, 3)).save(small, format="JPEG")
    result = oi.optimize(small)
    assert result.status == "skip"
    assert list(tmp_path.glob("*.tmp")) == []


# ---------- A2：--all 的护栏 ----------

def test_all_without_yes_returns_1_and_writes_nothing(fake_repo):
    images = fake_repo / "assets" / "images"
    before = _snapshot(images)

    assert oi.main(["--all"]) == 1

    assert _snapshot(images) == before


def test_all_dry_run_returns_0_and_writes_nothing(fake_repo):
    images = fake_repo / "assets" / "images"
    before = _snapshot(images)

    assert oi.main(["--all", "--dry-run"]) == 0

    assert _snapshot(images) == before


def test_dry_run_wins_over_yes(fake_repo):
    images = fake_repo / "assets" / "images"
    before = _snapshot(images)

    assert oi.main(["--all", "--yes", "--dry-run"]) == 0

    assert _snapshot(images) == before


def test_all_yes_compresses(fake_repo):
    images = fake_repo / "assets" / "images"
    before = {p.name: p.stat().st_size for p in images.iterdir()}

    assert oi.main(["--all", "--yes"]) == 0

    after = {p.name: p.stat().st_size for p in images.iterdir()}
    assert after["keep.jpg"] < before["keep.jpg"]
    assert after["extra.jpg"] < before["extra.jpg"]
    assert list(images.glob("*.tmp")) == []


def test_default_mode_still_executes_without_yes(fake_repo):
    """默认模式（无 --all）行为不变：只压 content.json 引用到的图，不需要 --yes。"""
    images = fake_repo / "assets" / "images"
    keep_before = (images / "keep.jpg").stat().st_size
    extra_before = (images / "extra.jpg").stat().st_size

    assert oi.main([]) == 0

    assert (images / "keep.jpg").stat().st_size < keep_before
    assert (images / "extra.jpg").stat().st_size == extra_before


def test_plan_predicts_sizes_without_writing(fake_repo):
    images = fake_repo / "assets" / "images"
    before = _snapshot(images)
    item = oi.plan_item(images / "keep.jpg")

    assert item.will_write is True
    assert item.after < item.before
    assert _snapshot(images) == before


# ---------- A3：有失败就 exit 1 ----------

def test_main_returns_1_when_a_file_errors(fake_repo, monkeypatch):
    def failing(path):
        return oi.Result(path, "error", 1, 1, note="DecompressionBombError: boom")

    monkeypatch.setattr(oi, "optimize", failing)

    assert oi.main([]) == 1


def test_main_returns_0_when_everything_skips(fake_repo, monkeypatch):
    def skipping(path):
        return oi.Result(path, "skip", 1, 1, note="体积太小")

    monkeypatch.setattr(oi, "optimize", skipping)

    assert oi.main([]) == 0


# ---------- A4：越界引用不许写到 assets/images 之外 ----------

@pytest.mark.parametrize("ref", [
    "assets/images/../../evil.jpg",        # 落到仓库根（仍在仓库里，但已越出 assets/images）
    "assets/images/../../../evil.jpg",     # 真正落到仓库外
])
def test_out_of_bounds_reference_is_skipped(tmp_path, monkeypatch, capsys, ref):
    images = tmp_path / "assets" / "images"
    images.mkdir(parents=True)
    keep = _make_image(images / "keep.jpg")
    keep_before = keep.stat().st_size
    (tmp_path / "content.json").write_text(
        json.dumps({"a": "assets/images/keep.jpg", "b": ref}), encoding="utf-8")
    monkeypatch.setattr(oi, "ROOT", tmp_path)
    monkeypatch.setattr(oi, "CONTENT_FILE", tmp_path / "content.json")
    monkeypatch.setattr(oi, "IMAGES_DIR", images)

    assert oi.main([]) == 0

    out = capsys.readouterr().out
    assert "警告" in out and "evil.jpg" in out
    assert not (tmp_path / "evil.jpg").exists()
    assert not (tmp_path.parent / "evil.jpg").exists()
    # 同一次运行里其它合法文件仍然被处理了（跳过而不是 raise）。
    assert keep.stat().st_size < keep_before


# ---------- A5/M-a：参数缩写不许绕过 --yes 闸门 ----------

@pytest.mark.parametrize("argv", [
    ["--a", "--y"],   # argparse 默认会把这两个当成 --all --yes，直接跑不可逆重写
    ["--al"],
    ["--dry"],
])
def test_abbreviated_flags_are_rejected(fake_repo, argv):
    images = fake_repo / "assets" / "images"
    before = _snapshot(images)

    with pytest.raises(SystemExit) as exc:
        oi.main(argv)

    assert exc.value.code == 2, "缩写参数必须以 exit 2 拒绝，而不是被静默展开"
    assert _snapshot(images) == before, "被拒绝的参数一个字节都不许写"


def test_full_flag_names_still_parse(fake_repo):
    """关掉缩写不能误伤全称参数。"""
    images = fake_repo / "assets" / "images"
    before = _snapshot(images)

    assert oi.main(["--all", "--dry-run"]) == 0
    assert _snapshot(images) == before


def test_all_without_yes_still_refuses_even_with_abbrev_disabled(fake_repo):
    """闸门语义不变：裸 --all 仍只打印计划、exit 1、不写。"""
    images = fake_repo / "assets" / "images"
    before = _snapshot(images)

    assert oi.main(["--all"]) == 1

    assert _snapshot(images) == before


# ---------- A5/M-b：finally 里的清理不许顶替原始异常 ----------

def _locked_unlink(self, *args, **kwargs):
    """模拟 Windows 上临时文件被杀毒软件 / 索引服务锁住。"""
    raise PermissionError(13, "文件被杀毒软件锁住", str(self))


def test_unlink_failure_does_not_mask_keyboard_interrupt(tmp_path, monkeypatch):
    src = _make_image(tmp_path / "k.jpg")
    original = src.read_bytes()

    def interrupted_save(self, fp, *args, **kwargs):
        Path(fp).write_bytes(b"partial")
        raise KeyboardInterrupt

    monkeypatch.setattr(Image.Image, "save", interrupted_save)
    monkeypatch.setattr(Path, "unlink", _locked_unlink)

    # 修复前这里抛的是 PermissionError，用户按 Ctrl-C 却看到「文件被锁住」。
    with pytest.raises(KeyboardInterrupt):
        oi.optimize(src)

    assert src.read_bytes() == original, "原图被改动了"
    # unlink 被打桩了，测试收尾手动删掉残留临时文件（os.remove 不受打桩影响）。
    os.remove(tmp_path / "k.jpg.tmp")


def test_unlink_failure_does_not_mask_ordinary_exception(tmp_path, monkeypatch):
    src = _make_image(tmp_path / "e.jpg")
    original = src.read_bytes()

    def failing_replace(*args, **kwargs):
        raise RuntimeError("模拟 os.replace 失败")

    monkeypatch.setattr(oi.os, "replace", failing_replace)
    monkeypatch.setattr(Path, "unlink", _locked_unlink)

    # 修复前 finally 里的 unlink 抛出的 PermissionError 会顶替掉这个 RuntimeError。
    with pytest.raises(RuntimeError) as exc:
        oi.optimize(src)

    assert "os.replace" in str(exc.value)
    assert src.read_bytes() == original, "原图被改动了"
    os.remove(tmp_path / "e.jpg.tmp")


def test_unlink_failure_on_success_path_still_returns_result(tmp_path, monkeypatch):
    """成功路径上清理失败也不能把正常结果变成异常。"""
    src = _make_image(tmp_path / "s.jpg")
    monkeypatch.setattr(Path, "unlink", _locked_unlink)

    result = oi.optimize(src)

    assert result.status == "done"
    # 成功路径上 os.replace 已经把临时文件改名成目标文件，所以它不该还在；
    # finally 里的 unlink 打桩抛 PermissionError，靠 suppress 才没顶替掉结果。
    assert not (tmp_path / "s.jpg.tmp").exists()


# ---------- A5/M-c：计划阶段的预测必须与真跑同尺 ----------

def test_corrupt_jpg_plan_and_real_run_agree(tmp_path):
    """简报要求的用例：>400KB、后缀 .jpg 但内容损坏。"""
    bad = _make_corrupt(tmp_path / "bad.jpg")
    original = bad.read_bytes()

    item = oi.plan_item(bad)
    assert item.will_write is False
    assert item.will_fail is True
    assert "处理会失败" in item.note

    result = oi.optimize(bad)
    assert result.status == "error", "计划说会失败，真跑却没失败——两边结论必须一致"
    assert bad.read_bytes() == original, "失败的图必须保留原文件"
    assert list(tmp_path.glob("*.tmp")) == []


def test_plan_verifies_encoded_output_like_the_real_run(tmp_path, monkeypatch):
    """计划阶段也必须对**编码产物**做重开解码校验。

    这是 M-c 真正会「说假话」的地方：源图能正常解码，但编码器写出的产物读不回来。
    修复前 plan_item 报 will_write=True，而 optimize 判 status="error"。
    """
    src = _make_image(tmp_path / "v.jpg")
    original = src.read_bytes()

    def unreadable_save(self, fp, *args, **kwargs):
        # 不抛异常，但写出的字节重开后解码必然失败。
        if isinstance(fp, (str, os.PathLike)):
            Path(fp).write_bytes(UNREADABLE_JPEG)
        else:
            fp.write(UNREADABLE_JPEG)

    monkeypatch.setattr(Image.Image, "save", unreadable_save)

    item = oi.plan_item(src)
    assert item.will_write is False
    assert item.will_fail is True
    assert "处理会失败" in item.note

    result = oi.optimize(src)
    assert result.status == "error"
    assert src.read_bytes() == original, "失败的图必须保留原文件"
    assert list(tmp_path.glob("*.tmp")) == []


def test_plan_does_not_flag_unsupported_as_failure(tmp_path):
    """Unsupported（真跑是 skip）不能被算成「处理会失败」，否则 dry-run 会误报 exit 1。"""
    transparent = tmp_path / "alpha.jpg"
    Image.new("RGBA", (3000, 2000), (1, 2, 3, 4)).save(transparent, format="PNG")
    transparent.write_bytes(transparent.read_bytes() + b"\x00" * (400 * 1024))

    item = oi.plan_item(transparent)
    assert item.will_write is False
    assert item.will_fail is False

    assert oi.optimize(transparent).status == "skip"


# ---------- A5/M-d：dry-run 的退出码必须能预判真跑 ----------

@pytest.fixture
def repo_with_corrupt(tmp_path, monkeypatch):
    """一张好图 + 一个损坏文件，都被 content.json 引用。"""
    images = tmp_path / "assets" / "images"
    images.mkdir(parents=True)
    _make_image(images / "keep.jpg")
    _make_corrupt(images / "bad.jpg")
    (tmp_path / "content.json").write_text(
        json.dumps({
            "a": "assets/images/keep.jpg",
            "b": "assets/images/bad.jpg",
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(oi, "ROOT", tmp_path)
    monkeypatch.setattr(oi, "CONTENT_FILE", tmp_path / "content.json")
    monkeypatch.setattr(oi, "IMAGES_DIR", images)
    return images


def test_dry_run_returns_0_on_a_clean_set(fake_repo):
    images = fake_repo / "assets" / "images"
    before = _snapshot(images)

    assert oi.main(["--all", "--dry-run"]) == 0

    assert _snapshot(images) == before, "dry-run 不许改动任何文件（size + mtime）"
    assert list(images.glob("*.tmp")) == [], "dry-run 不许留下临时文件"


def test_dry_run_returns_1_when_a_file_would_fail(repo_with_corrupt, capsys):
    images = repo_with_corrupt
    before = _snapshot(images)

    assert oi.main(["--all", "--dry-run"]) == 1

    assert "处理会失败" in capsys.readouterr().out
    assert _snapshot(images) == before, "dry-run 不许改动任何文件（size + mtime）"
    assert list(images.glob("*.tmp")) == [], "dry-run 不许留下临时文件"


def test_dry_run_exit_code_predicts_the_real_run(repo_with_corrupt):
    """dry-run 说会失败（exit 1）时，真跑必须同样失败（exit 1）。"""
    assert oi.main(["--all", "--dry-run"]) == 1
    assert oi.main(["--all", "--yes"]) == 1

