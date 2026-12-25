"""Từ khoá tìm kiếm cho Nguồn phương tiện (media source) và bộ nhớ đệm kết quả.

Media source của Home Assistant KHÔNG có ô tìm kiếm (ô tìm của trình duyệt phương tiện chỉ gọi
`search_media` của chính loa đang chọn — loa Cast/DLNA… không biết YouTube). Nên từ khoá được gõ vào ô
`text` «Tìm kiếm» của tích hợp, còn media source đọc từ khoá ở đây để dựng thư mục kết quả và mục «Phát nhanh».

Không import Home Assistant để chạy được trong test đơn vị.
"""

from __future__ import annotations

import time
from typing import Any

#: Kết quả một từ khoá được dùng lại chừng này giây — mở thư mục rồi bấm phát không phải tìm lại (tìm mất tới 35 s).
HAN_GIAY = 900
#: Số từ khoá nhớ kết quả tối đa; đầy thì bỏ từ khoá cũ nhất.
TOI_DA = 20

_TU_KHOA: dict[str, str] = {}
_KET_QUA: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}


def chuan_hoa(query: Any) -> str:
    return " ".join(str(query or "").split())


def dat_tu_khoa(entry_id: str, query: Any) -> str:
    """Ghi từ khoá hiện tại của một máy chủ; trả từ khoá đã chuẩn hoá."""
    q = chuan_hoa(query)
    _TU_KHOA[str(entry_id)] = q
    return q


def tu_khoa(entry_id: str) -> str:
    return _TU_KHOA.get(str(entry_id), "")


def ket_qua_san(entry_id: str, query: Any, now: float | None = None) -> list[dict[str, Any]] | None:
    """Kết quả đã có trong bộ nhớ đệm (chưa hết hạn), hoặc None."""
    key = (str(entry_id), chuan_hoa(query).casefold())
    found = _KET_QUA.get(key)
    if found is None:
        return None
    if (now if now is not None else time.monotonic()) - found[0] > HAN_GIAY:
        _KET_QUA.pop(key, None)
        return None
    return found[1]


async def async_tim(client: Any, entry_id: str, query: Any) -> list[dict[str, Any]]:
    """Tìm qua add-on (có bộ nhớ đệm). Chỉ giữ các bài có id."""
    q = chuan_hoa(query)
    if not q:
        return []
    if (san := ket_qua_san(entry_id, q)) is not None:
        return san
    payload = await client.async_search(q)
    items = [
        item
        for item in (payload.get("items") if isinstance(payload, dict) else None) or []
        if isinstance(item, dict) and item.get("id")
    ]
    _KET_QUA[(str(entry_id), q.casefold())] = (time.monotonic(), items)
    while len(_KET_QUA) > TOI_DA:
        del _KET_QUA[min(_KET_QUA, key=lambda k: _KET_QUA[k][0])]
    return items


def xoa() -> None:
    _TU_KHOA.clear()
    _KET_QUA.clear()
