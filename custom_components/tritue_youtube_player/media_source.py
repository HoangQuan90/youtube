"""«YouTube Player» trong Nguồn phương tiện (Media sources) của Home Assistant.

Duyệt phương tiện trên BẤT KỲ loa nào (Cast, DLNA, ESPHome, R1…) → Nguồn phương tiện → YouTube Player:
- ô tìm của chính trình duyệt phương tiện (`can_search`, HA 2026.8+): gõ tên bài, Enter, kết quả hiện ngay bên dưới;
- ⚡ Phát nhanh: một chạm phát bài đầu của từ khoá vừa tìm (chưa tìm thì bài vừa phát gần nhất);
- 🔍 Tìm bài hát: cũng ô tìm đó, kèm kết quả của lần tìm gần nhất (từ khoá có thể đặt qua ô text «Tìm kiếm»);
- 🕘 Đã phát gần đây; 📃 Playlist trong kho (phát cả playlist hoặc từng bài).

Bấm một bài thì Home Assistant gọi `play_media` của loa đang chọn với id `media-source://…`, loa hỏi lại
`async_resolve_media` ở đây: ta mở luồng âm thanh qua add-on và GHI PHIÊN cho loa đó (như action `play_on_players`)
để tự chuyển bài, Next/Stop trên thẻ… vẫn chạy như khi phát từ thẻ.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from homeassistant.components.media_player import (
    BrowseError,
    MediaClass,
    MediaType,
    SearchMedia,
    SearchMediaQuery,
)
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from . import lenh_cua_minh, thong_tin_luong, tim_kiem
from .actions import speaker_base_url
from .api import YouTubePlayerApiError
from .const import CONF_SHUFFLE_PLAYLIST_DEFAULT, DOMAIN, LOGGER
from .playback import build_direct_audio_request, build_media_extra, build_stream_request
from .queue import attach_session_shuffle, build_shuffle_queue, detach_session_shuffle
from .services import _virtual_players, async_cho_nhuong_xong
from .sessions import controller_id, detach_session_queue, item_target

TEN_NGUON = "YouTube Player"
#: Số bài «Đã phát gần đây» hiện trong thư mục.
SO_LICH_SU = 50
#: Kiểu khai cho từng bài khi duyệt. Phải là `audio/…`: DLNA, Cast, ESPHome, R1… chỉ giữ mục `audio/` và ẨN `music`.
KIEU_BAI = "audio/mpeg"
#: Ô text «Tìm kiếm» chỉ chứa được chừng này ký tự (text.py); link dài hơn vẫn tìm được nhưng không ghi vào ô.
TU_KHOA_TOI_DA = 120


@dataclass
class BaiPhat(PlayMedia):
    """Luồng kèm tên, ca sĩ, ảnh bìa: HA gọi `play_media` với id `media-source://…` mà KHÔNG kèm `extra`.

    `extra` cùng dạng với `play_media.extra` (loa R1 đọc); `didl_metadata` do `dlna_dmr` của HA đọc.
    Cast không đọc gì ở đây — xem cast.py."""

    extra: dict[str, Any] | None = None
    didl_metadata: Any = None


def tao_didl(url: str, mime_type: str, extra: dict[str, Any] | None) -> Any:
    """Thông tin bài theo chuẩn DLNA; None nếu máy này không có thư viện didl_lite (không có loa DLNA)."""
    if not extra:
        return None
    try:
        from didl_lite import didl_lite
    except ImportError:
        return None
    them = {}
    if artist := extra["metadata"].get("artist"):
        them["artist"] = artist
    if thumb := extra.get("thumb"):
        them["album_art_uri"] = thumb
    return didl_lite.MusicTrack(
        id="0",
        parent_id="-1",
        title=extra["title"],
        restricted="1",
        resources=[didl_lite.Resource(url, f"http-get:*:{mime_type}:*")],
        **them,
    )


async def async_get_media_source(hass: HomeAssistant) -> YouTubeMediaSource:
    """Set up the YouTube Player media source."""
    return YouTubeMediaSource(hass)


def ma_bai(item: Mapping[str, Any]) -> str:
    """Mã (base64url) của một bài trong id media source: nguồn + target + tên để ghi phiên/hiện tên."""
    data = {
        "s": str(item.get("source") or "youtube"),
        "t": item_target(dict(item)),
        "i": str(item.get("id") or ""),
        "n": str(item.get("title") or "")[:120],
        "a": str(item.get("artist") or item.get("channel") or "")[:80],
        "h": str(item.get("thumbnail") or "")[:300],
    }
    raw = json.dumps({k: v for k, v in data.items() if v}, ensure_ascii=False, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def giai_ma_bai(code: str) -> dict[str, Any]:
    """Ngược lại của `ma_bai`; mã hỏng → ValueError."""
    try:
        raw = base64.urlsafe_b64decode(code + "=" * (-len(code) % 4))
        data = json.loads(raw.decode())
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid_item") from error
    if not isinstance(data, dict) or not data.get("t"):
        raise ValueError("invalid_item")
    item = {
        "source": str(data.get("s") or "youtube"),
        "url": str(data["t"]),
        "id": str(data.get("i") or ""),
        "title": str(data.get("n") or ""),
        "artist": str(data.get("a") or ""),
        "thumbnail": str(data.get("h") or ""),
    }
    return {k: v for k, v in item.items() if v}


def ten_bai(item: Mapping[str, Any]) -> str:
    title = str(item.get("title") or item.get("id") or "YouTube")
    if artist := str(item.get("artist") or item.get("channel") or ""):
        title = f"{title} — {artist}"
    return title


class YouTubeMediaSource(MediaSource):
    """Browse search results, history and playlists; play them on the selected speaker."""

    name = TEN_NGUON

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    # ---------- máy chủ (config entry) ----------

    def _cac_may(self) -> list[Any]:
        return [
            entry
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.state is ConfigEntryState.LOADED and getattr(entry, "runtime_data", None)
        ]

    def _may(self, entry_id: str) -> Any:
        for entry in self._cac_may():
            if entry.entry_id == entry_id:
                return entry
        raise Unresolvable("Máy phát YouTube Player chưa sẵn sàng")

    # ---------- duyệt ----------

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        """Return the folder for ``item.identifier``."""
        identifier = item.identifier or ""
        if not identifier:
            entries = self._cac_may()
            if len(entries) == 1:
                return await self._async_goc_may(entries[0], identifier=None)
            return self._thu_muc(
                None,
                TEN_NGUON,
                [self._thu_muc(e.entry_id, e.title, None) for e in entries],
                media_class=MediaClass.APP,
            )
        entry_id, _, rest = identifier.partition("/")
        entry = self._may(entry_id)
        kind, _, arg = rest.partition("/")
        try:
            if not kind:
                return await self._async_goc_may(entry, identifier=entry_id)
            if kind == "search":
                return await self._async_ket_qua(entry)
            if kind == "history":
                return await self._async_lich_su(entry)
            if kind == "playlists":
                return await self._async_cac_playlist(entry)
            if kind == "playlist" and arg:
                return await self._async_mot_playlist(entry, arg)
        except YouTubePlayerApiError as error:
            raise Unresolvable(f"Máy phát YouTube Player không trả lời: {error}") from error
        raise Unresolvable(f"Không có mục {identifier}")

    async def _async_goc_may(self, entry: Any, *, identifier: str | None) -> BrowseMediaSource:
        eid = entry.entry_id
        q = tim_kiem.tu_khoa(eid)
        san = tim_kiem.ket_qua_san(eid, q) if q else None
        if q:
            nhanh = f"⚡ Phát nhanh: {ten_bai(san[0])}" if san else f"⚡ Phát nhanh: «{q}»"
        else:
            nhanh = "⚡ Phát nhanh: bài vừa phát gần nhất"
        children = [
            BrowseMediaSource(
                domain=DOMAIN,
                identifier=f"{eid}/quick",
                media_class=MediaClass.TRACK,
                media_content_type=KIEU_BAI,
                title=nhanh,
                can_play=True,
                can_expand=False,
                thumbnail=(str(san[0].get("thumbnail") or "") or None) if san else None,
            )
        ]
        children.append(self._thu_muc(f"{eid}/search", f"🔍 Kết quả tìm: «{q}»" if q else "🔍 Tìm bài hát", None))
        children.append(self._thu_muc(f"{eid}/history", "🕘 Đã phát gần đây", None))
        children.append(self._thu_muc(f"{eid}/playlists", "📃 Playlist", None))
        title = TEN_NGUON if identifier is None else entry.title
        return self._thu_muc(identifier, title, children, media_class=MediaClass.APP, can_search=True)

    async def _async_ket_qua(self, entry: Any) -> BrowseMediaSource:
        q = tim_kiem.tu_khoa(entry.entry_id)
        items = await tim_kiem.async_tim(entry.runtime_data.client, entry.entry_id, q) if q else []
        title = f"🔍 «{q}»" if q else "🔍 Tìm bài hát"
        return self._thu_muc(f"{entry.entry_id}/search", title, [self._bai(entry, i) for i in items], can_search=True)

    async def async_search_media(self, item: MediaSourceItem, query: SearchMediaQuery) -> SearchMedia:
        """Search box of the media browser: songs for the typed words, listed right below the box."""
        entry_id = (item.identifier or "").partition("/")[0]
        entries = [e for e in self._cac_may() if not entry_id or e.entry_id == entry_id]
        if len(entries) != 1:
            raise BrowseError("Mở một máy phát YouTube Player đang chạy rồi tìm")
        entry = entries[0]
        q = tim_kiem.chuan_hoa(query.search_query)
        try:
            items = await tim_kiem.async_tim(entry.runtime_data.client, entry.entry_id, q)
        except YouTubePlayerApiError as error:
            raise BrowseError(f"Máy phát YouTube Player không tìm được: {error}") from error
        if q and len(q) <= TU_KHOA_TOI_DA:
            # «Phát nhanh» và mục 🔍 theo từ khoá vừa tìm.
            tim_kiem.dat_tu_khoa(entry.entry_id, q)
        return SearchMedia(result=[self._bai(entry, i) for i in items])

    async def _async_lich_su(self, entry: Any) -> BrowseMediaSource:
        payload = await entry.runtime_data.client.async_history()
        items = [i for i in payload.get("items") or [] if isinstance(i, dict) and i.get("id")]
        return self._thu_muc(
            f"{entry.entry_id}/history", "🕘 Đã phát gần đây",
            [self._bai(entry, i) for i in items[:SO_LICH_SU]],
        )

    async def _async_cac_playlist(self, entry: Any) -> BrowseMediaSource:
        data = await entry.runtime_data.client.async_playlists()
        children = []
        for p in data.get("playlists") or []:
            if not isinstance(p, dict) or not p.get("id"):
                continue
            items = p.get("items") if isinstance(p.get("items"), list) else []
            anh = next((str(i.get("thumbnail")) for i in items if isinstance(i, dict) and i.get("thumbnail")), None)
            children.append(
                self._thu_muc(
                    f"{entry.entry_id}/playlist/{p['id']}",
                    f"{p.get('name') or p['id']} ({len(items)} bài)",
                    None,
                    media_class=MediaClass.PLAYLIST,
                    thumbnail=anh,
                    can_play=bool(items),
                )
            )
        return self._thu_muc(f"{entry.entry_id}/playlists", "📃 Playlist", children,
                             children_media_class=MediaClass.PLAYLIST)

    async def _async_mot_playlist(self, entry: Any, pid: str) -> BrowseMediaSource:
        found = await self._async_tim_playlist(entry, pid)
        items = [i for i in found.get("items") or [] if isinstance(i, dict) and item_target(i)]
        return self._thu_muc(
            f"{entry.entry_id}/playlist/{pid}",
            str(found.get("name") or pid),
            [self._bai(entry, i) for i in items],
            media_class=MediaClass.PLAYLIST,
            can_play=bool(items),
        )

    async def _async_tim_playlist(self, entry: Any, pid: str) -> dict[str, Any]:
        data = await entry.runtime_data.client.async_playlists()
        found = next(
            (p for p in data.get("playlists") or [] if isinstance(p, dict) and p.get("id") == pid), None
        )
        if not found:
            raise Unresolvable("Không tìm thấy playlist")
        return found

    @staticmethod
    def _bai(entry: Any, item: Mapping[str, Any]) -> BrowseMediaSource:
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=f"{entry.entry_id}/play/{ma_bai(item)}",
            media_class=MediaClass.TRACK,
            media_content_type=KIEU_BAI,
            title=ten_bai(item),
            can_play=True,
            can_expand=False,
            thumbnail=str(item.get("thumbnail") or "") or None,
        )

    @staticmethod
    def _thu_muc(
        identifier: str | None,
        title: str,
        children: list[BrowseMediaSource] | None,
        *,
        media_class: MediaClass = MediaClass.DIRECTORY,
        children_media_class: MediaClass = MediaClass.TRACK,
        thumbnail: str | None = None,
        can_play: bool = False,
        can_search: bool = False,
    ) -> BrowseMediaSource:
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=identifier,
            media_class=media_class,
            media_content_type=MediaType.PLAYLIST if media_class == MediaClass.PLAYLIST else "",
            title=title,
            can_play=can_play,
            can_expand=True,
            children=children,
            children_media_class=children_media_class,
            thumbnail=thumbnail,
            can_search=can_search,
        )

    # ---------- phát ----------

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """Open an audio stream for the chosen item and record the speaker's session."""
        entry_id, _, rest = (item.identifier or "").partition("/")
        entry = self._may(entry_id)
        kind, _, arg = rest.partition("/")
        playlist_id = None
        shuffle_queue = None
        try:
            if kind == "play" and arg:
                bai = giai_ma_bai(arg)
            elif kind == "quick":
                bai = await self._async_bai_nhanh(entry)
            elif kind == "playlist" and arg:
                bai, shuffle_queue = await self._async_dau_playlist(entry, arg)
                playlist_id = arg
            else:
                raise Unresolvable(f"Không phát được mục {item.identifier}")
            return await self._async_phat(entry, bai, item.target_media_player,
                                          playlist_id=playlist_id, shuffle_queue=shuffle_queue)
        except ValueError as error:
            raise Unresolvable(f"Không phát được bài này ({error})") from error
        except YouTubePlayerApiError as error:
            raise Unresolvable(f"Máy phát YouTube Player không mở được bài: {error}") from error

    async def _async_bai_nhanh(self, entry: Any) -> dict[str, Any]:
        """Bài đầu của từ khoá đang gõ; chưa gõ thì bài vừa phát gần nhất."""
        if q := tim_kiem.tu_khoa(entry.entry_id):
            items = await tim_kiem.async_tim(entry.runtime_data.client, entry.entry_id, q)
            if not items:
                raise Unresolvable(f"Không tìm thấy bài nào cho «{q}»")
            return items[0]
        payload = await entry.runtime_data.client.async_history()
        items = [i for i in payload.get("items") or [] if isinstance(i, dict) and item_target(i)]
        if not items:
            raise Unresolvable("Chưa có từ khoá tìm kiếm và chưa phát bài nào")
        return items[0]

    async def _async_dau_playlist(self, entry: Any, pid: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Bài đầu (hoặc bài ngẫu nhiên nếu bật «Phát playlist ngẫu nhiên mặc định»), như `play_playlist`."""
        found = await self._async_tim_playlist(entry, pid)
        items = [i for i in found.get("items") or [] if isinstance(i, dict) and item_target(i)]
        if not items:
            raise Unresolvable("Playlist trống")
        options = getattr(entry, "options", None)
        if isinstance(options, Mapping) and options.get(CONF_SHUFFLE_PLAYLIST_DEFAULT, False):
            shuffle_queue, first = build_shuffle_queue(items)
            return first, shuffle_queue
        return items[0], None

    async def _async_phat(
        self,
        entry: Any,
        bai: dict[str, Any],
        loa: str | None,
        *,
        playlist_id: str | None = None,
        shuffle_queue: dict[str, Any] | None = None,
    ) -> PlayMedia:
        client = entry.runtime_data.client
        source = str(bai.get("source") or "youtube")
        target = item_target(bai)
        if not target:
            raise ValueError("invalid_item")

        if loa and loa in _virtual_players(self.hass, entry):
            # Chính «Trình phát» của tích hợp: nó tự phát URL YouTube ra loa mặc định (xem media_player.py).
            return PlayMedia(target, "audio/mpeg")

        if source == "http":
            req = build_direct_audio_request(target, None)
        else:
            stream = await client.async_create_stream(
                source, target, public_base_url=speaker_base_url(self.hass, client)
            )
            req = build_stream_request(stream)

        phien: dict[str, Any] = {}
        if loa:
            # Ghi phiên cho loa (loa rời phiên cũ nếu có) — tự chuyển bài, Next/Stop trên thẻ dùng phiên này.
            lenh_cua_minh.danh_dau([loa])
            with lenh_cua_minh.dang_gui([loa]):
                await async_cho_nhuong_xong(self.hass, entry)
                recorded = await client.async_update_session(
                    source,
                    target,
                    [loa],
                    media_content_type=req["media_content_type"],
                    controller=controller_id(entry.entry_id),
                    playlist_id=playlist_id,
                )
            phien = recorded.get("session") or {}
            sid = phien.get("session_id")
            if sid:
                detach_session_queue(sid)
                if shuffle_queue is not None:
                    attach_session_shuffle(sid, shuffle_queue)
                else:
                    detach_session_shuffle(sid)
            with suppress(Exception):
                await entry.runtime_data.async_request_refresh()
            LOGGER.debug("Nguồn phương tiện: phát «%s» ra %s", bai.get("title") or target, loa)
        url, kieu = req["media_content_id"], req["media_content_type"]
        extra = build_media_extra(phien.get("item"), fallback_item=bai, target=target, source=source)
        thong_tin_luong.nho(url, extra)
        return BaiPhat(url, kieu, extra=extra, didl_metadata=tao_didl(url, kieu, extra))
