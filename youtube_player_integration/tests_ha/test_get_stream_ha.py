"""Action `get_stream`: trả luồng của một bài cho tích hợp khác tự phát, không tạo phiên và không gửi lệnh tới loa nào."""
import pytest
from homeassistant.exceptions import ServiceValidationError

from test_sessions_ha import (  # noqa: F401 — fixture dùng chung
    DOMAIN,
    _phien,
    _setup,
    addon_server,
    auto_enable_custom_integrations,
)


async def test_get_stream_tra_luong_khong_tao_phien(hass, addon_server):
    entry, calls = await _setup(hass, addon_server)
    truoc = len(calls)
    kq = await hass.services.async_call(DOMAIN, "get_stream", {"target": "dQw4w9WgXcQ"}, blocking=True, return_response=True)
    assert "/api/stream/" in kq["stream_url"] and kq["media_content_type"].startswith("audio/") and kq["expires_in"] == 3600
    await entry.runtime_data.async_refresh()
    assert _phien(hass) == [] and len(calls) == truoc


async def test_get_stream_ma_sai_bao_loi(hass, addon_server):
    await _setup(hass, addon_server)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "get_stream", {"target": "khong hop le"}, blocking=True, return_response=True)
