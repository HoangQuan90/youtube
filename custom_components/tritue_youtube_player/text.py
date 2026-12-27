"""Ô «Tìm kiếm»: từ khoá cho thư mục kết quả và mục «Phát nhanh» trong Nguồn phương tiện (xem tim_kiem.py)."""

from __future__ import annotations

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import tim_kiem
from .const import LOGGER
from .coordinator import YouTubePlayerConfigEntry
from .entity import YouTubePlayerEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: YouTubePlayerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media source search box."""
    async_add_entities([YouTubePlayerSearchText(entry)])


class YouTubePlayerSearchText(YouTubePlayerEntity, TextEntity, RestoreEntity):
    """Search words used by the «YouTube Player» media source."""

    _attr_icon = "mdi:magnify"
    _attr_translation_key = "search"
    _attr_mode = TextMode.TEXT
    _attr_native_min = 0
    _attr_native_max = 120

    def __init__(self, entry: YouTubePlayerConfigEntry) -> None:
        super().__init__(entry.runtime_data, entry)
        self._attr_unique_id = f"{entry.entry_id}_search"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        cu = await self.async_get_last_state()
        q = cu.state if cu and cu.state not in ("unknown", "unavailable") else ""
        tim_kiem.dat_tu_khoa(self.entry.entry_id, q)
        # Tìm trong trình duyệt phương tiện cũng đổi từ khoá: hiện ngay ở ô này (automation nghe được, còn sau khi khởi động lại).
        self.async_on_remove(tim_kiem.nghe_tu_khoa(self.entry.entry_id, self.async_write_ha_state))

    @property
    def native_value(self) -> str:
        return tim_kiem.tu_khoa(self.entry.entry_id)

    async def async_set_value(self, value: str) -> None:
        q = tim_kiem.dat_tu_khoa(self.entry.entry_id, value)
        self.async_write_ha_state()
        if q:
            # Tìm sẵn để mở thư mục kết quả / bấm «Phát nhanh» không phải chờ.
            self.hass.async_create_background_task(
                self._async_tim_san(q), f"{self.entity_id} tìm sẵn"
            )

    async def _async_tim_san(self, q: str) -> None:
        try:
            await tim_kiem.async_tim(self.coordinator.client, self.entry.entry_id, q)
        except Exception as error:  # noqa: BLE001 — chỉ là tìm sẵn; mở thư mục sẽ tìm lại và báo lỗi
            LOGGER.debug("Tìm sẵn «%s» lỗi: %s", q, error)
