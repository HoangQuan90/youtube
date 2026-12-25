"""Media player entity for TriTue YouTube Player."""

from __future__ import annotations

from contextlib import suppress
from datetime import datetime
from typing import Any

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    BrowseMedia,
    DOMAIN as MEDIA_PLAYER_DOMAIN,
    MediaClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    SearchMedia,
    SearchMediaQuery,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import InvalidTargetError, YouTubePlayerApiError
from .const import CONF_TARGET_ENTITY_ID, DOMAIN, LOGGER
from .dung_loa import async_dung_loa_luong
from .coordinator import YouTubePlayerConfigEntry
from .entity import YouTubePlayerEntity
from .sessions import active_sessions, compact_sessions, is_controlled_by
from .playback import (
    UnsupportedCastMediaError,
    UnsupportedTargetMediaError,
    build_target_call,
    canonical_youtube_url,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: YouTubePlayerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media player entity."""
    async_add_entities([TriTueYouTubePlayer(entry)])


class TriTueYouTubePlayer(YouTubePlayerEntity, MediaPlayerEntity):
    """Control the player page through Home Assistant."""

    _attr_supported_features = (
        MediaPlayerEntityFeature.PLAY_MEDIA
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.BROWSE_MEDIA
        | MediaPlayerEntityFeature.SEARCH_MEDIA
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.PLAY
    )
    _attr_translation_key = "player"

    def __init__(self, entry: YouTubePlayerConfigEntry) -> None:
        super().__init__(entry.runtime_data, entry)
        self._attr_unique_id = f"{entry.entry_id}_player"

    @property
    def target_entity_id(self) -> str:
        """Return the configured physical playback target."""
        return str(self.entry.options.get(CONF_TARGET_ENTITY_ID) or "")

    @property
    def target_state(self) -> State | None:
        """Return the current target entity state, if configured and loaded."""
        if not self.target_entity_id:
            return None
        return self.hass.states.get(self.target_entity_id)

    @property
    def assumed_state(self) -> bool:
        """Only assume state when playback is limited to the web player."""
        return not bool(self.target_entity_id)

    @property
    def state(self) -> MediaPlayerState:
        """Mirror the physical target, or return the server-side player state."""
        if target_state := self.target_state:
            try:
                return MediaPlayerState(target_state.state)
            except ValueError:
                pass
        if self.coordinator.data.get("state") == "playing":
            return MediaPlayerState.PLAYING
        return MediaPlayerState.IDLE

    @property
    def session(self) -> dict[str, Any]:
        """Return the current shared add-on playback session."""
        value = self.coordinator.data.get("session") or {}
        return value if isinstance(value, dict) else {}

    @property
    def current_item(self) -> dict[str, Any]:
        """Return rich session metadata with the v1 item as a fallback."""
        value = self.session.get("item") or self.coordinator.data.get("item") or {}
        return value if isinstance(value, dict) else {}

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the selected output and dispatch mode."""
        queue = self.session.get("queue") or {}
        return {
            "config_entry_id": self.entry.entry_id,
            "target_entity_id": self.target_entity_id or None,
            "target_platform": self._target_platform(),
            "session_source": self.current_item.get("source"),
            "session_revision": self.session.get("revision"),
            "output_entity_ids": self.session.get("output_entity_ids") or [],
            "queue_index": queue.get("index", -1),
            "queue_size": len(queue.get("items") or []),
            "session_updated_at": self.session.get("updated_at"),
            "session_supported_actions": self.session.get("supported_actions") or [],
            # One entry per group of speakers playing (no queues, to stay small).
            "sessions": compact_sessions(self.coordinator.data),
        }

    @property
    def media_content_id(self) -> str | None:
        """Return the current YouTube identifier."""
        return self.current_item.get("id")

    @property
    def media_content_type(self) -> str | None:
        """Return whether the current item is a video or playlist."""
        return self.current_item.get("media_content_type") or self.current_item.get(
            "kind"
        )

    @property
    def media_title(self) -> str | None:
        """Return title metadata retained from add-on search results."""
        return self.current_item.get("title") or self.media_content_id

    @property
    def media_artist(self) -> str | None:
        """Return the current artist/channel."""
        return self.current_item.get("artist")

    @property
    def media_album_name(self) -> str | None:
        """Return the current album when the provider supplies one."""
        return self.current_item.get("album")

    @property
    def media_duration(self) -> int | None:
        """Return duration in seconds."""
        value = self.session.get("duration") or self.current_item.get("duration")
        return int(value) if value else None

    @property
    def media_position(self) -> int | None:
        """Return the server's last known playback position."""
        if self.state == MediaPlayerState.IDLE:
            return None
        return int(self.session.get("position") or 0)

    @property
    def media_position_updated_at(self) -> datetime | None:
        """Return when the server last updated position/state metadata."""
        value = self.session.get("updated_at")
        if not value:
            return None
        try:
            return datetime.fromisoformat(str(value))
        except ValueError:
            return None

    @property
    def media_image_url(self) -> str | None:
        """Return a YouTube thumbnail for video items."""
        item = self.current_item
        if thumbnail := item.get("thumbnail"):
            return thumbnail
        if item.get("kind") == "video" and item.get("id"):
            return f"https://i.ytimg.com/vi/{item['id']}/hqdefault.jpg"
        return None

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Show recent items and expose native Home Assistant search."""
        try:
            payload = await self.coordinator.client.async_history()
        except YouTubePlayerApiError as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="communication_error"
            ) from error
        children = [
            self._browse_item(item)
            for item in payload.get("items") or []
            if isinstance(item, dict) and item.get("id")
        ]
        return BrowseMedia(
            title="TriTue YouTube Player",
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.MUSIC,
            media_content_id="history",
            can_play=False,
            can_expand=True,
            children=children,
            children_media_class=MediaClass.TRACK,
            can_search=True,
            search_media_classes=[MediaClass.TRACK, MediaClass.VIDEO],
        )

    async def async_search_media(self, query: SearchMediaQuery) -> SearchMedia:
        """Search songs through the add-on's metadata-only search endpoint."""
        search_query = query.search_query.strip()
        if not search_query:
            return SearchMedia(result=[])
        try:
            payload = await self.coordinator.client.async_search(search_query)
        except YouTubePlayerApiError as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="search_error"
            ) from error
        return SearchMedia(
            result=[
                self._browse_item(item, media_type=MediaType.MUSIC)
                for item in payload.get("items") or []
                if isinstance(item, dict) and item.get("id")
            ]
        )

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Send YouTube media to the web player and selected HA media player."""
        if media_source.is_media_source_id(media_id):
            # Mục chọn từ Nguồn phương tiện «YouTube Player» (media_source.py trả về URL YouTube của bài).
            resolved = await media_source.async_resolve_media(
                self.hass, media_id, self.entity_id
            )
            media_id = resolved.url
        if self.target_entity_id:
            self._target_or_raise()
        try:
            played = await self.coordinator.client.async_play(media_id)
        except InvalidTargetError as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="invalid_target"
            ) from error
        except YouTubePlayerApiError as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="communication_error"
            ) from error

        session_revision = played.get("session_revision")
        if self.target_entity_id:
            try:
                updated = await self.coordinator.client.async_update_session(
                    "youtube",
                    media_id,
                    [self.target_entity_id],
                    media_content_type=None,
                    volume_level=None,
                )
                session_revision = (updated.get("session") or {}).get(
                    "revision", session_revision
                )
                await self._async_play_on_target(played.get("item") or {}, media_type)
            except YouTubePlayerApiError as error:
                await self._async_rollback_session(session_revision)
                await self.coordinator.async_request_refresh()
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="communication_error",
                ) from error
            except HomeAssistantError:
                await self._async_rollback_session(session_revision)
                await self.coordinator.async_request_refresh()
                raise
        await self.coordinator.async_request_refresh()

    async def _async_rollback_session(self, revision: Any) -> None:
        """Stop only the session revision created by this entity command."""
        if not isinstance(revision, int):
            return
        with suppress(YouTubePlayerApiError):
            await self.coordinator.client.async_stop(
                expected_revision=revision
            )

    async def async_media_stop(self) -> None:
        """Dừng hẳn: mọi loa đang phát luồng của máy phát TRƯỚC, rồi mới báo máy phát.

        Trước 0.27.8 gọi máy phát trước — máy phát chết (add-on dừng) thì lỗi ngay, không bao giờ tới bước dừng loa;
        còn máy phát đã quên phiên thì loa không nằm trong phiên nào nên không ai dừng nó."""
        da_dung = await async_dung_loa_luong(
            self.hass, them=[self.target_entity_id] if self.target_entity_id else [],
            ly_do="Stop trên thực thể YouTube")
        try:
            await self.coordinator.client.async_stop()
        except YouTubePlayerApiError as error:
            if not da_dung:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="communication_error"
                ) from error
            LOGGER.warning("Stop: đã dừng loa nhưng máy phát không nhận lệnh: %s", error)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self) -> None:
        """Tắt = dừng hẳn (issue #3: `turn_off` báo ServiceNotSupported — tắt nhạc ban đêm là nhu cầu hay gặp)."""
        await self.async_media_stop()

    async def async_media_pause(self) -> None:
        """Tạm dừng các loa đang phát phiên do tích hợp này điều khiển (loa nào có PAUSE)."""
        await self._chuyen_xuong_loa("media_pause", MediaPlayerEntityFeature.PAUSE)

    async def async_media_play(self) -> None:
        """Phát tiếp trên các loa của phiên (loa nào có PLAY)."""
        await self._chuyen_xuong_loa("media_play", MediaPlayerEntityFeature.PLAY)

    async def _chuyen_xuong_loa(self, service: str, feature: int) -> None:
        loa = [
            entity_id
            for session in active_sessions(self.coordinator.data)
            if is_controlled_by(session, self.entry.entry_id)
            for entity_id in session.get("output_entity_ids") or []
            if (state := self.hass.states.get(entity_id)) is not None
            and int(state.attributes.get("supported_features") or 0) & feature
        ]
        if loa:
            await self.hass.services.async_call(
                MEDIA_PLAYER_DOMAIN, service, blocking=True, target={ATTR_ENTITY_ID: sorted(set(loa))}
            )

    def _target_or_raise(self) -> str:
        """Return a loaded physical target which is not this virtual player."""
        target = self.target_entity_id
        if not target or self.hass.states.get(target) is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="target_unavailable"
            )
        if target == self.entity_id:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="invalid_target_entity"
            )
        return target

    def _target_platform(self) -> str | None:
        """Return the integration platform which owns the selected entity."""
        if not self.target_entity_id:
            return None
        registry_entry = er.async_get(self.hass).async_get(self.target_entity_id)
        return registry_entry.platform if registry_entry else None

    def _target_device_class(self) -> str | None:
        """Return the HA device class used to distinguish screens from speakers."""
        if target_state := self.target_state:
            return target_state.attributes.get("device_class")
        return None

    async def _async_play_on_target(
        self, item: dict[str, Any], media_type: MediaType | str
    ) -> None:
        """Dispatch normalized media to the configured physical entity."""
        target = self._target_or_raise()
        try:
            domain, service, service_data = build_target_call(
                item,
                target_platform=self._target_platform(),
                target_device_class=self._target_device_class(),
                requested_media_type=media_type,
            )
        except UnsupportedCastMediaError as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="cast_playlist_requires_video",
            ) from error
        except UnsupportedTargetMediaError as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="target_source_unsupported",
            ) from error

        await self.hass.services.async_call(
            domain,
            service,
            service_data,
            blocking=True,
            target={ATTR_ENTITY_ID: target},
        )

    @staticmethod
    def _browse_item(
        item: dict[str, Any], *, media_type: MediaType = MediaType.VIDEO
    ) -> BrowseMedia:
        """Convert stable API metadata into a playable HA browser item."""
        title = str(item.get("title") or item.get("id") or "YouTube")
        if channel := str(item.get("artist") or item.get("channel") or ""):
            title = f"{title} — {channel}"
        return BrowseMedia(
            title=title,
            media_class=MediaClass.TRACK,
            media_content_type=media_type,
            media_content_id=str(item.get("url") or canonical_youtube_url(item)),
            can_play=True,
            can_expand=False,
            thumbnail=str(item.get("thumbnail") or "") or None,
        )
