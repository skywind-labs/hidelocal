"""位图 OCR 结果缓存：同像素复用、变更失效、有界容量和取消检查点。"""

from __future__ import annotations

import pytest
from PIL import Image

from offline_mask.domain.errors import AppError
from offline_mask.domain.task_control import cancellation_scope
from offline_mask.engines import image as image_engine


def _install_fake_engine(monkeypatch):
    calls: list[tuple[int, ...]] = []

    def fake_engine(pixels):
        calls.append(tuple(pixels.shape))
        return (
            [
                [
                    [[0, 0], [40, 0], [40, 14], [0, 14]],
                    "脱敏样例 13800138000",
                    0.99,
                ]
            ],
            None,
        )

    monkeypatch.setattr(image_engine, "_ocr_engine", lambda: fake_engine)
    monkeypatch.setattr(image_engine, "_OCR_CACHE_MAX", 2)
    image_engine._clear_ocr_lines_cache()
    return calls


def _rgb(value: int = 240) -> Image.Image:
    return Image.new("RGB", (120, 32), (value, value, value))


def test_ocr_cache_reuses_identical_pixels_and_rejects_stale_content(monkeypatch):
    calls = _install_fake_engine(monkeypatch)
    try:
        first = image_engine._ocr_lines(_rgb())
        assert calls == [(32, 120, 3)]
        assert first[0].text == "脱敏样例 13800138000"

        # 调用方修改返回列表不影响下一次命中；字节相同的新 Image 仍复用缓存。
        first.clear()
        second = image_engine._ocr_lines(_rgb())
        assert len(second) == 1 and second[0].text == "脱敏样例 13800138000"
        assert calls == [(32, 120, 3)]

        # 文件名/对象身份不参与缓存；像素改变必须重新 OCR，不能命中原图结果。
        changed = _rgb()
        changed.putpixel((0, 0), (0, 0, 0))
        assert image_engine._ocr_lines(changed)[0].text == "脱敏样例 13800138000"
        assert len(calls) == 2
    finally:
        image_engine._clear_ocr_lines_cache()


def test_ocr_cache_is_lru_bounded_and_keeps_cancellation_checkpoint(monkeypatch):
    calls = _install_fake_engine(monkeypatch)
    try:
        a, b, c = _rgb(230), _rgb(231), _rgb(232)
        image_engine._ocr_lines(a)
        image_engine._ocr_lines(b)
        image_engine._ocr_lines(a)  # 刷新 a 的最近使用顺序
        image_engine._ocr_lines(c)  # 容量 2，淘汰 b
        assert len(calls) == 3
        image_engine._ocr_lines(a)
        assert len(calls) == 3
        image_engine._ocr_lines(b)
        assert len(calls) == 4

        # 即使结果已在缓存里，也必须先响应协作取消，不启动 OCR。
        with pytest.raises(AppError) as info:
            with cancellation_scope(lambda: True):
                image_engine._ocr_lines(a)
        assert info.value.code == "TASK_CANCELLED"
        assert len(calls) == 4
    finally:
        image_engine._clear_ocr_lines_cache()
