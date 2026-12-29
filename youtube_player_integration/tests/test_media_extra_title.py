"""Tests verifying ``play_media`` ``extra`` metadata propagation across playback paths.

Runs both against real modern Home Assistant (CI) and against older/minimal HA
environments by installing temporary shims inside a synthetic package per test
in ``MediaExtraTitleTests.setUp`` and always restoring everything via
``addCleanup``, leaving zero import-time or post-test side effects.
"""

from __future__ import annotations

import importlib
import json
import random
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import voluptuous as vol
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPONENT_DIR = ROOT / "custom_components" / "tritue_youtube_player"
PKG = "tritue_youtube_player_media_extra_test"

class _ShimState:
    def __init__(self) -> None:
        self.mod_backups: dict[str, object] = {}
        self.attr_backups: list[tuple[object, str, bool, object]] = []
        self.added_mods: list[str] = []
        self.modules: tuple[object, ...] | None = None


def _needs_ha_shim() -> bool:
    try:
        from homeassistant.config_entries import OptionsFlowWithReload  # noqa: F401
        from homeassistant.core import EventStateChangedData, ServiceResponse, SupportsResponse  # noqa: F401
        from homeassistant.exceptions import ServiceValidationError  # noqa: F401
        from homeassistant.helpers.selector import BooleanSelector  # noqa: F401
    except Exception:
        return True
    return False


def _save_attr(state: _ShimState, mod: object, name: str, value: object) -> None:
    had = hasattr(mod, name)
    old = getattr(mod, name, None)
    state.attr_backups.append((mod, name, had, old))
    setattr(mod, name, value)


def _put_mod(state: _ShimState, name: str, mod: types.ModuleType) -> types.ModuleType:
    if name in sys.modules:
        state.mod_backups.setdefault(name, sys.modules[name])
    elif name not in state.added_mods:
        state.added_mods.append(name)
    sys.modules[name] = mod
    return mod


def _ensure_ha_shim(state: _ShimState) -> None:
    if not _needs_ha_shim():
        return

    # Ensure base homeassistant modules exist (reuse installed HA if present).
    try:
        import homeassistant.config_entries as ce  # noqa: F401
        import homeassistant.const as ha_const  # noqa: F401
        import homeassistant.core as ha_core
        import homeassistant.exceptions as ha_exc
        import homeassistant.helpers.config_validation as ha_cv  # noqa: F401
        import homeassistant.helpers.entity_registry as ha_er  # noqa: F401
        import homeassistant.helpers.event as ha_event  # noqa: F401
        import homeassistant.helpers.storage as ha_storage  # noqa: F401
        import homeassistant.util.dt as ha_dt  # noqa: F401
    except Exception:
        ha = _put_mod(state, "homeassistant", types.ModuleType("homeassistant"))
        ha.__path__ = []
        ce = _put_mod(state, "homeassistant.config_entries", types.ModuleType("homeassistant.config_entries"))
        ce.ConfigEntryState = types.SimpleNamespace(LOADED="loaded")

        class _ConfigEntry:
            @classmethod
            def __class_getitem__(cls, item):
                return cls

        ce.ConfigEntry = _ConfigEntry
        ha_const = _put_mod(state, "homeassistant.const", types.ModuleType("homeassistant.const"))
        ha_const.ATTR_ENTITY_ID = "entity_id"
        ha_const.STATE_UNAVAILABLE = "unavailable"
        ha_const.EVENT_SERVICE_REGISTERED = "service_registered"
        ha_core = _put_mod(state, "homeassistant.core", types.ModuleType("homeassistant.core"))
        ha_core.HomeAssistant = MagicMock
        ha_core.ServiceCall = MagicMock
        ha_core.callback = lambda fn: fn
        ha_exc = _put_mod(state, "homeassistant.exceptions", types.ModuleType("homeassistant.exceptions"))
        ha_exc.HomeAssistantError = Exception
        helpers = _put_mod(state, "homeassistant.helpers", types.ModuleType("homeassistant.helpers"))
        helpers.__path__ = []
        ha.helpers = helpers
        ha_cv = _put_mod(
            state,
            "homeassistant.helpers.config_validation",
            types.ModuleType("homeassistant.helpers.config_validation"),
        )
        ha_cv.string = vol.Coerce(str)
        ha_cv.boolean = vol.Coerce(bool)
        ha_cv.entity_ids = vol.Coerce(list)
        ha_cv.entity_id = vol.Coerce(str)
        helpers.config_validation = ha_cv
        ha_er = _put_mod(
            state,
            "homeassistant.helpers.entity_registry",
            types.ModuleType("homeassistant.helpers.entity_registry"),
        )
        ha_er.async_get = MagicMock()
        helpers.entity_registry = ha_er
        ha_event = _put_mod(state, "homeassistant.helpers.event", types.ModuleType("homeassistant.helpers.event"))
        ha_event.async_call_later = MagicMock()
        ha_event.async_track_state_change_event = MagicMock()
        helpers.event = ha_event
        ha_storage = _put_mod(
            state,
            "homeassistant.helpers.storage",
            types.ModuleType("homeassistant.helpers.storage"),
        )

        class _Store:
            def __init__(self, hass, version, key):
                self.hass = hass
                self.version = version
                self.key = key

            async def async_load(self):
                return None

            async def async_save(self, data):
                pass

        ha_storage.Store = _Store
        helpers.storage = ha_storage
        util = _put_mod(state, "homeassistant.util", types.ModuleType("homeassistant.util"))
        util.__path__ = []
        ha.util = util
        ha_dt = _put_mod(state, "homeassistant.util.dt", types.ModuleType("homeassistant.util.dt"))
        from datetime import datetime, timezone

        ha_dt.utcnow = lambda: datetime.now(timezone.utc)
        util.dt = ha_dt
        ha_service = _put_mod(
            state,
            "homeassistant.helpers.service",
            types.ModuleType("homeassistant.helpers.service"),
        )
        ha_service.async_set_service_schema = MagicMock()
        helpers.service = ha_service
        ha_yaml = _put_mod(state, "homeassistant.util.yaml", types.ModuleType("homeassistant.util.yaml"))
        ha_yaml.load_yaml = lambda path: yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        util.yaml = ha_yaml

    try:
        import homeassistant.helpers.service  # noqa: F401
    except Exception:
        ha_service = _put_mod(
            state,
            "homeassistant.helpers.service",
            types.ModuleType("homeassistant.helpers.service"),
        )
        ha_service.async_set_service_schema = MagicMock()
        if "homeassistant.helpers" in sys.modules:
            _save_attr(state, sys.modules["homeassistant.helpers"], "service", ha_service)

    try:
        import homeassistant.util.yaml  # noqa: F401
    except Exception:
        ha_yaml = _put_mod(state, "homeassistant.util.yaml", types.ModuleType("homeassistant.util.yaml"))
        ha_yaml.load_yaml = lambda path: yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if "homeassistant.util" in sys.modules:
            _save_attr(state, sys.modules["homeassistant.util"], "yaml", ha_yaml)

    if not hasattr(ha_const, "EVENT_SERVICE_REGISTERED"):
        _save_attr(state, ha_const, "EVENT_SERVICE_REGISTERED", "service_registered")
    if not hasattr(ha_cv, "entity_id"):
        _save_attr(state, ha_cv, "entity_id", vol.Coerce(str))
    if not hasattr(ha_core, "ServiceResponse"):
        _save_attr(state, ha_core, "ServiceResponse", dict)
    if not hasattr(ha_core, "SupportsResponse"):
        class _SupportsResponse:
            ONLY = "only"
        _save_attr(state, ha_core, "SupportsResponse", _SupportsResponse)
    if not hasattr(ha_core, "EventStateChangedData"):
        _save_attr(state, ha_core, "EventStateChangedData", dict)
    if not hasattr(ha_exc, "ServiceValidationError"):
        class _ServiceValidationError(ha_exc.HomeAssistantError):
            def __init__(self, message=None, *, translation_domain=None, translation_key=None, **kwargs):
                super().__init__(message or translation_key or "validation_error")
                self.translation_domain = translation_domain
                self.translation_key = translation_key

        _save_attr(state, ha_exc, "ServiceValidationError", _ServiceValidationError)


def _load_modules(state: _ShimState):
    _ensure_ha_shim(state)
    pkg = types.ModuleType(PKG)
    pkg.__path__ = [str(COMPONENT_DIR)]
    _put_mod(state, PKG, pkg)
    const_mod = importlib.import_module(f"{PKG}.const")
    lenh_cua_minh_mod = importlib.import_module(f"{PKG}.lenh_cua_minh")
    queue_mod = importlib.import_module(f"{PKG}.queue")
    sessions_mod = importlib.import_module(f"{PKG}.sessions")
    services_mod = importlib.import_module(f"{PKG}.services")
    state.modules = (const_mod, lenh_cua_minh_mod, queue_mod, sessions_mod, services_mod)
    return state.modules


def _teardown_ha_shim(state: _ShimState) -> None:
    if state.modules is not None:
        _const_mod, lenh_cua_minh_mod, queue_mod, sessions_mod, _services_mod = state.modules
        queue_mod.clear_session_shuffles()
        sessions_mod._SESSION_QUEUES.clear()
        lenh_cua_minh_mod.xoa()
    for mod, name, had, old in reversed(state.attr_backups):
        if had:
            setattr(mod, name, old)
        else:
            delattr(mod, name)
    state.attr_backups.clear()
    for name in list(sys.modules):
        if name == PKG or name.startswith(f"{PKG}."):
            sys.modules.pop(name, None)
    for name in reversed(state.added_mods):
        sys.modules.pop(name, None)
    state.added_mods.clear()
    for name, old in state.mod_backups.items():
        sys.modules[name] = old
    state.mod_backups.clear()


R1_SPEAKER = "media_player.r1_speaker"
CAST_TV = "media_player.living_room_tv"
BASE_URL = "http://192.0.2.10:8099"
PLAY_MEDIA_FEATURE = 512 | 4096

YT_IDS = [
    "dQw4w9WgXcQ",
    "kJQP7kiw5Fk",
    "M7lc1UVf-VE",
    "9bZkp7q19f0",
]


def _make_items(n: int = 4) -> list[dict]:
    return [
        {
            "source": "youtube",
            "id": YT_IDS[i],
            "url": f"https://www.youtube.com/watch?v={YT_IDS[i]}",
            "title": f"Song Title {i}",
            "artist": f"Artist {i}",
            "thumbnail": f"https://media.example/thumbs/{YT_IDS[i]}.jpg",
        }
        for i in range(n)
    ]


def _extract_id(target: str) -> str:
    for vid in YT_IDS:
        if vid in target:
            return vid
    return target


def _expected_extra(item: dict) -> dict:
    return {
        "title": item["title"],
        "thumb": item["thumbnail"],
        "metadata": {
            "title": item["title"],
            "artist": item["artist"],
            "images": [{"url": item["thumbnail"]}],
        },
    }


class _BareEchoClient:
    """Fake add-on client whose session only echoes the bare video ID as title."""

    def __init__(self, playlists: list[dict] | None = None, *, session_id: str = "sess_1"):
        self.base_url = BASE_URL
        self._playlists = list(playlists or [])
        self._session_id = session_id
        self.sessions: dict[str, dict] = {}
        self.session_queues: dict[str, list[dict]] = {}
        self.update_calls: list[dict] = []
        self.stream_calls: list[dict] = []

    async def async_playlists(self):
        return {"playlists": self._playlists}

    async def async_update_session(
        self,
        source,
        target,
        output_entity_ids,
        *,
        media_content_type=None,
        volume_level=None,
        session_id=None,
        controller=None,
        playlist_id=None,
    ):
        sid = session_id or self._session_id
        vid = _extract_id(target)
        self.update_calls.append(
            {
                "source": source,
                "target": target,
                "output_entity_ids": list(output_entity_ids),
                "session_id": sid,
                "playlist_id": playlist_id,
            }
        )
        if playlist_id:
            pl = next((p for p in self._playlists if p.get("id") == playlist_id), None)
            if pl:
                self.session_queues[sid] = [dict(it) for it in pl.get("items") or []]
        q_items = self.session_queues.get(sid)
        q_index = -1
        if q_items:
            q_index = next((idx for idx, it in enumerate(q_items) if it.get("id") == vid), 0)
        existing = self.sessions.get(sid) or {}
        revision = int(existing.get("revision") or 0) + 1
        session: dict = {
            "session_id": sid,
            "revision": revision,
            "state": "playing",
            "controller": controller or "",
            "output_entity_ids": list(output_entity_ids),
            # Deliberately bare: echoes only video ID as title, no thumb/artist.
            "item": {
                "source": source,
                "kind": "video",
                "id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": vid,
            },
        }
        if q_items:
            session["queue"] = {"index": q_index, "items": q_items}
        self.sessions[sid] = session
        return {"success": True, "session": session}

    async def async_create_stream(self, source, target, *, max_height=None, public_base_url=None):
        vid = _extract_id(target)
        self.stream_calls.append({"source": source, "target": target})
        return {
            "stream_url": f"{BASE_URL}/api/stream/{vid}.sig",
            "media_content_type": "audio/mpeg",
        }

    async def async_stop(self, *, session_id=None, expected_revision=None):
        if session_id:
            self.sessions.pop(session_id, None)
        else:
            self.sessions.clear()
        return {"success": True}


class MediaExtraTitleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        state = _ShimState()
        self.addCleanup(_teardown_ha_shim, state)
        (
            self.const_mod,
            self.lenh_cua_minh_mod,
            self.queue_mod,
            self.sessions_mod,
            self.services_mod,
        ) = _load_modules(state)
        self.queue_mod.clear_session_shuffles()
        self.sessions_mod._SESSION_QUEUES.clear()
        self.lenh_cua_minh_mod.xoa()

    def _build_env(
        self,
        *,
        playlists: list[dict] | None = None,
        entity_platforms: dict[str, str] | None = None,
        entity_device_classes: dict[str, str | None] | None = None,
        session_id: str = "sess_1",
        options: dict | None = None,
    ):
        platforms = entity_platforms or {R1_SPEAKER: "dlna_dmr"}
        device_classes = entity_device_classes or {}
        states = {
            eid: types.SimpleNamespace(
                entity_id=eid,
                state="idle",
                attributes={
                    "supported_features": PLAY_MEDIA_FEATURE,
                    **(
                        {"device_class": device_classes[eid]}
                        if device_classes.get(eid) is not None
                        else {}
                    ),
                },
            )
            for eid in platforms
        }
        reg_entries = {
            eid: types.SimpleNamespace(
                entity_id=eid,
                config_entry_id="other_cfg",
                domain="media_player",
                platform=plat,
            )
            for eid, plat in platforms.items()
        }
        fake_registry = types.SimpleNamespace(
            entities=reg_entries,
            async_get=lambda eid: reg_entries.get(eid),
        )
        client = _BareEchoClient(playlists=playlists, session_id=session_id)
        entry = MagicMock()
        entry.entry_id = "entry_1"
        entry.domain = self.const_mod.DOMAIN
        entry.state = self.services_mod.ConfigEntryState.LOADED
        entry.options = {"dong_bo": False} if options is None else dict(options)
        entry.runtime_data = MagicMock()
        entry.runtime_data.client = client
        entry.runtime_data.data = {"sessions": []}

        async def _refresh():
            entry.runtime_data.data = {"sessions": list(client.sessions.values())}

        entry.runtime_data.async_refresh = AsyncMock(side_effect=_refresh)

        hass = MagicMock()
        hass.data = {}
        hass.states.get = MagicMock(side_effect=lambda eid: states.get(eid))
        hass.services.async_call = AsyncMock()
        hass.config_entries.async_get_entry = MagicMock(return_value=entry)
        hass.config_entries.async_entries = MagicMock(return_value=[entry])
        return hass, entry, client, fake_registry

    def _play_media_calls(self, hass, entity_id: str | None = None):
        calls = [
            c
            for c in hass.services.async_call.await_args_list
            if c.args[:2] == ("media_player", "play_media")
        ]
        if entity_id is None:
            return calls
        return [
            c
            for c in calls
            if (c.kwargs.get("target") or {}).get("entity_id") == entity_id
        ]

    async def test_play_playlist_sequential_sends_first_song_extra(self):
        items = _make_items(3)
        pl = {"id": "abcdef012345", "name": "Morning", "items": items}
        hass, entry, _client, registry = self._build_env(playlists=[pl])

        with patch.object(self.services_mod.er, "async_get", return_value=registry):
            call = MagicMock(
                data={
                    "entry_id": entry.entry_id,
                    "playlist_code": pl["id"],
                    "entity_id": [R1_SPEAKER],
                    "shuffle": False,
                }
            )
            await self.services_mod._async_handle_play_playlist(hass, call)

        calls = self._play_media_calls(hass, R1_SPEAKER)
        self.assertEqual(len(calls), 1)
        data = calls[0].args[2]
        self.assertEqual(data["extra"], _expected_extra(items[0]))
        self.assertNotEqual(data["extra"]["title"], items[0]["id"])

    async def test_play_playlist_shuffle_sends_first_shuffled_song_extra(self):
        items = _make_items(4)
        pl = {"id": "112233445566", "name": "Shuffled", "items": items}
        hass, entry, _client, registry = self._build_env(playlists=[pl])
        chosen_item = items[2]

        def _pick_chosen(seq):
            return next(it for it in seq if it["id"] == chosen_item["id"])

        with patch.object(self.services_mod.er, "async_get", return_value=registry), \
             patch.object(self.queue_mod.random, "choice", side_effect=_pick_chosen):
            call = MagicMock(
                data={
                    "entry_id": entry.entry_id,
                    "playlist_code": pl["id"],
                    "entity_id": [R1_SPEAKER],
                    "shuffle": True,
                }
            )
            await self.services_mod._async_handle_play_playlist(hass, call)

        calls = self._play_media_calls(hass, R1_SPEAKER)
        self.assertEqual(len(calls), 1)
        data = calls[0].args[2]
        self.assertEqual(data["extra"], _expected_extra(chosen_item))
        self.assertNotEqual(data["extra"]["title"], chosen_item["id"])

    async def test_async_skip_sequential_next_and_previous_update_extra(self):
        items = _make_items(3)
        pl = {"id": "abcdef012345", "name": "SeqSkip", "items": items}
        hass, entry, _client, registry = self._build_env(playlists=[pl], session_id="s_seq_skip")

        with patch.object(self.services_mod.er, "async_get", return_value=registry):
            await self.services_mod._async_handle_play_playlist(
                hass,
                MagicMock(
                    data={
                        "entry_id": entry.entry_id,
                        "playlist_code": pl["id"],
                        "entity_id": [R1_SPEAKER],
                        "shuffle": False,
                    }
                ),
            )
            await self.services_mod.async_skip(hass, entry, "s_seq_skip", 1)
            await self.services_mod.async_skip(hass, entry, "s_seq_skip", -1)

        calls = self._play_media_calls(hass, R1_SPEAKER)
        self.assertEqual(len(calls), 3)
        extras = [c.args[2]["extra"] for c in calls]
        self.assertEqual(extras[0], _expected_extra(items[0]))
        self.assertEqual(extras[1], _expected_extra(items[1]))
        self.assertEqual(extras[2], _expected_extra(items[0]))
        self.assertNotEqual(extras[1]["title"], extras[0]["title"])
        self.assertNotEqual(extras[2]["title"], extras[1]["title"])

    async def test_async_skip_shuffle_next_and_previous_update_extra(self):
        items = _make_items(4)
        pl = {"id": "223344556677", "name": "ShufSkip", "items": items}
        hass, entry, _client, registry = self._build_env(playlists=[pl], session_id="s_shuf_skip")
        rng = random.Random(42)

        with patch.object(self.services_mod.er, "async_get", return_value=registry), \
             patch.object(self.queue_mod.random, "choice", side_effect=rng.choice):
            await self.services_mod._async_handle_play_playlist(
                hass,
                MagicMock(
                    data={
                        "entry_id": entry.entry_id,
                        "playlist_code": pl["id"],
                        "entity_id": [R1_SPEAKER],
                        "shuffle": True,
                    }
                ),
            )
            shuf_state = self.queue_mod._SESSION_SHUFFLES["s_shuf_skip"]
            first_item = next(
                it for it in shuf_state["items"] if it["uid"] == shuf_state["current"]
            )
            await self.services_mod.async_skip(hass, entry, "s_shuf_skip", 1)
            shuf_state = self.queue_mod._SESSION_SHUFFLES["s_shuf_skip"]
            second_item = next(
                it for it in shuf_state["items"] if it["uid"] == shuf_state["current"]
            )
            await self.services_mod.async_skip(hass, entry, "s_shuf_skip", -1)

        self.assertNotEqual(first_item["id"], second_item["id"])
        calls = self._play_media_calls(hass, R1_SPEAKER)
        self.assertEqual(len(calls), 3)
        extras = [c.args[2]["extra"] for c in calls]
        self.assertEqual(extras[0], _expected_extra(first_item))
        self.assertEqual(extras[1], _expected_extra(second_item))
        self.assertEqual(extras[2], _expected_extra(first_item))
        self.assertNotEqual(extras[1]["title"], extras[0]["title"])

    async def test_play_queue_and_async_play_queue_next_send_each_track_extra(self):
        items = _make_items(2)
        hass, entry, client, registry = self._build_env(session_id="s_queue")
        store = self.services_mod.get_queue_store(hass)
        store._store.async_load = AsyncMock(return_value={"queues": {}})
        store._store.async_save = AsyncMock()
        await store.async_change({"action": "add", "items": items})

        with patch.object(self.services_mod.er, "async_get", return_value=registry):
            await self.services_mod._async_handle_play_queue(
                hass,
                MagicMock(
                    data={
                        "entry_id": entry.entry_id,
                        "entity_id": [R1_SPEAKER],
                        "shuffle": False,
                    }
                ),
            )
            session = client.sessions["s_queue"]
            await self.services_mod.async_play_queue_next(hass, entry, session)

        calls = self._play_media_calls(hass, R1_SPEAKER)
        self.assertEqual(len(calls), 2)
        for call, item in zip(calls, items):
            # QueueStore.normalize_item stores "thumbnail_url", so build_media_extra
            # falls back to YouTube's canonical hqdefault thumbnail while keeping
            # the queued song's real title and artist from fallback_item.
            expected_thumb = f"https://i.ytimg.com/vi/{item['id']}/hqdefault.jpg"
            self.assertEqual(
                call.args[2]["extra"],
                {
                    "title": item["title"],
                    "thumb": expected_thumb,
                    "metadata": {
                        "title": item["title"],
                        "artist": item["artist"],
                        "images": [{"url": expected_thumb}],
                    },
                },
            )
            self.assertNotEqual(call.args[2]["extra"]["title"], item["id"])

    async def test_async_dispatch_r1_and_cast_tv_simultaneously(self):
        item = _make_items(1)[0]
        hass, entry, _client, registry = self._build_env(
            entity_platforms={
                R1_SPEAKER: "dlna_dmr",
                CAST_TV: "cast",
            },
            entity_device_classes={
                CAST_TV: "tv",
            },
            session_id="s_mixed",
        )

        with patch.object(self.services_mod.er, "async_get", return_value=registry):
            await self.services_mod.async_dispatch(
                hass,
                entry,
                source="youtube",
                target=item["url"],
                entity_ids=[R1_SPEAKER, CAST_TV],
                item=item,
            )

        r1_calls = self._play_media_calls(hass, R1_SPEAKER)
        tv_calls = self._play_media_calls(hass, CAST_TV)
        self.assertEqual(len(r1_calls), 1)
        self.assertEqual(len(tv_calls), 1)

        r1_data = r1_calls[0].args[2]
        self.assertEqual(r1_data["extra"], _expected_extra(item))

        tv_data = tv_calls[0].args[2]
        self.assertEqual(tv_data["media_content_type"], "cast")
        self.assertEqual(
            json.loads(tv_data["media_content_id"]),
            {"app_name": "youtube", "media_id": item["id"]},
        )
        self.assertNotIn("extra", tv_data)

    async def test_async_dispatch_retries_once_without_extra_on_vol_invalid(self):
        item = _make_items(1)[0]
        hass, entry, _client, registry = self._build_env(session_id="s_retry")

        async def _reject_extra_once(domain, service, service_data, **kwargs):
            if domain == "media_player" and service == "play_media" and "extra" in service_data:
                raise vol.Invalid("extra keys not allowed @ data['extra']")
            return None

        hass.services.async_call = AsyncMock(side_effect=_reject_extra_once)

        with patch.object(self.services_mod.er, "async_get", return_value=registry):
            result = await self.services_mod.async_dispatch(
                hass,
                entry,
                source="youtube",
                target=item["url"],
                entity_ids=[R1_SPEAKER],
                item=item,
            )

        self.assertEqual(result["target_count"], 1)
        self.assertEqual(result["skipped_targets"], [])
        calls = self._play_media_calls(hass, R1_SPEAKER)
        self.assertEqual(len(calls), 2)
        first_data = calls[0].args[2]
        second_data = calls[1].args[2]
        self.assertIn("extra", first_data)
        self.assertEqual(first_data["extra"], _expected_extra(item))
        self.assertNotIn("extra", second_data)
        self.assertEqual(second_data["media_content_id"], first_data["media_content_id"])
        self.assertEqual(second_data["media_content_type"], first_data["media_content_type"])


class ManifestVersionTests(unittest.TestCase):
    def test_manifest_and_readme_carry_the_same_version(self):
        # The version is raised by auto-release.yml, so it is never written in a test.
        version = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))["version"]
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        self.assertIn(f"tích hợp **{version}**", (COMPONENT_DIR.parents[1] / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
