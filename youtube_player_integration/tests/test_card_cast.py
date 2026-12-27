"""Thẻ khi điện thoại đang cast ra loa R1 (thuộc tính ``nguon_ngoai``), trong Chrome thật: hiện đúng bài và nút điều khiển nhạc cast."""
import html
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_card_danh_sach_loa import CARD, CHROME

PAGE = """<!doctype html><meta charset="utf-8"><body><pre id="out">chưa chạy</pre>
<script src="@CARD@"></script>
<script>(async () => {
const ENT = "media_player.yt", R1 = "media_player.r1", BEP = "media_player.bep";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function dung({ chon, phien = [], r1, hang = null, bam = [], an = [] }) {
  localStorage.clear();
  const goi = [];
  const states = {
    [ENT]: { entity_id: ENT, state: phien.length ? "playing" : "idle", attributes: { friendly_name: "YT", supported_features: 4346625, sessions: phien,
      session_revision: 1, config_entry_id: "E1", output_entity_ids: [] } },
    [R1]: { entity_id: R1, state: "playing", attributes: { friendly_name: "R1", supported_features: 1048576 | 512 | 4096 | 1 | 16384 | 2 | 4, ...r1 } },
    [BEP]: { entity_id: BEP, state: "playing", attributes: { friendly_name: "Bep", supported_features: 512 | 4096 | 1 | 16384 } },
  };
  const hass = { states, entities: { [ENT]: { entity_id: ENT, platform: "tritue_youtube_player" } }, config: { language: "vi" },
    user: { is_admin: true }, language: "vi", hassUrl: (p) => "http://ha.local:8123" + p,
    callService: async (d, s, data) => { goi.push([d + "." + s, data]); return {}; },
    callApi: async () => (hang || {}), callWS: async () => ({}), connection: { subscribeEvents: async () => () => {} } };
  const c = document.createElement("tritue-youtube-player-card"); document.body.appendChild(c);
  c.setConfig({ entity: ENT }); c.hass = hass; await sleep(200);
  c._manualSelection = true; c._selectedPlayers = new Set(chon); c._lastTicked = chon[chon.length - 1] || null;
  c._hiddenPlayers = new Set(an);
  if (hang) c._queueLists[c._queueKey()] = hang;
  c.hass = { ...hass, states: { ...states } }; c._syncNowPlaying(); c._updateTransportState(); c._updateProgress(); await sleep(100);
  const q = (x) => c.shadowRoot.querySelector(x);
  goi.length = 0;
  const r = { ten: q(".nghe-ten").textContent, phu: q(".nghe-phu").textContent, nguon: q(".nghe-nguon").textContent, bia: q(".nghe-bia img").src,
    ke: !q(".next").disabled, truoc: !q(".previous").disabled, dungNut: !q(".stop").disabled, nghe: !q(".device-sound").hidden, thanh: !q(".progress").hidden };
  for (const b of bam) { if (b === "stop") await c._stop(); else if (b === "pp") await c._transport("media_play_pause"); else await c._skip(b); }
  // Đang nghe một bài trên chính máy này (tạm dừng) trong lúc loa nhận cast.
  __may.item = { id: "x", source: "youtube" }; r.kieuKhiNgheMay = c._progressState().kieu; __may.item = null;
  r.goi = goi; c.remove();
  return r;
}
const cast = { nguon_ngoai: "youtube_cast", supported_features: 1048576 | 512 | 4096 | 1 | 16384 | 2 | 4 | 48, media_title: "Bai cast", media_artist: "Ca si",
  entity_picture: "/api/media_player_proxy/x?token=1", media_duration: 200, media_position: 10, media_position_updated_at: new Date().toISOString(),
  media_content_id: "http://192.168.1.2:8018/stream/" + "a".repeat(32) + ".m4a" };
const pBep = { session_id: "s1", id: "dQw4w9WgXcQ", title: "Bai HA", artist: "X", source: "youtube", queue_index: 0, queue_size: 3, output_entity_ids: [BEP] };
const hang = { items: [{ uid: "1", id: "M7lc1UVf-VE", source: "youtube" }, { uid: "2", id: "llPioQNSBLY", source: "youtube" }], current: "1", order: "sequential", played: [] };
const kq = {
  cast: await dung({ chon: [R1], r1: cast, hang, bam: [1, -1, "pp", "stop"] }),
  khongChon: await dung({ chon: [], r1: cast }),
  haiLoa: await dung({ chon: [R1, BEP], r1: cast, phien: [pBep], bam: [1] }),
  haiLoaR1Cuoi: await dung({ chon: [BEP, R1], r1: cast, phien: [pBep], bam: [1, "pp"] }),
  haiLoaBepCuoi: await dung({ chon: [R1, BEP], r1: cast, phien: [pBep], bam: ["pp"] }),
  an: await dung({ chon: [], r1: cast, an: [R1] }),
  dlna: await dung({ chon: [R1], r1: { nguon_ngoai: "dlna" } }),
  thuong: await dung({ chon: [R1], r1: { media_title: "Dai VOV" } }),
};
document.getElementById("out").textContent = JSON.stringify({ kq });
})().catch((e) => { document.getElementById("out").textContent = "LOI " + e.stack; });</script>"""


@unittest.skipUnless(CHROME, "không có Chrome trong môi trường này — test thẻ trong trình duyệt chưa chạy")
class CastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "cast.html"
            # Bản sao của thẻ, mở thêm bộ phát trên máy (nằm trong phạm vi kín) cho trang thử.
            the, moc = CARD.read_text(encoding="utf-8"), "const YOUTUBE_SUGGESTED_CATEGORIES"
            assert the.count(moc) == 1
            ban_sao = Path(tmp) / "the.js"
            ban_sao.write_text(the.replace(moc, "window.__may = deviceAudio;\n" + moc), encoding="utf-8")
            page.write_text(PAGE.replace("@CARD@", ban_sao.as_uri()), encoding="utf-8")
            done = subprocess.run(
                [CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--allow-file-access-from-files",
                 f"--user-data-dir={tmp}/hs", "--virtual-time-budget=20000", "--dump-dom", page.as_uri()],
                capture_output=True, text=True, timeout=120)
        m = re.search(r'<pre id="out">(.*?)</pre>', done.stdout, re.S)
        if not m or not html.unescape(m.group(1)).startswith("{"):
            raise AssertionError("trang thử không in kết quả:\n" + (m.group(1) if m else done.stdout[:600]) + done.stderr[-400:])
        cls.kq = json.loads(html.unescape(m.group(1)))["kq"]

    def test_hien_bai_dang_cast(self):
        for ca in ("cast", "khongChon"):
            r = self.kq[ca]
            self.assertEqual("Bai cast", r["ten"])
            self.assertIn("Đang cast từ điện thoại", r["phu"])
            self.assertIn("Ca si", r["phu"])
            self.assertEqual("Cast YouTube", r["nguon"])
            self.assertEqual("http://ha.local:8123/api/media_player_proxy/x?token=1", r["bia"])
            self.assertTrue(r["ke"] and r["truoc"] and r["dungNut"] and r["thanh"])
            self.assertFalse(r["nghe"])                       # không có mã bài: không nghe theo trên máy này được

    def test_nut_dieu_khien_nhac_cast_khong_phat_hang_doi_cua_nha(self):
        self.assertEqual([["media_player." + s, {"entity_id": ["media_player.r1"]}] for s in (
            "media_next_track", "media_previous_track", "media_play_pause", "media_stop")], self.kq["cast"]["goi"])

    def test_loa_cham_sau_cung_quyet_dinh(self):
        self.assertEqual("Bai HA", self.kq["haiLoa"]["ten"])
        self.assertEqual("tritue_youtube_player.skip", self.kq["haiLoa"]["goi"][0][0])
        self.assertEqual("Bai cast", self.kq["haiLoaR1Cuoi"]["ten"])
        self.assertEqual([["media_player." + s, {"entity_id": ["media_player.r1"]}] for s in ("media_next_track", "media_play_pause")],
                         self.kq["haiLoaR1Cuoi"]["goi"])      # Tạm dừng không đụng tới Bếp
        self.assertEqual({"media_player.r1", "media_player.bep"}, set(self.kq["haiLoaBepCuoi"]["goi"][0][1]["entity_id"]))

    def test_dang_nghe_tren_may_thi_thanh_tua_khong_theo_nhac_cast(self):
        self.assertEqual("may", self.kq["cast"]["kieuKhiNgheMay"])
        self.assertEqual("may", self.kq["khongChon"]["kieuKhiNgheMay"])

    def test_loa_da_an_khong_tu_hien_lai(self):
        self.assertEqual("Chưa phát bài nào", self.kq["an"]["ten"])

    def test_nguon_dlna_khac_khong_co_nut_chuyen_bai(self):
        r = self.kq["dlna"]
        self.assertEqual("Đang phát từ thiết bị khác", r["ten"])
        self.assertFalse(r["ke"] or r["truoc"])

    def test_khong_cast_thi_nhu_cu(self):
        self.assertEqual("Chưa phát bài nào", self.kq["thuong"]["ten"])


if __name__ == "__main__":
    unittest.main()
