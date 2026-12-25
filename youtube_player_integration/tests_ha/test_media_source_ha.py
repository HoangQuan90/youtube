"""«YouTube Player» trong Nguồn phương tiện: duyệt, tìm theo ô Tìm kiếm, Phát nhanh và phát ra loa đang chọn.

Chạy trên Home Assistant thật + add-on thật (như test_sessions_ha.py): từ khoá gõ vào ô tìm của trình duyệt
phương tiện hoặc text «Tìm kiếm»; bấm một bài → loa nhận luồng của add-on và có phiên riêng.
"""
import pytest

from homeassistant.components import media_source
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.tritue_youtube_player import tim_kiem
from test_sessions_ha import (  # noqa: F401 — fixture dùng chung
    DOMAIN,
    KET_QUA,
    LOA_A,
    _khong_khoang_im_lang_sau_lenh_phat,
    _phien,
    _setup,
    addon_server,
    auto_enable_custom_integrations,
)

GOC = f"media-source://{DOMAIN}"


async def _chuan_bi(hass, addon_server):
    tim_kiem.xoa()
    entry, calls = await _setup(hass, addon_server)
    assert await async_setup_component(hass, "media_source", {})
    await hass.async_block_till_done()
    o_tim = er.async_get(hass).async_get_entity_id("text", DOMAIN, f"{entry.entry_id}_search")
    assert o_tim
    return entry, calls, o_tim


async def test_nguon_phuong_tien_tim_va_phat_ra_loa(hass, addon_server):
    entry, calls, o_tim = await _chuan_bi(hass, addon_server)

    sources = await media_source.async_browse_media(hass, "media-source://")
    assert "YouTube Player" in [c.title for c in sources.children]

    # Chưa gõ từ khoá: có ô tìm, Phát nhanh = bài vừa phát.
    goc = await media_source.async_browse_media(hass, GOC)
    titles = [c.title for c in goc.children]
    assert titles[0] == "⚡ Phát nhanh: bài vừa phát gần nhất"
    assert goc.can_search and "🔍 Tìm bài hát" in titles
    assert "🕘 Đã phát gần đây" in titles and "📃 Playlist" in titles

    # Gõ từ khoá vào ô Tìm kiếm → thư mục kết quả.
    await hass.services.async_call("text", "set_value", {"entity_id": o_tim, "value": "  trót   tin "}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)   # tìm sẵn chạy nền
    assert hass.states.get(o_tim).state == "trót tin"
    goc = await media_source.async_browse_media(hass, GOC)
    assert goc.children[0].title == "⚡ Phát nhanh: Bai 1 — Kenh"
    ket_qua = await media_source.async_browse_media(hass, f"{GOC}/{entry.entry_id}/search")
    assert [c.title for c in ket_qua.children] == ["Bai 1 — Kenh", "Bai 2 — Kenh", "Bai 3 — Kenh"]
    assert all(c.can_play for c in ket_qua.children)

    # Bấm bài 2 khi đang duyệt trên loa A: trả luồng add-on, loa A có phiên «Bai 2».
    bai2 = ket_qua.children[1].media_content_id
    phat = await media_source.async_resolve_media(hass, bai2, LOA_A)
    assert phat.url.startswith(f"http://127.0.0.1:{addon_server.server_address[1]}/") and "/api/stream/" in phat.url
    assert phat.mime_type.startswith("audio/")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert {tuple(p["output_entity_ids"]): p["title"] for p in _phien(hass)} == {(LOA_A,): "Bai 2"}

    # Phát nhanh: bài đầu của từ khoá.
    phat = await media_source.async_resolve_media(hass, f"{GOC}/{entry.entry_id}/quick", LOA_A)
    assert "/api/stream/" in phat.url
    await entry.runtime_data.async_refresh()
    assert {tuple(p["output_entity_ids"]): p["title"] for p in _phien(hass)} == {(LOA_A,): "Bai 1"}

    # Không gửi play_media thay loa: chính loa tự phát URL trả về.
    assert [s for s, _ in calls if s == "play_media"] == []

    # Lịch sử có bài vừa phát.
    lich_su = await media_source.async_browse_media(hass, f"{GOC}/{entry.entry_id}/history")
    assert lich_su.children and lich_su.children[0].can_play


async def test_tro_choi_tu_trinh_phat_cua_tich_hop(hass, addon_server):
    """Chọn bài từ nguồn trên chính «Trình phát» của tích hợp: nó nhận URL YouTube như khi tìm trên nó."""
    entry, _calls, _o_tim = await _chuan_bi(hass, addon_server)
    tim_kiem.dat_tu_khoa(entry.entry_id, "trót tin")
    ket_qua = await media_source.async_browse_media(hass, f"{GOC}/{entry.entry_id}/search")
    player = er.async_get(hass).async_get_entity_id("media_player", DOMAIN, f"{entry.entry_id}_player")
    phat = await media_source.async_resolve_media(hass, ket_qua.children[0].media_content_id, player)
    assert phat.url == KET_QUA[0]["url"]


async def test_o_tim_cua_trinh_duyet_phuong_tien(hass, addon_server, hass_ws_client):
    """Gõ vào ô tìm của trình duyệt phương tiện → kết quả ngay, «Phát nhanh» theo từ khoá đó."""
    if not hasattr(media_source.MediaSource, "async_search_media"):
        pytest.skip("HA cũ hơn 2026.8 chưa có ô tìm cho Nguồn phương tiện")
    entry, _calls, _o_tim = await _chuan_bi(hass, addon_server)
    ws = await hass_ws_client(hass)
    for noi in (GOC, f"{GOC}/{entry.entry_id}/search"):
        await ws.send_json_auto_id(
            {"type": "media_source/search_media", "media_content_id": noi, "search_query": " trót  tin "}
        )
        tra_loi = await ws.receive_json()
        assert tra_loi["success"], tra_loi
        assert [b["title"] for b in tra_loi["result"]["result"]] == ["Bai 1 — Kenh", "Bai 2 — Kenh", "Bai 3 — Kenh"]
        assert all(b["can_play"] for b in tra_loi["result"]["result"])
    goc = await media_source.async_browse_media(hass, GOC)
    assert goc.children[0].title == "⚡ Phát nhanh: Bai 1 — Kenh"


async def test_loa_chi_nhan_audio_khong_bi_an_bai(hass, addon_server):
    """R1, DLNA… chỉ giữ mục `audio/`: Phát nhanh và từng bài không được bị ẩn (chạy trên mọi bản HA)."""
    entry, _calls, _o_tim = await _chuan_bi(hass, addon_server)
    tim_kiem.dat_tu_khoa(entry.entry_id, "trót tin")

    def chi_am_thanh(item):
        return item.media_content_type.startswith("audio/")   # như dlna_dmr, r1_speaker

    goc = await media_source.async_browse_media(hass, GOC, content_filter=chi_am_thanh)
    assert goc.not_shown == 0
    assert goc.children[0].title.startswith("⚡ Phát nhanh")
    ket_qua = await media_source.async_browse_media(
        hass, f"{GOC}/{entry.entry_id}/search", content_filter=chi_am_thanh
    )
    assert ket_qua.can_search and ket_qua.not_shown == 0 and len(ket_qua.children) == 3
