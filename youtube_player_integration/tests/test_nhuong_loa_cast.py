"""Điện thoại cast ra loa (loa khai ``nguon_ngoai``): phiên phải nhường loa, không phát đè, không tự phát lại (27/12/2026)."""
import asyncio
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

    def _phien_hai_loa(self, **trang_thai):
        self.adv._sessions = MagicMock(return_value=[dict(PHIEN)])
        self.adv._lead_speaker = MagicMock(return_value=LOA)
        self.adv._observe = MagicMock()
        self.adv.hass.states.get = {LOA: loa(), KHAC: loa(**trang_thai)}.get

    def test_loa_phu_nhan_cast_cung_roi_phien(self):
        self._phien_hai_loa(nguon_ngoai="youtube_cast")
        with patch.object(advance_mod, "async_track_state_change_event") as theo_doi:
            self.adv._async_sessions_changed()
        self.assertEqual({LOA, KHAC}, set(theo_doi.call_args.args[1]))
        self.adv._async_nhuong_loa.assert_called_once()
        self.assertEqual(KHAC, self.adv._async_nhuong_loa.call_args.args[1])
        moi = types.SimpleNamespace(entity_id=KHAC, state="playing", attributes={"nguon_ngoai": "dlna"}, context=None)
        self.adv._async_state_changed(types.SimpleNamespace(data={"new_state": moi}))
        self.assertEqual(2, self.adv._async_nhuong_loa.call_count)
        self.assertEqual([LOA], [c.args[1] for c in self.adv._observe.call_args_list])   # hết bài: chỉ xét loa dẫn

    def test_loa_phu_khong_cast_thi_de_yen(self):
        self._phien_hai_loa()
        moi = types.SimpleNamespace(entity_id=KHAC, state="idle", attributes={}, context=None)
        self.adv._async_state_changed(types.SimpleNamespace(data={"new_state": moi}))
        self.adv._async_nhuong_loa.assert_not_called()
        self.adv._observe.assert_not_called()


class DichVuTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        lenh_cua_minh.xoa()
        self.addCleanup(lenh_cua_minh.xoa)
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

    async def _bai_ke_cua_hang_doi(self, khi_lay_bai=None):
        """Gọi async_play_queue_next với hàng đợi CÓ bài kế; trả (lệnh phát, lần lấy bài)."""
        async def lay(_khoa):
            if khi_lay_bai:
                khi_lay_bai()
            return {"id": "M7lc1UVf-VE"}
        kho = MagicMock(async_advance=AsyncMock(side_effect=lay))
        self.hass.states.get = {LOA: loa(), KHAC: loa()}.get
        with patch.object(services_mod, "async_dispatch", AsyncMock(return_value={})) as gui, \
                patch.object(services_mod, "get_queue_store", return_value=kho):
            try:
                await services_mod.async_play_queue_next(self.hass, self.entry, dict(PHIEN))
            except services_mod.ServiceValidationError as loi:
                return loi.translation_key, gui, kho.async_advance
        return None, gui, kho.async_advance

    async def test_het_phien_trong_luc_cho_khoa_thi_khong_phat(self):
        self.entry.runtime_data.data = {"sessions": []}
        loi, gui, lay = await self._bai_ke_cua_hang_doi()
        self.assertEqual("session_not_found", loi)
        gui.assert_not_awaited()
        lay.assert_not_awaited()                              # không làm mất một bài của hàng đợi

    async def test_loa_roi_phien_trong_luc_cho_thi_khong_keo_lai(self):
        """Cast đã xong (loa thôi khai nguon_ngoai) nhưng loa đã rời phiên: ảnh chụp phiên cũ không được dùng."""
        def con_mot_loa():
            self.entry.runtime_data.data = {"sessions": [{**PHIEN, "output_entity_ids": [KHAC]}]}
        loi, gui, _ = await self._bai_ke_cua_hang_doi(con_mot_loa)          # rời trong lúc lấy bài
        self.assertEqual((None, [KHAC]), (loi, gui.await_args.kwargs["entity_ids"]))
        loi, gui, _ = await self._bai_ke_cua_hang_doi()                     # rời trong lúc chờ khoá
        self.assertEqual((None, [KHAC]), (loi, gui.await_args.kwargs["entity_ids"]))

    async def test_vua_chon_bai_thi_yeu_cau_nhuong_cu_bi_bo(self):
        with lenh_cua_minh.dang_gui([LOA]):                                 # dựng luồng lâu hơn KHOANG_GIAY
            await services_mod.async_nhuong_loa(self.hass, self.entry, LOA)
        lenh_cua_minh.danh_dau([LOA])
        await services_mod.async_nhuong_loa(self.hass, self.entry, LOA)
        self.client.async_set_session_outputs.assert_not_awaited()

    async def test_yeu_cau_nhuong_dang_di_thi_lenh_phat_cho_xong(self):
        thu_tu, mo = [], asyncio.Event()

        async def go(*_):
            thu_tu.append("gỡ")
            await mo.wait()
            thu_tu.append("gỡ xong")

        async def phat(*_, **__):
            thu_tu.append("phát")
            return {}
        self.client.async_set_session_outputs = AsyncMock(side_effect=go)
        self.hass.states.get = {LOA: loa(nguon_ngoai="youtube_cast")}.get
        with patch.object(services_mod, "async_play_on_players", phat), patch.object(services_mod, "_virtual_players", return_value=set()), \
                patch.object(services_mod.er, "async_get", MagicMock()), patch.object(services_mod, "_dong_bo_nen"):
            nhuong = asyncio.create_task(services_mod.async_nhuong_loa(self.hass, self.entry, LOA))
            await asyncio.sleep(0)
            chon = asyncio.create_task(services_mod.async_dispatch(
                self.hass, self.entry, source="youtube", target="M7lc1UVf-VE", entity_ids=[LOA]))
            for _ in range(5):
                await asyncio.sleep(0)
            mo.set()
            await asyncio.gather(nhuong, chon)
        self.assertEqual(["gỡ", "gỡ xong", "phát"], thu_tu)

    async def test_get_stream_phan_biet_loi_cau_hinh_va_ma_bai_sai(self):
        goi = types.SimpleNamespace(data={"source": "youtube", "target": "dQw4w9WgXcQ"})
        for ma, mong in (("public_base_url_required", "public_base_url_required"), ("invalid_youtube_target", "invalid_target")):
            self.client.async_create_stream = AsyncMock(side_effect=services_mod.InvalidTargetError(ma))
            with patch.object(services_mod, "_resolve_entry_or_raise", return_value=self.entry), \
                    patch.object(services_mod, "speaker_base_url", return_value=None):
                try:
                    await services_mod._async_handle_get_stream(self.hass, goi)
                except services_mod.ServiceValidationError as loi:
                    self.assertEqual(mong, loi.translation_key)
                else:
                    self.fail("phải báo lỗi")


if __name__ == "__main__":
    unittest.main()
