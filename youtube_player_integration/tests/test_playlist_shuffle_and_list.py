"""Tests for playlist/queue shuffle playback and the list_playlists response action.

Runs both against real modern Home Assistant (CI) and against older/minimal HA
environments (by installing temporary shims inside a synthetic package only when
modern HA symbols are missing, and cleaning everything up in tearDownModule).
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
PKG = "tritue_youtube_player_shuffle_test"

_MOD_BACKUPS: dict[str, object] = {}
_ATTR_BACKUPS: list[tuple[object, str, bool, object]] = []
_ADDED_MODS: list[str] = []


def _needs_ha_shim() -> bool:
    try:
        from homeassistant.config_entries import OptionsFlowWithReload  # noqa: F401
        from homeassistant.core import EventStateChangedData, ServiceResponse, SupportsResponse  # noqa: F401
        from homeassistant.exceptions import ServiceValidationError  # noqa: F401
        from homeassistant.helpers.selector import BooleanSelector  # noqa: F401
    except Exception:
        return True
    return False


def _save_attr(mod: object, name: str, value: object) -> None:
    had = hasattr(mod, name)
    old = getattr(mod, name, None)
    _ATTR_BACKUPS.append((mod, name, had, old))
    setattr(mod, name, value)


def _ensure_ha_shim() -> None:
    if not _needs_ha_shim():
        return

    # Ensure base homeassistant modules exist (reuse installed HA if present).
    try:
        import homeassistant.config_entries as ce
        import homeassistant.const as ha_const
        import homeassistant.core as ha_core
        import homeassistant.exceptions as ha_exc
        import homeassistant.helpers.config_validation as ha_cv
        import homeassistant.helpers.entity_registry as ha_er
        import homeassistant.helpers.event as ha_event
        import homeassistant.helpers.storage as ha_storage
        import homeassistant.util.dt as ha_dt
    except Exception:
        def _put_mod(name: str, mod: types.ModuleType) -> types.ModuleType:
            if name in sys.modules:
                _MOD_BACKUPS[name] = sys.modules[name]
            else:
                _ADDED_MODS.append(name)
            sys.modules[name] = mod
            return mod

        ha = _put_mod("homeassistant", types.ModuleType("homeassistant"))
        ha.__path__ = []
        ce = _put_mod("homeassistant.config_entries", types.ModuleType("homeassistant.config_entries"))
        ce.ConfigEntryState = types.SimpleNamespace(LOADED="loaded")
        ha_const = _put_mod("homeassistant.const", types.ModuleType("homeassistant.const"))
        ha_const.ATTR_ENTITY_ID = "entity_id"
        ha_const.STATE_UNAVAILABLE = "unavailable"
        ha_const.EVENT_SERVICE_REGISTERED = "service_registered"
        ha_core = _put_mod("homeassistant.core", types.ModuleType("homeassistant.core"))
        ha_core.HomeAssistant = MagicMock
        ha_core.ServiceCall = MagicMock
        ha_core.callback = lambda fn: fn
        ha_exc = _put_mod("homeassistant.exceptions", types.ModuleType("homeassistant.exceptions"))
        ha_exc.HomeAssistantError = Exception
        helpers = _put_mod("homeassistant.helpers", types.ModuleType("homeassistant.helpers"))
        helpers.__path__ = []
        ha_cv = _put_mod("homeassistant.helpers.config_validation", types.ModuleType("homeassistant.helpers.config_validation"))
        ha_cv.string = vol.Coerce(str)
        ha_cv.boolean = vol.Coerce(bool)
        ha_cv.entity_ids = vol.Coerce(list)
        ha_cv.entity_id = vol.Coerce(str)
        ha_er = _put_mod("homeassistant.helpers.entity_registry", types.ModuleType("homeassistant.helpers.entity_registry"))
        ha_er.async_get = MagicMock()
        ha_event = _put_mod("homeassistant.helpers.event", types.ModuleType("homeassistant.helpers.event"))
        ha_event.async_call_later = MagicMock()
        ha_event.async_track_state_change_event = MagicMock()
        ha_storage = _put_mod("homeassistant.helpers.storage", types.ModuleType("homeassistant.helpers.storage"))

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
        util = _put_mod("homeassistant.util", types.ModuleType("homeassistant.util"))
        util.__path__ = []
        ha_dt = _put_mod("homeassistant.util.dt", types.ModuleType("homeassistant.util.dt"))
        from datetime import datetime, timezone

        ha_dt.utcnow = lambda: datetime.now(timezone.utc)
        ha_service = _put_mod("homeassistant.helpers.service", types.ModuleType("homeassistant.helpers.service"))
        ha_service.async_set_service_schema = MagicMock()
        ha_yaml = _put_mod("homeassistant.util.yaml", types.ModuleType("homeassistant.util.yaml"))
        ha_yaml.load_yaml = lambda path: yaml.safe_load(Path(path).read_text(encoding="utf-8"))

    if not hasattr(ha_core, "ServiceResponse"):
        _save_attr(ha_core, "ServiceResponse", dict)
    if not hasattr(ha_core, "SupportsResponse"):
        class _SupportsResponse:
            ONLY = "only"
        _save_attr(ha_core, "SupportsResponse", _SupportsResponse)
    if not hasattr(ha_core, "EventStateChangedData"):
        _save_attr(ha_core, "EventStateChangedData", dict)
    if not hasattr(ha_exc, "ServiceValidationError"):
        class _ServiceValidationError(ha_exc.HomeAssistantError):
            def __init__(self, message=None, *, translation_domain=None, translation_key=None, **kwargs):
                super().__init__(message or translation_key or "validation_error")
                self.translation_domain = translation_domain
                self.translation_key = translation_key

        _save_attr(ha_exc, "ServiceValidationError", _ServiceValidationError)


def _load_modules():
    _ensure_ha_shim()
    if PKG not in sys.modules:
        pkg = types.ModuleType(PKG)
        pkg.__path__ = [str(COMPONENT_DIR)]
        sys.modules[PKG] = pkg
    const_mod = importlib.import_module(f"{PKG}.const")
    queue_mod = importlib.import_module(f"{PKG}.queue")
    playback_mod = importlib.import_module(f"{PKG}.playback")
    sessions_mod = importlib.import_module(f"{PKG}.sessions")
    services_mod = importlib.import_module(f"{PKG}.services")
    advance_mod = importlib.import_module(f"{PKG}.advance")
    return const_mod, queue_mod, playback_mod, sessions_mod, services_mod, advance_mod


const_mod, queue_mod, playback_mod, sessions_mod, services_mod, advance_mod = _load_modules()


def tearDownModule():
    queue_mod.clear_session_shuffles()
    sessions_mod._SESSION_QUEUES.clear()
    for mod, name, had, old in reversed(_ATTR_BACKUPS):
        if had:
            setattr(mod, name, old)
        else:
            delattr(mod, name)
    _ATTR_BACKUPS.clear()
    for name in list(sys.modules):
        if name == PKG or name.startswith(f"{PKG}."):
            sys.modules.pop(name, None)
    for name in reversed(_ADDED_MODS):
        sys.modules.pop(name, None)
    _ADDED_MODS.clear()
    for name, old in _MOD_BACKUPS.items():
        sys.modules[name] = old
    _MOD_BACKUPS.clear()


def _yt_items(n: int) -> list[dict]:
    ids = [
        "dQw4w9WgXcQ",
        "kJQP7kiw5Fk",
        "M7lc1UVf-VE",
        "9bZkp7q19f0",
        "3JZ_D3ELwOQ",
        "L_jWHffIx5E",
        "fJ9rUzIMcZQ",
        "YQHsXMglC9A",
    ]
    return [
        {
            "source": "youtube",
            "id": ids[i],
            "url": f"https://www.youtube.com/watch?v={ids[i]}",
            "title": f"Track {i}",
        }
        for i in range(n)
    ]


class QueueShuffleHelperTests(unittest.TestCase):
    def setUp(self):
        queue_mod.clear_session_shuffles()

    def tearDown(self):
        queue_mod.clear_session_shuffles()

    def test_build_shuffle_queue_random_first_and_no_repeat(self):
        items = _yt_items(6)
        originals = [dict(it) for it in items]
        first_ids = set()
        for seed in range(20):
            q, first = queue_mod.build_shuffle_queue(items, rng=random.Random(seed))
            first_ids.add(first["id"])
            self.assertEqual(q["order"], "shuffle")
            self.assertNotIn("uid", items[0])  # input not mutated
            self.assertEqual(items, originals)
            # Full traversal visits every item exactly once then returns None.
            session = {"session_id": f"s{seed}"}
            queue_mod.attach_session_shuffle(session["session_id"], q)
            seen = [first["id"]]
            while True:
                nxt = queue_mod.session_shuffle_step(session, 1, rng=random.Random(seed + 100))
                if nxt is None:
                    break
                seen.append(nxt["id"])
            self.assertEqual(len(seen), 6)
            self.assertEqual(sorted(seen), sorted(it["id"] for it in items))
            self.assertFalse(queue_mod.session_shuffle_has_next(session))
        self.assertGreater(len(first_ids), 1, "first track should vary across seeds")

    def test_build_shuffle_queue_empty_raises(self):
        with self.assertRaises(ValueError) as cm:
            queue_mod.build_shuffle_queue([])
        self.assertEqual(str(cm.exception), "playlist_empty")
        with self.assertRaises(ValueError):
            queue_mod.build_shuffle_queue(["not-a-dict"])

    def test_session_shuffle_prev_and_step_zero(self):
        items = _yt_items(4)
        q, first = queue_mod.build_shuffle_queue(items, rng=random.Random(1))
        session = {"session_id": "s_prev"}
        queue_mod.attach_session_shuffle("s_prev", q)
        self.assertIsNone(queue_mod.session_shuffle_step(session, 0))
        second = queue_mod.session_shuffle_step(session, 1, rng=random.Random(2))
        self.assertIsNotNone(second)
        self.assertNotEqual(first["id"], second["id"])
        rewound = queue_mod.session_shuffle_step(session, -1)
        self.assertEqual(rewound["id"], first["id"])
        # Re-attaching & clearing works cleanly.
        queue_mod.detach_session_shuffle("s_prev")
        self.assertFalse(queue_mod.has_session_shuffle(session))

    def test_session_shuffle_bounded_max(self):
        items = _yt_items(2)
        for i in range(queue_mod.MAX_SESSION_SHUFFLES + 10):
            q, _ = queue_mod.build_shuffle_queue(items, rng=random.Random(i))
            queue_mod.attach_session_shuffle(f"sess_{i}", q)
        self.assertLessEqual(len(queue_mod._SESSION_SHUFFLES), queue_mod.MAX_SESSION_SHUFFLES)
        self.assertFalse(queue_mod.has_session_shuffle({"session_id": "sess_0"}))
        self.assertTrue(
            queue_mod.has_session_shuffle({"session_id": f"sess_{queue_mod.MAX_SESSION_SHUFFLES + 9}"})
        )

    def test_session_shuffle_step_positive_advances_once_even_for_buoc_gt_1(self):
        items = _yt_items(3)
        q, first = queue_mod.build_shuffle_queue(items, rng=random.Random(5))
        session = {"session_id": "s_buoc"}
        queue_mod.attach_session_shuffle("s_buoc", q)
        second = queue_mod.session_shuffle_step(session, 2, rng=random.Random(6))
        third = queue_mod.session_shuffle_step(session, 3, rng=random.Random(7))
        self.assertEqual(sorted([first["id"], second["id"], third["id"]]), sorted(it["id"] for it in items))
        self.assertIsNone(queue_mod.session_shuffle_step(session, 1, rng=random.Random(8)))

    def test_apply_queue_change_select_order_and_reset_played(self):
        doc = queue_mod.normalize_document(None)
        uids = iter([f"{i:08x}" for i in range(1, 10)])
        doc, _ = queue_mod.apply_queue_change(
            doc, {"action": "add", "items": _yt_items(4)}, lambda: next(uids)
        )
        doc, _ = queue_mod.apply_queue_change(doc, {"action": "select", "uid": "00000001"}, lambda: next(uids))
        doc, _ = queue_mod.apply_queue_change(doc, {"action": "select", "uid": "00000002"}, lambda: next(uids))
        doc, item = queue_mod.apply_queue_change(
            doc,
            {"action": "select", "uid": "00000003", "order": "shuffle", "reset_played": True},
            lambda: next(uids),
        )
        self.assertEqual(item["uid"], "00000003")
        q = queue_mod.get_queue(doc, doc["id"])
        self.assertEqual(q["order"], "shuffle")
        self.assertEqual(q["current"], "00000003")
        self.assertEqual(q["played"], ["00000003"])
        with self.assertRaises(ValueError) as cm:
            queue_mod.apply_queue_change(
                doc, {"action": "select", "uid": "00000003", "order": "bogus"}, lambda: next(uids)
            )
        self.assertEqual(str(cm.exception), "invalid_order")


class PlayPlaylistShuffleAndListTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        queue_mod.clear_session_shuffles()
        sessions_mod._SESSION_QUEUES.clear()

    def tearDown(self):
        queue_mod.clear_session_shuffles()
        sessions_mod._SESSION_QUEUES.clear()

    def _entry(self, playlists, *, entry_id="entry_1", options=None, state=None):
        entry = MagicMock()
        entry.entry_id = entry_id
        entry.domain = const_mod.DOMAIN
        entry.state = state if state is not None else services_mod.ConfigEntryState.LOADED
        entry.options = {} if options is None else options
        entry.runtime_data = MagicMock()
        entry.runtime_data.client.async_playlists = AsyncMock(return_value={"playlists": playlists})
        entry.runtime_data.client.async_stop = AsyncMock(return_value={"success": True})
        entry.runtime_data.async_refresh = AsyncMock()
        entry.runtime_data.data = {"sessions": []}
        return entry

    async def test_play_playlist_shuffle_true_and_advance_exhaustion(self):
        items = _yt_items(5)
        pl = {"id": "abcdef012345", "name": "Morning", "items": items}
        entry = self._entry([pl])
        hass = MagicMock()
        hass.data = {}
        first_seen = set()

        for seed in range(15):
            queue_mod.clear_session_shuffles()
            with patch.object(services_mod, "_loaded_entry_or_raise", return_value=entry), \
                 patch.object(services_mod, "async_dispatch", new=AsyncMock(return_value={"session_id": "s_shuf"})) as mock_dispatch, \
                 patch.object(queue_mod.random, "choice", side_effect=random.Random(seed).choice):
                call = MagicMock(data={
                    "entry_id": "entry_1",
                    "playlist_code": "abcdef012345",
                    "entity_id": ["media_player.loa"],
                    "shuffle": True,
                })
                await services_mod._async_handle_play_playlist(hass, call)
                first_seen.add(mock_dispatch.await_args.kwargs["target"])

        self.assertGreater(len(first_seen), 1, "shuffle=True should pick different first tracks")

        # Full play_playlist -> async_skip traversal without repeats, and advance._next_from stops.
        session = {
            "session_id": "s_shuf",
            "state": "playing",
            "output_entity_ids": ["media_player.loa"],
            "queue": {"index": 0, "items": items},
        }
        entry.runtime_data.data = {"sessions": [session]}
        hass.states.get = MagicMock(return_value=types.SimpleNamespace(state="idle", attributes={"supported_features": 4096}))
        hass.services.async_call = AsyncMock()
        hass.data = {}
        fake_store = MagicMock()
        fake_store.has_next = MagicMock(return_value=False)

        with patch.object(services_mod, "_loaded_entry_or_raise", return_value=entry), \
             patch.object(services_mod, "async_dispatch", new=AsyncMock(return_value={"session_id": "s_shuf"})) as mock_dispatch:
            await services_mod._async_handle_play_playlist(
                hass,
                MagicMock(data={
                    "entry_id": "entry_1",
                    "playlist_code": "abcdef012345",
                    "entity_id": ["media_player.loa"],
                    "shuffle": True,
                }),
            )
            played = [mock_dispatch.await_args.kwargs["target"]]

        with patch.object(advance_mod, "get_queue_store", return_value=fake_store), \
             patch.object(services_mod, "_async_play_session_item", new=AsyncMock(return_value={"session_id": "s_shuf"})) as mock_play_item:
            adv = advance_mod.SessionAutoAdvance(hass, entry)
            for _ in range(4):
                self.assertEqual(adv._next_from(session), "session")
                await services_mod.async_skip(hass, entry, "s_shuf", 1)
                it = mock_play_item.await_args.args[3]
                played.append(sessions_mod.item_target(it))
            # Exhausted: MUST return None and NOT fall back to sequential queue_item(session, 1).
            self.assertIsNone(adv._next_from(session))
            with self.assertRaises(services_mod.ServiceValidationError) as cm:
                await services_mod.async_skip(hass, entry, "s_shuf", 1)
            self.assertEqual(cm.exception.translation_key, "queue_end")

        self.assertEqual(len(played), 5)
        self.assertEqual(sorted(played), sorted(it["url"] for it in items))

        # Stopping the session detaches shuffle state.
        await services_mod.async_stop_session(hass, entry, "s_shuf")
        self.assertFalse(queue_mod.has_session_shuffle(session))

    async def test_play_playlist_shuffle_false_keeps_order_and_detaches_stale(self):
        items = _yt_items(4)
        pl = {"id": "abcdef012345", "name": "Seq", "items": items}
        entry = self._entry([pl])
        hass = MagicMock()
        hass.data = {}
        stale_q, _ = queue_mod.build_shuffle_queue(items, rng=random.Random(1))
        queue_mod.attach_session_shuffle("s_seq", stale_q)

        with patch.object(services_mod, "_loaded_entry_or_raise", return_value=entry), \
             patch.object(services_mod, "async_dispatch", new=AsyncMock(return_value={"session_id": "s_seq"})) as mock_dispatch:
            await services_mod._async_handle_play_playlist(
                hass,
                MagicMock(data={
                    "entry_id": "entry_1",
                    "playlist_code": "abcdef012345",
                    "entity_id": ["media_player.loa"],
                    "shuffle": False,
                }),
            )
            self.assertEqual(mock_dispatch.await_args.kwargs["target"], items[0]["url"])
            self.assertFalse(queue_mod.has_session_shuffle({"session_id": "s_seq"}))

    async def test_play_playlist_uses_options_default_and_explicit_false_overrides(self):
        items = _yt_items(4)
        pl = {"id": "abcdef012345", "name": "Opt", "items": items}
        entry = self._entry([pl], options={const_mod.CONF_SHUFFLE_PLAYLIST_DEFAULT: True})
        hass = MagicMock()
        hass.data = {}

        # Omitted shuffle -> uses options default (True) -> attaches shuffle state.
        with patch.object(services_mod, "_loaded_entry_or_raise", return_value=entry), \
             patch.object(services_mod, "async_dispatch", new=AsyncMock(return_value={"session_id": "s_opt"})):
            await services_mod._async_handle_play_playlist(
                hass,
                MagicMock(data={
                    "entry_id": "entry_1",
                    "playlist_code": "abcdef012345",
                    "entity_id": ["media_player.loa"],
                }),
            )
            self.assertTrue(queue_mod.has_session_shuffle({"session_id": "s_opt"}))

        # Explicit shuffle=False overrides options default.
        with patch.object(services_mod, "_loaded_entry_or_raise", return_value=entry), \
             patch.object(services_mod, "async_dispatch", new=AsyncMock(return_value={"session_id": "s_opt"})) as mock_dispatch:
            await services_mod._async_handle_play_playlist(
                hass,
                MagicMock(data={
                    "entry_id": "entry_1",
                    "playlist_code": "abcdef012345",
                    "entity_id": ["media_player.loa"],
                    "shuffle": False,
                }),
            )
            self.assertEqual(mock_dispatch.await_args.kwargs["target"], items[0]["url"])
            self.assertFalse(queue_mod.has_session_shuffle({"session_id": "s_opt"}))

    async def test_play_queue_shuffle_true_and_false(self):
        items = _yt_items(5)
        hass = MagicMock()
        hass.data = {}
        entry = self._entry([])
        store = services_mod.get_queue_store(hass)
        store._store.async_save = AsyncMock()
        store._store.async_load = AsyncMock(return_value={"queues": {}})
        await store.async_change({"action": "add", "items": items})
        code = store.code

        # shuffle=True sets order=shuffle and resets played to [selected_uid].
        dispatch = AsyncMock(return_value={"session_id": "sq_shuf"})
        with patch.object(queue_mod.random, "choice", return_value=(await store.async_get(code))["items"][3]):
            await playback_mod.async_play_queue(
                hass, entry, queue_code=code, entity_ids=["media_player.loa"], shuffle=True, dispatch_fn=dispatch
            )
        self.assertEqual(dispatch.await_args.kwargs["target"], items[3]["url"])
        q = await store.async_get(code)
        self.assertEqual(q["order"], "shuffle")
        self.assertEqual(q["current"], q["items"][3]["uid"])
        self.assertEqual(q["played"], [q["items"][3]["uid"]])

        # shuffle=False restores order=sequential.
        await playback_mod.async_play_queue(
            hass, entry, queue_code=code, entity_ids=["media_player.loa"], shuffle=False, dispatch_fn=dispatch
        )
        q2 = await store.async_get(code)
        self.assertEqual(q2["order"], "sequential")

    async def test_list_playlists_returns_structure_and_code_works_for_play_playlist(self):
        items = _yt_items(2)
        playlists = [
            {"id": "abcdef012345", "name": "Sang som", "items": items, "share_code": "TTPL1.abc"},
            {"id": "111122223333", "name": "Chill", "items": items[:1]},
            {"id": "444455556666", "name": "BadCount", "count": "not-an-int"},
            {"id": "", "name": "Ignored"},
            "not-a-dict",
        ]
        entry = self._entry(playlists)
        hass = MagicMock()
        hass.data = {}
        hass.config_entries.async_entries.return_value = [entry]

        # Optional entry_id works when a single server is loaded.
        resp = await services_mod._async_handle_list_playlists(hass, MagicMock(data={}))
        self.assertEqual(
            resp,
            {
                "playlists": [
                    {"code": "abcdef012345", "name": "Sang som", "count": 2, "share_code": "TTPL1.abc"},
                    {"code": "111122223333", "name": "Chill", "count": 1},
                    {"code": "444455556666", "name": "BadCount", "count": 0},
                ]
            },
        )
        # Returned code works directly in play_playlist.
        code = resp["playlists"][0]["code"]
        with patch.object(services_mod, "_loaded_entry_or_raise", return_value=entry), \
             patch.object(services_mod, "async_dispatch", new=AsyncMock(return_value={"session_id": "s_lp"})) as mock_dispatch:
            await services_mod._async_handle_play_playlist(
                hass,
                MagicMock(data={"entry_id": "entry_1", "playlist_code": code, "entity_id": ["media_player.loa"]}),
            )
            self.assertEqual(mock_dispatch.await_args.kwargs["playlist_id"], code)

    async def test_list_playlists_empty_and_entry_errors(self):
        entry1 = self._entry([], entry_id="e1")
        entry2 = self._entry([], entry_id="e2")
        hass = MagicMock()

        # Empty library.
        hass.config_entries.async_entries.return_value = [entry1]
        resp = await services_mod._async_handle_list_playlists(hass, MagicMock(data={}))
        self.assertEqual(resp, {"playlists": []})

        # Multiple loaded entries without entry_id -> entry_id_required.
        hass.config_entries.async_entries.return_value = [entry1, entry2]
        with self.assertRaises(services_mod.ServiceValidationError) as cm:
            await services_mod._async_handle_list_playlists(hass, MagicMock(data={}))
        self.assertEqual(cm.exception.translation_key, "entry_id_required")

        # Zero loaded entries without entry_id -> entry_unavailable.
        hass.config_entries.async_entries.return_value = []
        with self.assertRaises(services_mod.ServiceValidationError) as cm:
            await services_mod._async_handle_list_playlists(hass, MagicMock(data={}))
        self.assertEqual(cm.exception.translation_key, "entry_unavailable")

        # API error -> communication_error.
        bad_entry = self._entry([], entry_id="e_bad")
        bad_entry.runtime_data.client.async_playlists = AsyncMock(
            side_effect=services_mod.YouTubePlayerApiError("boom")
        )
        with patch.object(services_mod, "_loaded_entry_or_raise", return_value=bad_entry):
            with self.assertRaises(services_mod.ServiceValidationError) as cm:
                await services_mod._async_handle_list_playlists(hass, MagicMock(data={"entry_id": "e_bad"}))
        self.assertEqual(cm.exception.translation_key, "communication_error")

    async def test_list_playlists_registered_with_supports_response_only(self):
        hass = MagicMock()
        hass.services.has_service.return_value = False
        services_mod.async_register_services(hass)
        reg_calls = [
            c for c in hass.services.async_register.call_args_list
            if c.args[1] == const_mod.SERVICE_LIST_PLAYLISTS
        ]
        self.assertEqual(len(reg_calls), 1)
        self.assertEqual(reg_calls[0].kwargs["supports_response"], services_mod.SupportsResponse.ONLY)


class MetadataConsistencyTests(unittest.TestCase):
    def test_yaml_strings_and_vi_translations_have_new_fields(self):
        sy = yaml.safe_load((COMPONENT_DIR / "services.yaml").read_text(encoding="utf-8"))
        strings = json.loads((COMPONENT_DIR / "strings.json").read_text(encoding="utf-8"))
        vi = json.loads((COMPONENT_DIR / "translations" / "vi.json").read_text(encoding="utf-8"))

        # list_playlists response metadata & schema alignment.
        self.assertNotIn("response", sy["list_playlists"])
        allowed_service_keys = {"name", "description", "target", "fields", "sections"}
        for svc_name, svc_cfg in sy.items():
            self.assertTrue(
                set(svc_cfg.keys()) <= allowed_service_keys,
                f"{svc_name}: invalid Hassfest keys {sorted(set(svc_cfg.keys()) - allowed_service_keys)}",
            )
        self.assertIn("entry_id", sy["list_playlists"]["fields"])
        self.assertFalse(sy["list_playlists"]["fields"]["entry_id"].get("required", False))
        for doc in (strings, vi):
            self.assertIn("list_playlists", doc["services"])
            self.assertIn("entry_id", doc["services"]["list_playlists"]["fields"])
            self.assertIn("shuffle", doc["services"]["play_playlist"]["fields"])
            self.assertIn("shuffle", doc["services"]["play_queue"]["fields"])
            self.assertIn("shuffle_playlist_default", doc["options"]["step"]["init"]["data"])
            self.assertIn("shuffle_playlist_default", doc["options"]["step"]["init"]["data_description"])
            self.assertIn("entry_id_required", doc["exceptions"])

        # shuffle has no default in services.yaml.
        for svc in ("play_playlist", "play_queue"):
            self.assertNotIn("default", sy[svc]["fields"]["shuffle"])

        # manifest bumped to 0.28.11.
        manifest = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "0.28.11")


if __name__ == "__main__":
    unittest.main()
