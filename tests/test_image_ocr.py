"""图片脱敏：合成位图、真实像素覆盖、元数据剥离与本地 OCR 复检（全程离线）。"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

from offline_mask.domain.policy import detect_text
from offline_mask.engines.base import EngineError, RedactionEdit
from offline_mask.engines import image as image_module
from offline_mask.engines.image import ImageEngine, _read_frames
from offline_mask.web.app import create_app


TOKEN = "pytest-local-image-ocr"
_FONT_PATH = Path("C:/Windows/Fonts/msyh.ttc")


def _font() -> ImageFont.FreeTypeFont:
    if _FONT_PATH.is_file():
        return ImageFont.truetype(str(_FONT_PATH), 42)
    pytest.skip("本机缺少可渲染中文的字体，图片 OCR 夹具跳过")


def _make_synthetic(path: Path, *, metadata: bool = False) -> tuple[list[dict], dict[str, tuple[int, int, int, int]]]:
    """用虚构值绘制高对比 PNG；红色仅用于证明原文字像素被实心换色覆盖。"""

    font = _font()
    image = Image.new("RGB", (1480, 760), "white")
    draw = ImageDraw.Draw(image)
    ink = (15, 23, 42)
    red = (190, 20, 20)
    rows = [
        ("内部资料：", "星海计划", "（虚构演示）"),
        ("联系电话：", "13800138000", ""),
        ("电子邮箱：", "lin.xiaolan@example.test", ""),
        ("收款账号：", "6222021234567894", ""),
        ("合作单位：", "晨星科技", ""),
    ]
    regions: dict[str, tuple[int, int, int, int]] = {}
    y = 62
    for prefix, value, suffix in rows:
        x = 72
        draw.text((x, y), prefix, font=font, fill=ink)
        x += int(font.getlength(prefix))
        draw.text((x, y), value, font=font, fill=red)
        width = int(font.getlength(value)) + 2
        regions[value] = (x, y, x + width, y + 62)
        draw.text((x + width, y), suffix, font=font, fill=ink)
        y += 132
    if metadata:
        info = PngImagePlugin.PngInfo()
        info.add_text("Description", "旧备注 13800138000 不应保留")
        info.add_text("Author", "虚构作者")
        exif = Image.Exif()
        exif[0x010E] = "旧图片描述 不应保留"
        image.save(path, pnginfo=info, exif=exif)
    else:
        image.save(path)
    return rows, regions


def _red_pixels(image: Image.Image, box: tuple[int, int, int, int]) -> int:
    crop = image.convert("RGB").crop(box)
    pixels = crop.get_flattened_data() if hasattr(crop, "get_flattened_data") else crop.getdata()
    return sum(1 for r, g, b in pixels if r > 130 and g < 80 and b < 80)


def test_png_pixel_removal_metadata_and_ocr_recheck(tmp_path: Path):
    source = tmp_path / "星海计划_虚构图片.png"
    rows, regions = _make_synthetic(source, metadata=True)
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    engine = ImageEngine("png")
    extracted = engine.extract(source, display_name=source.name)
    assert extracted.coverage["imageOcr"] is True and extracted.coverage["frames"] == 1
    assert len(extracted.units) == 1
    unit = extracted.units[0]
    assert unit.id == "img:0001" and unit.kind == "image_ocr_text"
    hits = detect_text(unit.text, unit.id, ["星海计划", "晨星科技"])
    originals = [unit.text[h.start : h.end] for h in hits]
    assert {"星海计划", "13800138000", "lin.xiaolan@example.test", "6222021234567894", "晨星科技"} <= set(originals)

    edits: list[RedactionEdit] = []
    expected_parts: list[str] = []
    cursor = 0
    for index, hit in enumerate(hits, 1):
        alias = f"〈测试代号{index}〉"
        edits.append(RedactionEdit(hit.start, hit.end, alias))
        expected_parts.append(unit.text[cursor : hit.start])
        expected_parts.append(alias)
        cursor = hit.end
    expected_parts.append(unit.text[cursor:])
    expected = {unit.id: "".join(expected_parts)}
    destination = tmp_path / "星海计划_虚构图片_脱敏.png"
    engine.render(source, destination, edits_by_unit={unit.id: edits})
    engine.verify(source, destination, originals=originals, expected_units=expected)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash

    with Image.open(source) as before, Image.open(destination) as after:
        after.load()
        assert before.size == after.size == (1480, 760)
        assert after.mode == "RGB"
        assert not after.info.get("Description") and not after.info.get("Author")
        assert not after.info.get("exif") and len(after.getexif()) == 0
        # 对每个含假敏感值的原始红字 ROI：源图存在原文字像素，导出图不残留任何红字像素。
        for value in ("星海计划", "13800138000", "lin.xiaolan@example.test", "6222021234567894", "晨星科技"):
            region = regions[value]
            assert _red_pixels(before, region) > 50, value
            assert _red_pixels(after, region) == 0, value
        # 非敏感标签用深色原文绘制，仍保留，证明不是整图涂黑。
        for prefix, _value, _suffix in rows:
            assert prefix in unit.text
        area = after.convert("RGB").crop((0, 40, 500, 720))
        after_pixels = list(area.get_flattened_data() if hasattr(area, "get_flattened_data") else area.getdata())
        assert any(r < 80 and g < 80 and b < 100 for r, g, b in after_pixels)

    recheck = engine.extract(destination)
    ocr_text = "\n".join(item.text for item in recheck.units)
    compact = "".join(ocr_text.split())
    for original in ("星海计划", "13800138000", "lin.xiaolan@example.test", "6222021234567894", "晨星科技"):
        assert "".join(original.split()) not in compact, (original, ocr_text)
    assert "虚构" in compact and "测试代号" in ocr_text


def test_verify_rejects_pixel_copy_and_invalid_edits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = tmp_path / "原始虚构.png"
    _make_synthetic(source)
    engine = ImageEngine("png")
    extracted = engine.extract(source)
    unit = extracted.units[0]
    hit = next(h for h in detect_text(unit.text, unit.id, []) if h.display_label == "手机号")
    original = unit.text[hit.start : hit.end]
    expected = {unit.id: unit.text[: hit.start] + "〈代号〉" + unit.text[hit.end :]}
    leaked = tmp_path / "未擦除.png"
    leaked.write_bytes(source.read_bytes())
    with pytest.raises(EngineError, match="仍检测到原始敏感值"):
        engine.verify(source, leaked, originals=[original], expected_units=expected)
    # 区间重叠或越界在绘制前被拒绝。
    with pytest.raises(EngineError, match="区间"):
        engine.render(source, tmp_path / "bad.png", edits_by_unit={unit.id: [RedactionEdit(0, 5, "x"), RedactionEdit(3, 8, "y")]})
    with pytest.raises(EngineError, match="区间"):
        engine.render(source, tmp_path / "bad2.png", edits_by_unit={unit.id: [RedactionEdit(0, len(unit.text) + 1, "x")]})
    with pytest.raises(EngineError, match="未知帧"):
        engine.render(source, tmp_path / "bad3.png", edits_by_unit={"img:9999": [RedactionEdit(0, 1, "x")]})
    # 像素总预算与帧数预算均明确失败。
    monkeypatch.setattr(image_module, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(EngineError, match="总像素"):
        _read_frames(source)
    monkeypatch.setattr(image_module, "MAX_IMAGE_PIXELS", 40_000_000)
    monkeypatch.setattr(image_module, "MAX_IMAGE_FRAMES", 0)
    with pytest.raises(EngineError, match="帧数"):
        _read_frames(source)


def test_api_png_end_to_end_export(tmp_path: Path):
    source = tmp_path / "供应商图片_虚构.png"
    _make_synthetic(source)
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    with TestClient(create_app(tmp_path / "data", session_token=TOKEN)) as client:
        assert client.post("/api/session", headers={"x-session-token": TOKEN}).status_code == 200
        project = client.post("/api/projects", json={"name": "图片脱敏验收（虚构）", "keywords": ["星海计划", "晨星科技"]})
        assert project.status_code == 201, project.text
        project_id = project.json()["id"]
        with source.open("rb") as handle:
            uploaded = client.post(f"/api/projects/{project_id}/records", files={"file": (source.name, handle)})
        assert uploaded.status_code == 201, uploaded.text
        record_id = uploaded.json()["recordId"]
        detail = client.get(f"/api/projects/{project_id}/records/{record_id}").json()
        assert detail["record"]["format"] == "png"
        values = {hit["value"] for hit in detail["hits"]}
        assert {"星海计划", "13800138000", "lin.xiaolan@example.test", "6222021234567894", "晨星科技"} <= values
        exported = client.post(f"/api/projects/{project_id}/exports")
        assert exported.status_code == 201, exported.text
        payload = exported.json()
        entry = payload["files"][0]
        assert entry["format"] == "png" and entry["relativePath"].endswith(".png")
        output = Path(payload["redactedDirectory"]) / entry["relativePath"]
        recheck = ImageEngine("png").extract(output)
        compact = "".join("\n".join(item.text for item in recheck.units).split())
        for original in ("星海计划", "13800138000", "lin.xiaolan@example.test", "6222021234567894", "晨星科技"):
            assert original not in compact, (original, compact)
        assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash
        mapping = Path(payload["manifestPath"]).read_text(encoding="utf-8")
        assert "13800138000" not in mapping and "lin.xiaolan@example.test" not in mapping


def test_jpeg_exif_tiff_and_multiframe_gif(tmp_path: Path):
    source_png = tmp_path / "base.png"
    _make_synthetic(source_png)
    with Image.open(source_png) as opened:
        base = opened.convert("RGB")
    for ext in ("jpg", "tif"):
        source = tmp_path / f"带元数据_虚构.{ext}"
        exif = Image.Exif()
        exif[0x010E] = "旧描述：13800138000"
        base.save(source, exif=exif)
        engine = ImageEngine(ext)
        extracted = engine.extract(source)
        unit = extracted.units[0]
        hit = next(h for h in detect_text(unit.text, unit.id, []) if h.display_label == "手机号")
        original = unit.text[hit.start : hit.end]
        alias = "〈手机号脱敏〉"
        expected = {unit.id: unit.text[: hit.start] + alias + unit.text[hit.end :]}
        output = tmp_path / f"已脱敏_虚构.{ext}"
        engine.render(source, output, edits_by_unit={unit.id: [RedactionEdit(hit.start, hit.end, alias)]})
        engine.verify(source, output, originals=[original], expected_units=expected)
        with Image.open(output) as result:
            assert result.mode == "RGB" and not result.info.get("exif")
            assert not (set(result.getexif()) - image_module._TIFF_STRUCTURAL_TAGS)
            assert result.getexif().get(0x010E) is None

    # 多帧：每帧各自 OCR、各自区间；保留帧数和逐帧停留时长，重新 OCR 不含两帧原文。
    font = _font()
    frames: list[Image.Image] = []
    for text in ("联系人：13800138000", "备用联系：13900139000"):
        frame = Image.new("RGB", (1000, 220), "white")
        ImageDraw.Draw(frame).text((60, 70), text, font=font, fill=(15, 23, 42))
        frames.append(frame)
    animated = tmp_path / "两帧_虚构.gif"
    frames[0].save(animated, save_all=True, append_images=frames[1:], duration=[160, 190], loop=0, disposal=2)
    engine = ImageEngine("gif")
    extracted = engine.extract(animated)
    assert [unit.id for unit in extracted.units] == ["img:0001", "img:0002"]
    edits: dict[str, list[RedactionEdit]] = {}
    originals: list[str] = []
    expected: dict[str, str] = {}
    for index, unit in enumerate(extracted.units, 1):
        hit = next(h for h in detect_text(unit.text, unit.id, []) if h.display_label == "手机号")
        originals.append(unit.text[hit.start : hit.end])
        alias = f"〈动图代号{index}〉"
        edits[unit.id] = [RedactionEdit(hit.start, hit.end, alias)]
        expected[unit.id] = unit.text[: hit.start] + alias + unit.text[hit.end :]
    output = tmp_path / "两帧_已脱敏_虚构.gif"
    engine.render(animated, output, edits_by_unit=edits)
    engine.verify(animated, output, originals=originals, expected_units=expected)
    recheck = engine.extract(output)
    assert len(recheck.units) == 2
    assert recheck.units[0].text.startswith("联系人") and recheck.units[1].text.startswith("备用联系")
    compact = ["".join(unit.text.split()) for unit in recheck.units]
    for original in originals:
        assert original not in compact[0] and original not in compact[1]
    with Image.open(output) as result:
        assert result.n_frames == 2
        durations = []
        for index in range(2):
            result.seek(index)
            durations.append(result.info.get("duration"))
        assert durations == [160, 190]
