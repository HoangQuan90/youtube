"""Build playback requests for physical Home Assistant media players."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit


MEDIA_PLAYER_ENTITY_ID = re.compile(r"^media_player\.[a-z0-9_]+$")
YOUTUBE_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
PLAY_MEDIA_FEATURE = 512
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}
DIRECT_AUDIO_TYPES = {
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".m3u8": "application/vnd.apple.mpegurl",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
}
ALLOWED_DIRECT_CONTENT_TYPES = {
    *DIRECT_AUDIO_TYPES.values(),
    "application/x-mpegurl",
}


class UnsupportedTargetMediaError(ValueError):
    """The source cannot be dispatched to this kind of HA media player."""


class UnsupportedCastMediaError(UnsupportedTargetMediaError):
    """The normalized item cannot be started by the YouTube Cast app."""


def normalize_target_entity_ids(
    value: Any, *, excluded: set[str] | None = None
) -> list[str]:
    """Validate, deduplicate and bound physical media player targets."""
    candidates = [value] if isinstance(value, str) else list(value or [])
    normalized = []
    for candidate in candidates:
        entity_id = str(candidate or "").strip()
        if (
            not MEDIA_PLAYER_ENTITY_ID.fullmatch(entity_id)
            or entity_id in (excluded or set())
        ):
            raise ValueError("invalid_target_entity")
        if entity_id not in normalized:
            normalized.append(entity_id)
    if not 1 <= len(normalized) <= 16:
        raise ValueError("invalid_target_entities")
    return normalized


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _safe_thumb_url(value: Any) -> str:
    cleaned = _clean_text(value)
    if not cleaned:
        return ""
    parsed = urlsplit(cleaned)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return ""
    return cleaned


def build_media_extra(
    item: dict[str, Any] | None,
    *,
    fallback_item: dict[str, Any] | None = None,
    target: str | None = None,
    source: str | None = None,
) -> dict[str, Any] | None:
    """Build Home Assistant ``play_media`` ``extra`` metadata for audio streams."""
    s_item = item if isinstance(item, dict) else {}
    f_item = fallback_item if isinstance(fallback_item, dict) else {}
    item_id = _clean_text(s_item.get("id")) or _clean_text(f_item.get("id"))
    item_url = _clean_text(s_item.get("url")) or _clean_text(f_item.get("url"))
    target_text = _clean_text(target)
    item_source = _clean_text(
        s_item.get("source") or f_item.get("source") or source
    ).lower()
    item_kind = _clean_text(s_item.get("kind") or f_item.get("kind")).lower()

    s_title = _clean_text(s_item.get("title"))
    f_title = _clean_text(f_item.get("title"))
    bare = {x for x in (item_id, item_url, target_text) if x}
    if s_title and s_title not in bare:
        title = s_title
    elif f_title:
        title = f_title
    elif s_title:
        title = s_title
    else:
        title = item_id or target_text
    if not title:
        return None

    artist = _clean_text(s_item.get("artist") or s_item.get("channel")) or _clean_text(
        f_item.get("artist") or f_item.get("channel")
    )
    thumb = _safe_thumb_url(s_item.get("thumbnail")) or _safe_thumb_url(
        f_item.get("thumbnail")
    )
    if (
        not thumb
        and item_source == "youtube"
        and item_kind == "video"
        and YOUTUBE_VIDEO_ID.fullmatch(item_id)
    ):
        thumb = f"https://i.ytimg.com/vi/{item_id}/hqdefault.jpg"

    metadata: dict[str, Any] = {"title": title}
    if artist:
        metadata["artist"] = artist
    if thumb:
        metadata["images"] = [{"url": thumb}]
    extra: dict[str, Any] = {"title": title, "metadata": metadata}
    if thumb:
        extra["thumb"] = thumb
    return extra


def build_stream_request(
    payload: dict[str, Any], *, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Build generic Home Assistant audio media from an add-on stream response."""
    stream_url = str(payload.get("stream_url") or "")
    parsed = urlsplit(stream_url)
    content_type = str(payload.get("media_content_type") or "audio/mpeg")
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or (
            not content_type.startswith("audio/")
            and content_type
            not in {"application/vnd.apple.mpegurl", "application/x-mpegurl"}
        )
    ):
        raise ValueError("invalid_stream_response")
    request: dict[str, Any] = {
        "media_content_id": stream_url,
        "media_content_type": content_type,
    }
    if extra:
        request["extra"] = extra
    return request


def build_direct_audio_request(
    stream_url: str,
    media_content_type: str | None = None,
    *,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize direct HTTP audio before any physical player is mutated."""
    stream_url = str(stream_url or "")
    if len(stream_url) > 2048:
        raise ValueError("invalid_http_audio_target")
    parsed = urlsplit(stream_url)
    hostname = (parsed.hostname or "").lower()
    if hostname in YOUTUBE_HOSTS or hostname.endswith(".youtube.com"):
        raise ValueError("invalid_http_audio_target")
    path = parsed.path.lower()
    inferred_type = next(
        (
            content_type
            for extension, content_type in DIRECT_AUDIO_TYPES.items()
            if path.endswith(extension)
        ),
        "audio/mpeg",
    )
    content_type = str(media_content_type or inferred_type)
    if content_type not in ALLOWED_DIRECT_CONTENT_TYPES:
        raise ValueError("invalid_http_audio_target")
    try:
        return build_stream_request(
            {
                "stream_url": stream_url,
                "media_content_type": content_type,
            },
            extra=extra,
        )
    except ValueError as error:
        raise ValueError("invalid_http_audio_target") from error


def _media_type_value(value: Any, fallback: str) -> str:
    """Return a Home Assistant media type as a plain string."""
    normalized = getattr(value, "value", value)
    return str(normalized or fallback)


def canonical_youtube_url(item: dict[str, Any]) -> str:
    """Build a canonical public YouTube URL from a normalized server item."""
    identifier = str(item.get("id") or "")
    if item.get("kind") == "video":
        url = f"https://www.youtube.com/watch?v={identifier}"
        if playlist_id := str(item.get("playlist_id") or ""):
            url = f"{url}&list={playlist_id}"
        return url
    return f"https://www.youtube.com/playlist?list={identifier}"


def build_target_capabilities(
    *,
    target_platform: str | None,
    target_device_class: str | None,
    supported_features: int | None,
) -> dict[str, Any]:
    """Describe which sources can be sent to one physical media player."""
    platform = str(target_platform or "").lower()
    device_class = str(target_device_class or "").lower()
    supports_play_media = supported_features is None or bool(
        int(supported_features) & PLAY_MEDIA_FEATURE
    )

    if platform == "cast":
        if device_class == "speaker":
            transport = "google_cast_audio"
        elif device_class == "tv":
            transport = "google_cast_video"
        else:
            transport = "google_cast_unknown"
    elif platform in {"androidtv", "androidtv_remote"}:
        transport = "android_tv"
    elif platform == "webostv":
        transport = "lg_webos"
    elif platform == "dlna_dmr":
        transport = "dlna"
    elif supports_play_media:
        transport = "generic_audio"
    else:
        transport = "unsupported"

    # TVs and Android boxes run the native YouTube app (with video); every other
    # play_media-capable speaker (Cast audio, DLNA, ESPHome, generic) receives
    # YouTube as a relayed audio stream, exactly like Zing.
    # Facebook đi cùng nhóm với Zing: một luồng chuyển tiếp, không có ứng dụng gốc trên
    # thiết bị. Thiếu nó ở đây thì `actions.py` lọc loa theo danh sách này sẽ loại SẠCH
    # mọi loa rồi báo "loa không hỗ trợ nguồn" — sai hẳn về nguyên nhân.
    sources = ["youtube", "zing", "facebook", "http"] if supports_play_media else []
    return {
        "transport": transport,
        "sources": sources,
        "supports_play_media": supports_play_media,
        "youtube_transport": (
            "native" if transport in NATIVE_YOUTUBE_TRANSPORTS else "audio"
        ),
    }


NATIVE_YOUTUBE_TRANSPORTS = {"google_cast_video", "android_tv", "lg_webos"}

# LG webOS TVs open YouTube through the launcher with the video ID as
# ``contentId``; ``media_player.play_media`` cannot start the native app there.
WEBOS_YOUTUBE_APP_ID = "youtube.leanback.v4"


def is_native_youtube_transport(transport: str | None) -> bool:
    """Return whether a transport plays YouTube through the native Cast app."""
    return transport in NATIVE_YOUTUBE_TRANSPORTS


def build_target_request(
    item: dict[str, Any],
    *,
    target_platform: str | None,
    requested_media_type: Any,
    target_device_class: str | None = None,
) -> dict[str, str]:
    """Build ``media_player.play_media`` data for the selected output entity."""
    if target_platform == "cast":
        if target_device_class == "speaker":
            raise UnsupportedTargetMediaError(
                "youtube_page_is_not_an_audio_stream"
            )
        if item.get("kind") != "video" or not item.get("id"):
            raise UnsupportedCastMediaError("cast_playlist_requires_video")
        payload = {
            "app_name": "youtube",
            "media_id": str(item["id"]),
        }
        if playlist_id := str(item.get("playlist_id") or ""):
            payload["playlist_id"] = playlist_id
        return {
            "media_content_type": "cast",
            "media_content_id": json.dumps(payload, separators=(",", ":")),
        }

    if target_platform in {"androidtv", "androidtv_remote"}:
        return {
            "media_content_type": "url",
            "media_content_id": canonical_youtube_url(item),
        }

    raise UnsupportedTargetMediaError("youtube_transport_unsupported")


#: Mọi giá trị `mode` mà schema service chấp nhận (dùng chung cho vol.In ở services.py/llm_api.py).
#: "audio" = chỉ âm thanh (kể cả trên TV); "video" = để TV/hộp mở ứng dụng YouTube gốc. Chất lượng hình do
#: ứng dụng trên thiết bị tự chọn — tích hợp KHÔNG điều khiển được, nên không có mức 360p…1080p ở đây
#: (đã gỡ vì là ô giả: không tới luồng nào ở đường action).
CHON_MODE_HOP_LE = ("audio", "video")


def build_target_call(
    item: dict[str, Any],
    *,
    target_platform: str | None,
    requested_media_type: Any,
    target_device_class: str | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Return ``(domain, service, data)`` that opens native YouTube on a player.

    Cast and Android TV go through ``media_player.play_media``; LG webOS needs
    ``webostv.command`` to launch the YouTube app on the requested video.
    """
    if target_platform == "webostv":
        if item.get("kind") != "video" or not item.get("id"):
            raise UnsupportedTargetMediaError("webos_playlist_requires_video")
        return (
            "webostv",
            "command",
            {
                "command": "system.launcher/launch",
                "payload": {
                    "id": WEBOS_YOUTUBE_APP_ID,
                    "contentId": str(item["id"]),
                },
            },
        )
    return (
        "media_player",
        "play_media",
        build_target_request(
            item,
            target_platform=target_platform,
            requested_media_type=requested_media_type,
            target_device_class=target_device_class,
        ),
    )


async def async_play_queue(
    hass: Any,
    entry: Any,
    queue_code: str,
    entity_ids: list[str],
    *,
    volume_level: float | None = None,
    mode: str | None = None,
    shuffle: bool | None = None,
    dispatch_fn: Any = None,
) -> dict[str, Any]:
    """Shared implementation to play a queue, select the track, and bind session to queue."""
    from .code_input import clean_code
    from .queue import ORDERS, QUEUE_KEY, detach_session_shuffle, pick_next
    from .queue_store import get_queue_store
    from .sessions import attach_session_queue, item_target

    code = clean_code(queue_code, "queue_code")
    if not QUEUE_KEY.fullmatch(code):
        raise ValueError("invalid_queue_code")

    store = get_queue_store(hass)
    queue = await store.async_get(code)
    items = queue.get("items") or []
    if not items:
        raise ValueError("queue_empty")

    if shuffle is True:
        item = pick_next({**queue, "order": ORDERS[1], "current": None, "played": []})
        if item is None:
            item = items[0]
    else:
        current_uid = queue.get("current")
        item = next((it for it in items if it.get("uid") == current_uid), None)
        if item is None:
            item = items[0]

    if dispatch_fn is None:
        from .services import async_dispatch
        dispatch_fn = async_dispatch

    target = item_target(item)
    source = str(item.get("source") or "youtube")
    result = await dispatch_fn(
        hass,
        entry,
        source=source,
        target=target,
        entity_ids=entity_ids,
        volume_level=volume_level,
        mode=mode,
        item=item,
    )

    change: dict[str, Any] = {
        "key": code,
        "action": "select",
        "uid": item["uid"],
    }
    if shuffle is True:
        change["order"] = ORDERS[1]
        change["reset_played"] = True
    elif shuffle is False:
        change["order"] = ORDERS[0]
    await store.async_change(change)

    if isinstance(result, dict) and result.get("session_id"):
        detach_session_shuffle(result["session_id"])
        attach_session_queue(result["session_id"], code)

    return result
