"""Tên/ảnh (`extra` của `play_media`) theo URL luồng vừa cấp từ Nguồn phương tiện, để cast.py gửi kèm cho loa Cast.

Không import Home Assistant để chạy được trong test đơn vị.
"""

from __future__ import annotations

from typing import Any

#: Số luồng nhớ tối đa; đầy thì bỏ luồng cũ nhất.
TOI_DA = 32

_EXTRA: dict[str, dict[str, Any]] = {}


def nho(url: str, extra: dict[str, Any] | None) -> None:
    _EXTRA.pop(url, None)
    if extra:
        _EXTRA[url] = extra
    while len(_EXTRA) > TOI_DA:
        del _EXTRA[next(iter(_EXTRA))]


def lay(url: str) -> dict[str, Any] | None:
    """`extra` của luồng, hoặc None nếu URL không do Nguồn phương tiện cấp."""
    return _EXTRA.get(url)


def xoa() -> None:
    _EXTRA.clear()
