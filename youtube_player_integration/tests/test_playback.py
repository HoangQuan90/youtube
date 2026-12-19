import importlib.util
import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PLAYBACK_MODULE_PATH = (
    ROOT / "custom_components" / "tritue_youtube_player" / "playback.py"
)
SESSION_MODULE_PATH = ROOT / "youtube_player" / "app" / "session.py"


def load_playback_module():
    spec = importlib.util.spec_from_file_location(
        "tritue_youtube_player_playback", PLAYBACK_MODULE_PATH
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("unable_to_load_playback_module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def load_session_module():
    spec = importlib.util.spec_from_file_location(
        "tritue_youtube_player_session", SESSION_MODULE_PATH
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("unable_to_load_session_module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class PlaybackRequestTests(unittest.TestCase):
    def setUp(self):
        self.playback = load_playback_module()

    def test_cast_video_uses_official_youtube_quick_play_payload(self):
        request = self.playback.build_target_request(
            {"kind": "video", "id": "dQw4w9WgXcQ"},
            target_platform="cast",
            requested_media_type="video",
        )

        self.assertEqual("cast", request["media_content_type"])
        self.assertEqual(
            {"app_name": "youtube", "media_id": "dQw4w9WgXcQ"},
            json.loads(request["media_content_id"]),
        )

    def test_cast_video_preserves_playlist_context(self):
        request = self.playback.build_target_request(
            {
                "kind": "video",
                "id": "dQw4w9WgXcQ",
                "playlist_id": "PL1234567890",
            },
            target_platform="cast",
            requested_media_type="video",
        )

        self.assertEqual(
            {
                "app_name": "youtube",
                "media_id": "dQw4w9WgXcQ",
                "playlist_id": "PL1234567890",
            },
            json.loads(request["media_content_id"]),
        )

    def test_cast_playlist_requires_a_starting_video(self):
        with self.assertRaises(self.playback.UnsupportedCastMediaError):
            self.playback.build_target_request(
                {"kind": "playlist", "id": "PL1234567890"},
                target_platform="cast",
                requested_media_type="playlist",
            )

    def test_audio_only_cast_rejects_a_youtube_video_page(self):
        with self.assertRaises(self.playback.UnsupportedTargetMediaError):
            self.playback.build_target_request(
                {"kind": "video", "id": "dQw4w9WgXcQ"},
                target_platform="cast",
                target_device_class="speaker",
                requested_media_type="video",
            )

    def test_android_tv_opens_youtube_with_a_supported_url_deep_link(self):
        request = self.playback.build_target_request(
            {"kind": "video", "id": "dQw4w9WgXcQ"},
            target_platform="androidtv_remote",
            target_device_class="tv",
            requested_media_type="video",
        )

        self.assertEqual("url", request["media_content_type"])
        self.assertEqual(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            request["media_content_id"],
        )

    def test_dlna_rejects_a_youtube_page_instead_of_sending_invalid_media(self):
        with self.assertRaises(self.playback.UnsupportedTargetMediaError):
            self.playback.build_target_request(
                {"kind": "video", "id": "dQw4w9WgXcQ"},
                target_platform="dlna_dmr",
                requested_media_type="video",
            )

    def test_non_cast_entity_receives_a_canonical_playlist_url(self):
        request = self.playback.build_target_request(
            {"kind": "playlist", "id": "PL1234567890"},
            target_platform="androidtv_remote",
            requested_media_type="playlist",
        )

        self.assertEqual("url", request["media_content_type"])
        self.assertEqual(
            "https://www.youtube.com/playlist?list=PL1234567890",
            request["media_content_id"],
        )

    def test_zing_stream_payload_becomes_generic_audio_media(self):
        request = self.playback.build_stream_request(
            {
                "stream_url": "http://192.0.2.10:8099/api/stream/signed-token",
                "media_content_type": "audio/mpeg",
            }
        )

        self.assertEqual(
            {
                "media_content_id": (
                    "http://192.0.2.10:8099/api/stream/signed-token"
                ),
                "media_content_type": "audio/mpeg",
            },
            request,
        )

    def test_direct_hls_audio_is_accepted_for_ha_media_players(self):
        request = self.playback.build_stream_request(
            {
                "stream_url": "https://audio.example/live/playlist.m3u8",
                "media_content_type": "application/vnd.apple.mpegurl",
            }
        )

        self.assertEqual(
            "application/vnd.apple.mpegurl", request["media_content_type"]
        )

    def test_direct_audio_request_infers_the_codec_from_the_url(self):
        request = self.playback.build_direct_audio_request(
            "https://audio.example/music/song.flac"
        )

        self.assertEqual("audio/flac", request["media_content_type"])

    def test_direct_audio_request_rejects_youtube_pages_before_dispatch(self):
        with self.assertRaises(ValueError):
            self.playback.build_direct_audio_request(
                "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
                "audio/webm",
            )

    def test_direct_audio_request_rejects_an_oversized_url_before_dispatch(self):
        target = "https://audio.example/" + ("a" * 2030) + ".mp3"
        self.assertGreater(len(target), 2048)

        with self.assertRaises(ValueError):
            self.playback.build_direct_audio_request(target)

    def test_direct_audio_codec_contract_matches_the_addon_session(self):
        session = load_session_module()
        extensions = ("mp3", "aac", "m4a", "flac", "ogg", "opus", "wav", "m3u8")
        for extension in extensions:
            with self.subTest(extension=extension):
                target = f"https://audio.example/music/song.{extension}"
                request = self.playback.build_direct_audio_request(target)
                item = session.build_direct_http_item(target)
                self.assertEqual(
                    item["media_content_type"], request["media_content_type"]
                )

        oversized = "https://audio.example/" + ("a" * 2030) + ".mp3"
        for validator in (
            self.playback.build_direct_audio_request,
            session.build_direct_http_item,
        ):
            with self.assertRaises(ValueError):
                validator(oversized)

    def test_capability_matrix_routes_sources_by_transport(self):
        # Every play_media speaker can take all four sources (Facebook joined in
        # 0.26.0, relayed exactly like Zing); only the YouTube
        # transport differs: TVs play the native app, others get an audio stream.
        cases = {
            "cast_tv": (
                {"target_platform": "cast", "target_device_class": "tv"},
                "google_cast_video",
                {"youtube", "zing", "facebook", "http"},
                "native",
            ),
            "cast_speaker": (
                {"target_platform": "cast", "target_device_class": "speaker"},
                "google_cast_audio",
                {"youtube", "zing", "facebook", "http"},
                "audio",
            ),
            "dlna": (
                {"target_platform": "dlna_dmr", "target_device_class": "speaker"},
                "dlna",
                {"youtube", "zing", "facebook", "http"},
                "audio",
            ),
            "android_tv": (
                {"target_platform": "androidtv_remote", "target_device_class": "tv"},
                "android_tv",
                {"youtube", "zing", "facebook", "http"},
                "native",
            ),
            "generic_audio": (
                {"target_platform": "esphome", "target_device_class": "speaker"},
                "generic_audio",
                {"youtube", "zing", "facebook", "http"},
                "audio",
            ),
        }
        for name, (target, transport, sources, youtube_transport) in cases.items():
            with self.subTest(name=name):
                capability = self.playback.build_target_capabilities(
                    **target, supported_features=512
                )
                self.assertEqual(transport, capability["transport"])
                self.assertEqual(sources, set(capability["sources"]))
                self.assertEqual(youtube_transport, capability["youtube_transport"])

    def test_lg_webos_tv_opens_native_youtube_app(self):
        capability = self.playback.build_target_capabilities(
            target_platform="webostv", target_device_class="tv", supported_features=24381
        )
        self.assertEqual("lg_webos", capability["transport"])
        self.assertEqual("native", capability["youtube_transport"])
        self.assertTrue(self.playback.is_native_youtube_transport("lg_webos"))

        call = self.playback.build_target_call(
            {"kind": "video", "id": "dQw4w9WgXcQ"},
            target_platform="webostv",
            requested_media_type="video",
        )
        self.assertEqual(
            (
                "webostv",
                "command",
                {
                    "command": "system.launcher/launch",
                    "payload": {"id": "youtube.leanback.v4", "contentId": "dQw4w9WgXcQ"},
                },
            ),
            call,
        )
        with self.assertRaises(self.playback.UnsupportedTargetMediaError):
            self.playback.build_target_call(
                {"kind": "playlist", "id": "PL123"},
                target_platform="webostv",
                requested_media_type="video",
            )

    def test_cast_and_android_tv_calls_still_use_play_media(self):
        domain, service, data = self.playback.build_target_call(
            {"kind": "video", "id": "dQw4w9WgXcQ"},
            target_platform="androidtv",
            requested_media_type="video",
        )
        self.assertEqual(("media_player", "play_media"), (domain, service))
        self.assertEqual("url", data["media_content_type"])

    def test_players_without_play_media_take_no_sources(self):
        capability = self.playback.build_target_capabilities(
            target_platform=None,
            target_device_class="speaker",
            supported_features=0,
        )

        self.assertEqual("unsupported", capability["transport"])
        self.assertEqual([], capability["sources"])

    def test_unknown_cast_type_streams_youtube_as_audio(self):
        capability = self.playback.build_target_capabilities(
            target_platform="cast",
            target_device_class=None,
            supported_features=512,
        )

        self.assertEqual("google_cast_unknown", capability["transport"])
        self.assertEqual({"youtube", "zing", "facebook", "http"}, set(capability["sources"]))
        self.assertEqual("audio", capability["youtube_transport"])

    def test_target_entity_list_is_ordered_deduplicated_and_bounded(self):
        self.assertEqual(
            ["media_player.living_room", "media_player.kitchen"],
            self.playback.normalize_target_entity_ids(
                [
                    "media_player.living_room",
                    "media_player.kitchen",
                    "media_player.living_room",
                ],
                excluded={"media_player.virtual_player"},
            ),
        )
        for invalid in (
            [],
            ["light.kitchen"],
            ["media_player.virtual_player"],
            [f"media_player.speaker_{index}" for index in range(17)],
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    self.playback.normalize_target_entity_ids(
                        invalid, excluded={"media_player.virtual_player"}
                    )

    def test_build_media_extra_returns_full_metadata(self):
        extra = self.playback.build_media_extra(
            {
                "source": "youtube",
                "kind": "video",
                "id": "dQw4w9WgXcQ",
                "title": "Bai Hat Thu",
                "artist": "Ca Si A",
                "thumbnail": "https://img.example/cover.jpg",
            }
        )

        self.assertEqual(
            {
                "title": "Bai Hat Thu",
                "thumb": "https://img.example/cover.jpg",
                "metadata": {
                    "title": "Bai Hat Thu",
                    "artist": "Ca Si A",
                    "images": [{"url": "https://img.example/cover.jpg"}],
                },
            },
            extra,
        )

    def test_build_media_extra_falls_back_to_channel_when_artist_missing(self):
        extra = self.playback.build_media_extra(
            {
                "source": "youtube",
                "kind": "video",
                "id": "dQw4w9WgXcQ",
                "title": "Bai Hat Thu",
                "channel": "Kenh A",
                "thumbnail": "https://img.example/cover.jpg",
            }
        )

        self.assertEqual("Kenh A", extra["metadata"]["artist"])

    def test_build_media_extra_falls_back_to_id_or_target_when_title_missing_or_blank(self):
        for title in (None, "", "   "):
            with self.subTest(title=title):
                from_id = self.playback.build_media_extra(
                    {"source": "youtube", "kind": "video", "id": "dQw4w9WgXcQ", "title": title}
                )
                self.assertEqual("dQw4w9WgXcQ", from_id["title"])
                self.assertEqual("dQw4w9WgXcQ", from_id["metadata"]["title"])

                from_target = self.playback.build_media_extra(
                    {"source": "http", "title": title},
                    target="https://audio.example/music/song.mp3",
                )
                self.assertEqual(
                    "https://audio.example/music/song.mp3", from_target["title"]
                )
                self.assertEqual(
                    "https://audio.example/music/song.mp3",
                    from_target["metadata"]["title"],
                )

    def test_build_media_extra_thumbnail_fallback_for_youtube_and_omission_for_facebook(self):
        yt_extra = self.playback.build_media_extra(
            {
                "source": "youtube",
                "kind": "video",
                "id": "dQw4w9WgXcQ",
                "title": "Bai YouTube",
            }
        )
        expected_thumb = "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
        self.assertEqual(expected_thumb, yt_extra["thumb"])
        self.assertEqual([{"url": expected_thumb}], yt_extra["metadata"]["images"])

        fb_extra = self.playback.build_media_extra(
            {
                "source": "facebook",
                "kind": "video",
                "id": "1234567890",
                "title": "Bai Facebook",
            }
        )
        self.assertNotIn("thumb", fb_extra)
        self.assertNotIn("images", fb_extra["metadata"])

    def test_build_media_extra_rejects_invalid_or_credentialed_thumbnail_urls(self):
        bad_urls = (
            "ftp://img.example/a.jpg",
            "javascript:alert(1)",
            "https://user:pass@img.example/a.jpg",
        )
        for bad_url in bad_urls:
            with self.subTest(bad_url=bad_url):
                fb_extra = self.playback.build_media_extra(
                    {
                        "source": "facebook",
                        "kind": "video",
                        "id": "1234567890",
                        "title": "Bai Facebook",
                        "thumbnail": bad_url,
                    }
                )
                self.assertNotIn("thumb", fb_extra)
                self.assertNotIn("images", fb_extra["metadata"])

                yt_extra = self.playback.build_media_extra(
                    {
                        "source": "youtube",
                        "kind": "video",
                        "id": "dQw4w9WgXcQ",
                        "title": "Bai YouTube",
                        "thumbnail": bad_url,
                    }
                )
                self.assertEqual(
                    "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
                    yt_extra["thumb"],
                )

    def test_build_media_extra_returns_none_when_item_and_target_empty(self):
        self.assertIsNone(self.playback.build_media_extra(None))
        self.assertIsNone(self.playback.build_media_extra({}))
        self.assertIsNone(self.playback.build_media_extra({}, fallback_item={}, target="   "))

    def test_build_media_extra_fallback_item_overrides_bare_session_title(self):
        fallback = {
            "source": "youtube",
            "kind": "video",
            "id": "dQw4w9WgXcQ",
            "title": "Bai Moi",
            "channel": "Kenh A",
            "thumbnail": "https://img.example/1.jpg",
        }
        for bare_title in (
            "dQw4w9WgXcQ",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://audio.example/track.mp3",
        ):
            with self.subTest(bare_title=bare_title):
                extra = self.playback.build_media_extra(
                    {
                        "source": "youtube",
                        "kind": "video",
                        "id": "dQw4w9WgXcQ",
                        "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                        "title": bare_title,
                    },
                    fallback_item=fallback,
                    target="https://audio.example/track.mp3",
                )
                self.assertEqual("Bai Moi", extra["title"])
                self.assertEqual("Bai Moi", extra["metadata"]["title"])
                self.assertEqual("Kenh A", extra["metadata"]["artist"])
                self.assertEqual("https://img.example/1.jpg", extra["thumb"])

    def test_stream_and_direct_audio_requests_include_or_omit_extra(self):
        extra = {
            "title": "Bai Hat Thu",
            "thumb": "https://img.example/cover.jpg",
            "metadata": {
                "title": "Bai Hat Thu",
                "images": [{"url": "https://img.example/cover.jpg"}],
            },
        }
        stream_without = self.playback.build_stream_request(
            {
                "stream_url": "http://192.0.2.10:8099/api/stream/signed-token",
                "media_content_type": "audio/mpeg",
            }
        )
        self.assertNotIn("extra", stream_without)

        stream_with = self.playback.build_stream_request(
            {
                "stream_url": "http://192.0.2.10:8099/api/stream/signed-token",
                "media_content_type": "audio/mpeg",
            },
            extra=extra,
        )
        self.assertEqual(extra, stream_with["extra"])

        direct_without = self.playback.build_direct_audio_request(
            "https://audio.example/music/song.flac"
        )
        self.assertNotIn("extra", direct_without)

        direct_with = self.playback.build_direct_audio_request(
            "https://audio.example/music/song.flac", extra=extra
        )
        self.assertEqual(extra, direct_with["extra"])

    def test_native_tv_target_requests_and_calls_omit_extra(self):
        item = {
            "kind": "video",
            "id": "dQw4w9WgXcQ",
            "title": "Bai YouTube",
            "artist": "Ca Si A",
            "thumbnail": "https://img.example/cover.jpg",
        }
        for platform, expected_type in (
            ("cast", "cast"),
            ("androidtv_remote", "url"),
        ):
            with self.subTest(platform=platform):
                req = self.playback.build_target_request(
                    item,
                    target_platform=platform,
                    target_device_class="tv",
                    requested_media_type="video",
                )
                self.assertEqual(expected_type, req["media_content_type"])
                self.assertNotIn("extra", req)

                _, _, call_data = self.playback.build_target_call(
                    item,
                    target_platform=platform,
                    target_device_class="tv",
                    requested_media_type="video",
                )
                self.assertEqual(expected_type, call_data["media_content_type"])
                self.assertNotIn("extra", call_data)


if __name__ == "__main__":
    unittest.main()
