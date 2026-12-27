"""Google Cast: gửi kèm tên bài và ảnh bìa khi phát từ Nguồn phương tiện «YouTube Player».

Tích hợp Cast của HA giải `media-source://…` ra URL rồi chỉ dùng `extra` của lệnh gọi, mà trình duyệt phương tiện không
gửi `extra` → loa không có tên/ảnh. HA hỏi các «cast platform» (tệp này) trước khi tự phát: URL do media_source.py vừa
cấp thì ta phát kèm thông tin bài, còn lại trả False để HA phát như thường.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.media_player import BrowseMedia
from homeassistant.core import HomeAssistant

from . import thong_tin_luong
from .const import LOGGER


async def async_get_media_browser_root_object(hass: HomeAssistant, cast_type: str) -> list[BrowseMedia]:
    """No extra root folder: songs are browsed through the media source."""
    return []


async def async_browse_media(
    hass: HomeAssistant, media_content_type: str, media_content_id: str, cast_type: str
) -> BrowseMedia | None:
    """Nothing to browse here."""
    return None


def _phat(chromecast: Any, data: dict[str, Any]) -> None:
    from pychromecast.quick_play import quick_play

    quick_play(chromecast, "default_media_receiver", data)


async def async_play_media(
    hass: HomeAssistant, cast_entity_id: str, chromecast: Any, media_type: str, media_id: str
) -> bool:
    """Play a stream issued by our media source, with its title and cover."""
    if (extra := thong_tin_luong.lay(media_id)) is None:
        return False
    try:
        await hass.async_add_executor_job(
            _phat, chromecast, {"media_id": media_id, "media_type": media_type, **extra}
        )
    except Exception as error:  # noqa: BLE001 — để HA tự phát (và tự báo lỗi) như khi không có tệp này
        LOGGER.debug("Cast %s: không gửi được kèm tên/ảnh: %s", cast_entity_id, error)
        return False
    return True
