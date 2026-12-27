"""Điện thoại cast ra loa (loa khai ``nguon_ngoai``): phiên phải nhường loa, không phát đè, không tự phát lại (27/12/2026)."""
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import custom_components.tritue_youtube_player.advance as advance_mod
import custom_components.tritue_youtube_player.services as services_mod
from custom_components.tritue_youtube_player import lenh_cua_minh

LOA, KHAC = "media_player.r1", "media_player.bep"
PHIEN = {"session_id": "s1", "state": "playing", "output_entity_ids": [LOA, KHAC], "item": {"id": "dQw4w9WgXcQ", "duration": 200},
         "queue": {"index": 0, "items": []}}


def loa(state="playing", **attrs):
    return types.SimpleNamespace(state=state, attributes=attrs)


class QuanSatTests(unittest.TestCase):
    def setUp(self):
        lenh_cua_minh.xoa()
        self.addCleanup(lenh_cua_minh.xoa)
        self.adv = advance_mod.SessionAutoAdvance(MagicMock(), MagicMock())
        for ten in ("_async_nhuong_loa", "_async_resume", "_async_remove_speaker", "_async_advance"):
            setattr(self.adv, ten, MagicMock(return_value=None))

    def _thay(self, state, **attrs):
        self.adv._observe(dict(PHIEN), LOA, state, attrs)

    def test_dang_cast_thi_nhuong_va_khong_theo_doi_nhu_tts(self):
        self._thay("playing", media_content_id="http://x/api/stream/a.b", media_position=5)
        self._thay("playing", media_content_id="http://x/stream/abc.m4a", nguon_ngoai="youtube_cast")
        self.adv._async_nhuong_loa.assert_called_once()
        self._thay("idle", idle_reason="finished")
        self.adv._async_resume.assert_not_called()

    def test_vua_gui_bai_moi_thi_chua_nhuong(self):
        lenh_cua_minh.danh_dau([LOA])
        self._thay("playing", nguon_ngoai="youtube_cast")
        self.adv._async_nhuong_loa.assert_not_called()


class DichVuTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = MagicMock(async_set_session_outputs=AsyncMock())
        self.entry = types.SimpleNamespace(entry_id="e1", runtime_data=MagicMock(
            client=self.client, data={"sessions": [dict(PHIEN)]}, async_refresh=AsyncMock()))
        self.hass = MagicMock(data={})
        self.hass.services.async_call = AsyncMock()

    async def test_nhuong_loa_khong_gui_lenh_dung(self):
        await services_mod.async_nhuong_loa(self.hass, self.entry, LOA)
        self.client.async_set_session_outputs.assert_awaited_once_with("s1", [KHAC])
        self.hass.services.async_call.assert_not_called()

    async def test_chuyen_bai_khong_gianh_loa_dang_cast(self):
        self.hass.states.get = {LOA: loa(nguon_ngoai="youtube_cast"), KHAC: loa()}.get
        with patch.object(services_mod, "async_dispatch", AsyncMock(return_value={})) as gui:
            await services_mod._async_play_session_item(self.hass, self.entry, PHIEN, {"id": "M7lc1UVf-VE"})
        self.assertEqual([KHAC], gui.await_args.kwargs["entity_ids"])

    async def test_het_phien_trong_luc_cho_khoa_thi_khong_phat(self):
        self.entry.runtime_data.data = {"sessions": []}
        with patch.object(services_mod, "async_dispatch", AsyncMock()) as gui, self.assertRaises(Exception):
            await services_mod.async_play_queue_next(self.hass, self.entry, dict(PHIEN))
        gui.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
