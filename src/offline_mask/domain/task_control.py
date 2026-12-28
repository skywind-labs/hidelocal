from __future__ import annotations

"""线程局部的协作取消信号，供本机导出线程内的 OCR / 页面循环检查。"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from .errors import AppError

CancellationProbe = Callable[[], bool]
_ACTIVE_CANCEL: ContextVar[CancellationProbe | None] = ContextVar("offline_mask_active_cancel", default=None)


@contextmanager
def cancellation_scope(cancel: CancellationProbe | None) -> Iterator[None]:
    token = _ACTIVE_CANCEL.set(cancel)
    try:
        yield
    finally:
        _ACTIVE_CANCEL.reset(token)


def checkpoint() -> None:
    """在安全点检查取消；不会强制打断正在运行的单次 OCR/XML 解析调用。"""

    probe = _ACTIVE_CANCEL.get()
    if probe is not None and probe():
        raise AppError("导出任务已取消；临时副本已清理，未发布新版本", code="TASK_CANCELLED", status_code=409)
