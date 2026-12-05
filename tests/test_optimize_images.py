"""tools/optimize_images.py 的护栏回归测试。

对应阶段一收尾批次：
- A1：任何异常路径（含 KeyboardInterrupt）都不许把 *.tmp 留在 assets/images 里。
- A2：--all 是不可逆的有损重写，必须 --all --yes 才执行；--dry-run 只读。
- A3：有文件处理失败时 main() 必须返回 1。
- A4：content.json 里的越界引用（assets/images/../../evil.jpg）必须被跳过。

所有用例都在 pytest 的 tmp_path 里跑，绝不碰仓库的 assets/images。
"""
import json
from pathlib import Path

import pytest
from PIL import Image

from tools import optimize_images as oi


def _make_image(path: Path, size=(3000, 2000)) -> Path:
    """生成一张 > 400KB、且压缩后明显变小的 JPEG（噪点图压不动，所以体积够大）。"""
    img = Image.effect_noise(size, 60).convert("RGB")
    img.save(path, format="JPEG", quality=95)
    assert path.stat().st_size >= oi.SKIP_BYTES, "测试图必须 >= 400KB 才会被处理"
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
