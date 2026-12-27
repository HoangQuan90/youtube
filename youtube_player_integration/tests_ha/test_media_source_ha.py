"""«YouTube Player» trong Nguồn phương tiện: duyệt, tìm theo ô Tìm kiếm, Phát nhanh và phát ra loa đang chọn.

Chạy trên Home Assistant thật + add-on thật (như test_sessions_ha.py): từ khoá gõ vào ô tìm của trình duyệt
phương tiện hoặc text «Tìm kiếm»; bấm một bài → loa nhận luồng của add-on và có phiên riêng.
"""
import pytest

from homeassistant.components import media_source
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.tritue_youtube_player import cast, tim_kiem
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


async def test_luong_kem_ten_ca_si_va_anh(hass, addon_server):
    """Trình duyệt phương tiện không gửi `extra` → tên/ảnh phải đi kèm kết quả resolve, ở MỌI lối phát."""
    entry, _calls, _o_tim = await _chuan_bi(hass, addon_server)
    tim_kiem.dat_tu_khoa(entry.entry_id, "trót tin")
    ket_qua = await media_source.async_browse_media(hass, f"{GOC}/{entry.entry_id}/search")

    async def phat(mcid, loa=LOA_A):
        return await media_source.async_resolve_media(hass, mcid, loa)

    def dung(p, ten):
        assert p.extra == {
            "title": ten,
            "metadata": {"title": ten, "artist": "Kenh", "images": [{"url": "https://img.example/a.jpg"}]},
            "thumb": "https://img.example/a.jpg",
        }

    bai2 = await phat(ket_qua.children[1].media_content_id)
    dung(bai2, "Bai 2")
    dung(await phat(ket_qua.children[1].media_content_id, None), "Bai 2")     # không có loa đích (vd nghe trên trình duyệt)
    dung(await phat(f"{GOC}/{entry.entry_id}/quick"), "Bai 1")
    lich_su = await media_source.async_browse_media(hass, f"{GOC}/{entry.entry_id}/history")
    dung(await phat(lich_su.children[0].media_content_id), lich_su.children[0].title.split(" — ")[0])
    kho = await entry.runtime_data.client.async_playlist_action({"action": "create", "name": "Thu"})
    pid = next(p["id"] for p in kho["playlists"] if p["name"] == "Thu")
    await entry.runtime_data.client.async_playlist_action({"action": "add", "id": pid, "items": [KET_QUA[2]]})
    dung(await phat(f"{GOC}/{entry.entry_id}/playlist/{pid}"), "Bai 3")

    # dlna_dmr của HA đọc didl_metadata.
    didl_lite = pytest.importorskip("didl_lite.didl_lite")
    xml = didl_lite.to_xml_string(bai2.didl_metadata).decode()
    for can in ("Bai 2", "Kenh", "https://img.example/a.jpg", "/api/stream/", "object.item.audioItem.musicTrack"):
        assert can in xml, xml


async def test_cast_phat_kem_ten_va_anh(hass, addon_server, monkeypatch):
    """Cast bỏ qua mọi thứ ngoài URL: cast.py phát URL của mình kèm tên/ảnh, URL lạ thì nhường HA."""
    entry, _calls, _o_tim = await _chuan_bi(hass, addon_server)
    tim_kiem.dat_tu_khoa(entry.entry_id, "trót tin")
    p = await media_source.async_resolve_media(hass, f"{GOC}/{entry.entry_id}/quick", LOA_A)
    goi = []
    monkeypatch.setattr(cast, "_phat", lambda cc, data: goi.append((cc, data)))
    assert await cast.async_play_media(hass, LOA_A, "cc", p.mime_type, p.url) is True
    assert goi == [("cc", {"media_id": p.url, "media_type": p.mime_type, **p.extra})]
    assert await cast.async_play_media(hass, LOA_A, "cc", "audio/mpeg", "http://dai.example/a.mp3") is False

    def hong(_cc, _data):
        raise RuntimeError("mất kết nối")

    monkeypatch.setattr(cast, "_phat", hong)
    assert await cast.async_play_media(hass, LOA_A, "cc", p.mime_type, p.url) is False     # HA phát thay
    assert await cast.async_get_media_browser_root_object(hass, "cast") == []
    assert await cast.async_browse_media(hass, "", "", "cast") is None


async def test_action_recent_searching_playlist(hass, addon_server):
    """Action trả từ khoá + danh sách đúng như Nguồn phương tiện; ô text đổi theo lần tìm trong trình duyệt."""
    entry, calls, o_tim = await _chuan_bi(hass, addon_server)

    async def goi():
        return await hass.services.async_call(
            DOMAIN, "recent_searching_playlist", {}, blocking=True, return_response=True
        )

    assert await goi() == {"keyword": "", "count": 0, "items": []}

    tim_kiem.dat_tu_khoa(entry.entry_id, "trót tin")      # như async_search_media của trình duyệt phương tiện
    await hass.async_block_till_done()
    assert hass.states.get(o_tim).state == "trót tin"
    kq = await goi()
    assert kq["keyword"] == "trót tin" and kq["count"] == 3
    assert kq["items"][0] == {
        "index": 0, "source": "youtube", "target": KET_QUA[0]["url"], "id": KET_QUA[0]["id"], "title": "Bai 1",
        "artist": "Kenh", "duration": 200, "thumbnail": "https://img.example/a.jpg",
    }
    thu_muc = await media_source.async_browse_media(hass, f"{GOC}/{entry.entry_id}/search")
    assert [c.title for c in thu_muc.children] == [f"{i['title']} — {i['artist']}" for i in kq["items"]]

    # source/target dùng thẳng cho play_on_players; các bài sau thành hàng đợi của phiên.
    bai = kq["items"][1]
    await hass.services.async_call(DOMAIN, "play_on_players", {
        "entry_id": entry.entry_id, "source": bai["source"], "target": bai["target"], "entity_id": [LOA_A]}, blocking=True)
    await hass.async_block_till_done()
    (phien,) = _phien(hass)
    assert (phien["title"], phien["queue_index"], phien["queue_size"]) == ("Bai 2", 1, 3)
    assert [d["extra"]["thumb"] for s, d in calls if s == "play_media"] == ["https://img.example/a.jpg"]
