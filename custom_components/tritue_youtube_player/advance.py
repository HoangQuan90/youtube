"""Server-side auto-advance: the next song plays even with every browser closed.

Before 0.9 the card advanced the queue, so closing the dashboard stopped the
music after the current song. Home Assistant sees the speakers' states, so the
integration now watches the speaker leading each session it started and, when
that speaker finishes the track, plays the session's next queue item on the
same speakers.
"""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import LOGGER
from .queue import has_session_shuffle, session_shuffle_has_next
from .queue_store import get_queue_store
from .playback import build_target_capabilities, is_native_youtube_transport
from . import lenh_cua_minh, ly_do_idle
from .sessions import (
    FINISHED_STATES,
    active_sessions,
    is_controlled_by,
    observe_interruption,
    observe_track,
    queue_item,
    session_queue_key,
)

#: Loa KHÔNG báo thời lượng bài, về idle mà không do ai ra lệnh trong Home Assistant: không phân biệt được hết bài với Stop nên sang
#: bài kế MỘT lần; idle lần nữa trong khoảng này (giây) thì là Stop thật (nút trên loa/remote) và được tôn trọng.
CHO_XAC_NHAN_DUNG_THAT_GIAY = 90

#: Chờ giữa các lần thử lại lỗi tạm thời khi tự chuyển bài (giây): 2s, 5s, 10s.
CHO_GIUA_CAC_LAN_THU_GIAY = (2, 5, 10)
#: Bỏ qua tối đa N bài lỗi vĩnh viễn liên tiếp trước khi dừng và báo người dùng.
BO_QUA_VINH_VIEN_TOI_DA = 5


def _loai_loi_tu_dong_chuyen(error: BaseException) -> str:
    """Phân loại lỗi tự chuyển bài: 'tam_thoi' | 'vinh_vien' | 'het'.

    - 'tam_thoi': 429/throttle/timeout/mất mạng → thử lại với chờ tăng dần.
    - 'vinh_vien': video bị xoá/không tồn tại/target không hợp lệ → bỏ qua bài, chuyển bài kế.
    - 'het': hết hàng đợi/phiên không còn → không phải lỗi, dừng êm.
    """
    from .api import CannotConnectError, InvalidTargetError  # noqa: PLC0415

    da_thay: set[int] = set()
    xau: BaseException | None = error
    while xau is not None and id(xau) not in da_thay:
        da_thay.add(id(xau))
        if isinstance(xau, CannotConnectError):
            return "tam_thoi"
        if isinstance(xau, InvalidTargetError):
            return "vinh_vien"
        xau = xau.__cause__ or xau.__context__
    khoa = getattr(error, "translation_key", None)
    if khoa in ("queue_end", "session_not_found"):
        return "het"
    if khoa == "invalid_target":
        return "vinh_vien"
    # playback_error và các lỗi HA khác: mặc định coi là tạm thời vì throttle
    # lúc yt-dlp extract là ca phổ biến nhất của tự dừng sau 2-3 bài.
    return "tam_thoi"


class SessionAutoAdvance:
    """Watch each session's lead speaker and play its next track at the end."""

    def __init__(self, hass: HomeAssistant, entry: Any) -> None:
        self.hass = hass
        self.entry = entry
        self._trackers: dict[tuple, dict[str, Any]] = {}
        self._watched: frozenset[str] = frozenset()
        self._unsub_states = None
        self._advancing: set[str] = set()
        # (phiên, loa) → lúc tự cứu gần nhất sau khi loa dừng sớm. Theo PHIÊN chứ không theo bài: sang bài mới thì
        # tracker đổi, còn Stop thật trên loa vẫn phải được tôn trọng.
        self._lan_tu_cuu: dict[tuple[str, str], Any] = {}
        # (phiên, loa) → hàm huỷ hẹn kiểm lại: idle ngay sau lệnh của tích hợp bị bỏ qua, hết khoảng thì kiểm lại MỘT lần.
        self._hen_lai: dict[tuple[str, str], Any] = {}

    @callback
    def async_start(self):
        unsub_coordinator = self.entry.runtime_data.async_add_listener(self._async_sessions_changed)
        self._async_sessions_changed()

        @callback
        def stop() -> None:
            unsub_coordinator()
            for huy in self._hen_lai.values():
                huy()
            self._hen_lai.clear()
            if self._unsub_states:
                self._unsub_states()
                self._unsub_states = None

        return stop

    def _sessions(self) -> list[dict[str, Any]]:
        # Máy phát không trả lời: coordinator vẫn giữ dữ liệu LẦN CUỐI → phiên «ma» — TTS dứt là tự phát lại bài của
        # một máy phát đã dừng (chủ máy 06/10/2026). Không trả lời = không điều khiển phiên nào.
        if not self.entry.runtime_data.last_update_success:
            return []
        return [
            session
            for session in active_sessions(self.entry.runtime_data.data)
            if is_controlled_by(session, self.entry.entry_id)
            and session.get("auto_advance", True) is not False
        ]

    def _lead_speaker(self, session: dict[str, Any]) -> str | None:
        """First speaker that plays the stream itself: native YouTube apps on
        TVs keep playing inside the app and never report the end."""
        source = str((session.get("item") or {}).get("source") or "")
        registry = er.async_get(self.hass)
        for entity_id in session.get("output_entity_ids") or []:
            state = self.hass.states.get(entity_id)
            if state is None:
                continue
            registry_entry = registry.async_get(entity_id)
            capability = build_target_capabilities(
                target_platform=registry_entry.platform if registry_entry else None,
                target_device_class=state.attributes.get("device_class"),
                supported_features=int(state.attributes.get("supported_features") or 0),
            )
            if source == "youtube" and is_native_youtube_transport(capability["transport"]):
                continue
            return entity_id
        return None

    @staticmethod
    def _track_key(session: dict[str, Any], entity_id: str) -> tuple:
        item = session.get("item") or {}
        queue = session.get("queue") or {}
        return (session.get("session_id"), item.get("id"), queue.get("index"), entity_id)

    @callback
    def _async_sessions_changed(self) -> None:
        leads = {lead for session in self._sessions() if (lead := self._lead_speaker(session))}
        # Loa phụ chỉ theo dõi để biết điện thoại cast tới; hết bài vẫn chỉ xét loa dẫn.
        watched = frozenset(leads.union(*(s.get("output_entity_ids") or [] for s in self._sessions())))
        if watched != self._watched:
            if self._unsub_states:
                self._unsub_states()
                self._unsub_states = None
            if watched:
                self._unsub_states = async_track_state_change_event(
                    self.hass, list(watched), self._async_state_changed
                )
            self._watched = watched
        live = {self._track_key(s, lead) for s in self._sessions() if (lead := self._lead_speaker(s))}
        self._trackers = {key: value for key, value in self._trackers.items() if key in live}
        for session in self._sessions():
            lead = self._lead_speaker(session)
            if lead and (state := self.hass.states.get(lead)):
                self._observe(session, lead, state.state, dict(state.attributes))
            for entity_id in session.get("output_entity_ids") or []:
                if entity_id != lead and (state := self.hass.states.get(entity_id)):
                    self._nhuong_neu_cast(session, entity_id, state.state, state.attributes)

    @callback
    def _async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        new_state = event.data["new_state"]
        if new_state is None:
            return
        for session in self._sessions():
            if self._lead_speaker(session) == new_state.entity_id:
                self._observe(
                    session, new_state.entity_id, new_state.state, dict(new_state.attributes), new_state.context
                )
            elif new_state.entity_id in (session.get("output_entity_ids") or []):
                self._nhuong_neu_cast(session, new_state.entity_id, new_state.state, new_state.attributes)

    @callback
    def _nhuong_neu_cast(self, session: dict[str, Any], entity_id: str, state: str, attributes: Any) -> bool:
        """Điện thoại đang cast ra loa này (R1 khai ``nguon_ngoai``): loa không còn thuộc phiên. True = đang cast, khỏi xét tiếp."""
        if not attributes.get("nguon_ngoai") or state in FINISHED_STATES:
            return False
        # Home Assistant vừa gửi bài mới, loa còn báo nhạc cast cũ: chưa kết luận gì.
        if not lenh_cua_minh.vua_gianh_loa(entity_id):
            self.hass.async_create_task(self._async_nhuong_loa(session, entity_id), eager_start=False)
        return True

    @callback
    def _observe(
        self, session: dict[str, Any], entity_id: str, state: str, attributes: dict[str, Any], context: Any = None
    ) -> None:
        # Không coi nhạc cast là TTS chen ngang — nếu không, cast xong thì bài cũ tự phát lại và giành loa (27/12/2026).
        if self._nhuong_neu_cast(session, entity_id, state, attributes):
            return
        tracker = self._trackers.setdefault(self._track_key(session, entity_id), {})
        now = dt_util.utcnow()
        # Loa vừa nhận lệnh phát do CHÍNH tích hợp gửi (Next, tự chuyển bài, phát lại): `idle` thoáng qua là chuyển bài, không phải
        # Stop hay luồng cắt (chủ máy 19/10/2026 23:37: Next làm phiên chết). Bỏ qua, hết khoảng thì kiểm lại một lần.
        if state in FINISHED_STATES and (con_lai := lenh_cua_minh.con_lai_giay(entity_id, now)) > 0:
            self._hen_kiem_lai(session, entity_id, con_lai)
            return
        # TTS / thông báo chen giữa bài: đọc xong thì phát tiếp đúng chỗ, và KHÔNG coi TTS dứt là hết bài.
        tiep = observe_interruption(tracker, state, attributes, now, session.get("item"))
        if tiep is not None:
            session_id = str(session.get("session_id") or "")
            if session_id not in self._advancing:
                self._advancing.add(session_id)
                self.hass.async_create_task(self._async_resume(session, entity_id, tiep), eager_start=False)
            return
        if "chen_tu" in tracker:
            return
        dang_phat_truoc = bool(tracker.get("seen_playing"))
        dang_tam_dung = "tam_dung_vi_tri" in tracker         # đã Tạm dừng và chưa phát lại bài của phiên
        da_het = observe_track(tracker, state, attributes, now, session.get("item"))
        # Loa tự khai lý do idle (Cast, R1, loa camera) thì tin nó hơn là đoán bằng thời lượng bài.
        ly_do = (
            ly_do_idle.doc_ly_do_idle(self.hass, entity_id, attributes)
            if dang_phat_truoc and state in FINISHED_STATES else None
        )
        if ly_do is not None:
            tracker.pop("het_khong_ro", None)
            tracker.pop("dung_som", None)
            LOGGER.info("Session %s: %s về %s, lý do loa khai: %s", session.get("session_id"), entity_id, state, ly_do)
            if dang_tam_dung and ly_do in (ly_do_idle.HET_BAI, ly_do_idle.LOI):
                # Bài đang tạm dừng không thể tự hết: «hết» là của TTS vừa đọc, «lỗi» là loa khởi động lại / mất kết nối. Người dùng để
                # tạm dừng thì giữ nguyên, chỉ nút Phát mới chạy tiếp (28/12/2026: TTS làm nhảy bài; loa tự khởi động lại 04:00 thì tự phát nhạc).
                return
            if ly_do == ly_do_idle.HET_BAI:
                da_het = True
            elif ly_do == ly_do_idle.LOI:
                self._cuu_luong_loi(session, entity_id, tracker, attributes, now)
                return
            else:                                       # người dùng dừng, hoặc nội dung khác đè lên: không còn là phiên này
                self.hass.async_create_task(self._async_remove_speaker(session, entity_id), eager_start=False)
                return
        if not da_het:
            if tracker.pop("het_khong_ro", False):
                self._xu_ly_het_khong_ro(session, entity_id, context, now)
                return
            if tracker.pop("dung_som", False):
                # Loa idle giữa bài (biết thời lượng) = Stop, dù bấm trong Home Assistant hay trên loa/remote: gỡ loa khỏi phiên,
                # không phát tiếp, không sang bài kế (28/10/2026; trước đó là «tự cứu» luồng cắt, gây Stop không dừng được).
                self.hass.async_create_task(self._async_remove_speaker(session, entity_id), eager_start=False)
            return
        session_id = str(session.get("session_id") or "")
        if session_id in self._advancing or self._next_from(session) is None:
            return
        self._advancing.add(session_id)
        self.hass.async_create_task(self._async_advance(session), eager_start=False)

    def _cuu_luong_loi(
        self, session: dict[str, Any], entity_id: str, tracker: dict[str, Any], attributes: dict[str, Any], now: Any
    ) -> None:
        """Loa KHAI lỗi luồng (không phải Stop, không phải hết bài): giữ nhạc chạy MỘT lần; lỗi lặp lại trong
        CHO_XAC_NHAN_DUNG_THAT_GIAY giây thì thôi (gỡ loa), tránh vòng lặp phát-lỗi-phát."""
        session_id = str(session.get("session_id") or "")
        if session_id in self._advancing:
            return
        truoc = self._lan_tu_cuu.get((session_id, entity_id))
        if truoc is not None and (now - truoc).total_seconds() < CHO_XAC_NHAN_DUNG_THAT_GIAY:
            self.hass.async_create_task(self._async_remove_speaker(session, entity_id), eager_start=False)
            return
        if self._loa_tua_duoc(attributes):
            position, position_at = tracker.get("position"), tracker.get("position_at")
            vi_tri = 0.0 if position is None else position + max(0.0, (now - (position_at or now)).total_seconds())
            self._ghi_tu_cuu(session_id, entity_id, now)
            self._advancing.add(session_id)
            self.hass.async_create_task(self._async_resume(session, entity_id, vi_tri), eager_start=False)
        elif self._next_from(session) is not None:
            self._ghi_tu_cuu(session_id, entity_id, now)
            self._advancing.add(session_id)
            self.hass.async_create_task(self._async_advance(session), eager_start=False)
        else:
            self.hass.async_create_task(self._async_remove_speaker(session, entity_id), eager_start=False)

    @staticmethod
    def _loa_tua_duoc(attributes: dict[str, Any]) -> bool:
        """Loa có khả năng SEEK không. Thiếu thông tin thì coi là tua được."""
        features = attributes.get("supported_features")
        if features is None:
            return True
        try:
            return bool(int(features) & MediaPlayerEntityFeature.SEEK)
        except (TypeError, ValueError):
            return True

    def _hen_kiem_lai(self, session: dict[str, Any], entity_id: str, con_lai: float) -> None:
        """Hẹn kiểm lại loa sau khi khoảng «vừa nhận lệnh phát» kết thúc (mỗi (phiên, loa) chỉ một hẹn)."""
        session_id = str(session.get("session_id") or "")
        khoa = (session_id, entity_id)
        if khoa in self._hen_lai:
            return

        @callback
        def _kiem_lai(_now: Any) -> None:
            self._hen_lai.pop(khoa, None)
            state = self.hass.states.get(entity_id)
            if state is None or state.state not in FINISHED_STATES:
                return                                  # đã phát bài mới (hoặc loa biến mất): không có gì phải làm
            for current in self._sessions():
                if str(current.get("session_id") or "") != session_id or self._lead_speaker(current) != entity_id:
                    continue
                tracker = self._trackers.setdefault(self._track_key(current, entity_id), {})
                if tracker.get("seen_playing"):
                    # Vẫn là bài cũ và loa im: xử lý như một lần idle bình thường (hết bài / dừng sớm / Stop).
                    self._observe(current, entity_id, state.state, dict(state.attributes), None)
                else:
                    # Bài mới chưa từng lên sóng: lệnh phát không có tác dụng → dừng hẳn, không để phiên «đang phát» mà loa im.
                    LOGGER.warning(
                        "Session %s: %s vẫn %s %s s sau lệnh phát của tích hợp, bài chưa từng phát — gỡ loa khỏi phiên",
                        session_id, entity_id, state.state, lenh_cua_minh.KHOANG_GIAY)
                    self.hass.async_create_task(self._async_remove_speaker(current, entity_id), eager_start=False)

        self._hen_lai[khoa] = async_call_later(self.hass, con_lai + 1.5, _kiem_lai)

    @staticmethod
    def _da_ra_lenh(context: Any) -> bool:
        """Sự kiện đổi trạng thái do người dùng hoặc automation trong Home Assistant ra lệnh (mang user_id / parent_id)."""
        return bool(getattr(context, "user_id", None) or getattr(context, "parent_id", None))

    def _xu_ly_het_khong_ro(
        self, session: dict[str, Any], entity_id: str, context: Any, now: Any
    ) -> None:
        """Loa về idle khi KHÔNG biết thời lượng bài: sang bài kế hoặc dừng hẳn, không để phiên «playing» mà loa đã im.

        Không phân biệt được hết bài / luồng cắt / nút trên loa nên LUÔN sang bài kế (không phát lại: phát lại bài đã hết là
        sai). Stop trong Home Assistant (user_id/parent_id) hoặc hết bài kế → gỡ loa (dừng là dừng hẳn); đã tự chuyển trong
        CHO_XAC_NHAN_DUNG_THAT_GIAY giây → Stop thật (nút trên loa/remote).
        """
        session_id = str(session.get("session_id") or "")
        if session_id in self._advancing:
            return
        truoc = self._lan_tu_cuu.get((session_id, entity_id))
        gan_day = truoc is not None and (now - truoc).total_seconds() < CHO_XAC_NHAN_DUNG_THAT_GIAY
        co_bai_ke = self._next_from(session) is not None
        sang_bai_ke = co_bai_ke and not self._da_ra_lenh(context) and not gan_day
        LOGGER.warning(
            "Session %s: %s went idle, bài không rõ thời lượng (user_id=%s parent_id=%s, có bài kế=%s, tự chuyển lần trước %s s trước) — %s",
            session_id, entity_id, getattr(context, "user_id", None), getattr(context, "parent_id", None), co_bai_ke,
            "-" if truoc is None else f"{(now - truoc).total_seconds():.0f}",
            "sang bài kế" if sang_bai_ke else "coi là Stop/hết hàng đợi, gỡ loa khỏi phiên",
        )
        if sang_bai_ke:
            self._ghi_tu_cuu(session_id, entity_id, now)
            self._advancing.add(session_id)
            self.hass.async_create_task(self._async_advance(session), eager_start=False)
        else:
            self.hass.async_create_task(self._async_remove_speaker(session, entity_id), eager_start=False)

    def _ghi_tu_cuu(self, session_id: str, entity_id: str, now: Any) -> None:
        self._lan_tu_cuu[(session_id, entity_id)] = now
        # Bỏ các ghi nhớ đã quá hạn (khoảng xác nhận × 4) để bản đồ không phình theo số phiên.
        han = CHO_XAC_NHAN_DUNG_THAT_GIAY * 4
        for key in [k for k, v in self._lan_tu_cuu.items() if (now - v).total_seconds() > han]:
            del self._lan_tu_cuu[key]

    def _next_from(self, session: dict[str, Any]) -> str | None:
        """Where the next song comes from: the session's bound Queue while it has songs left
        (then STOP — 0.27.18: a queue-bound session no longer falls through to the session's
        own queue, fixing «action queue ra bài không có trong queue»); otherwise the single
        household queue while it has songs left, then the session's own queue."""
        queue_key = session_queue_key(session)
        if queue_key:
            # Phiên do `play_queue` / «Phát hàng đợi» chủ động gắn với hàng đợi: hết bài của hàng đợi thì DỪNG. Trước đây rơi xuống
            # hàng đợi riêng của phiên (bài còn sót của playlist phát trước đó trên cùng loa) → phát «bài không có trong queue»
            # (chủ máy báo 20/10/2026).
            return "queue" if get_queue_store(self.hass).has_next(queue_key) else None
        outputs = session.get("output_entity_ids") or []
        if outputs and get_queue_store(self.hass).has_next(outputs[0]):
            return "queue"
        if has_session_shuffle(session):
            return "session" if session_shuffle_has_next(session) else None
        if queue_item(session, 1) is not None:
            return "session"
        return None

    async def _async_nhuong_loa(self, session: dict[str, Any], entity_id: str) -> None:
        from .services import async_nhuong_loa  # noqa: PLC0415

        try:
            await async_nhuong_loa(self.hass, self.entry, entity_id)
        except HomeAssistantError as error:
            LOGGER.warning("Nhường loa %s khỏi phiên %s lỗi: %s", entity_id, session.get("session_id"), error)

    async def _async_remove_speaker(self, session: dict[str, Any], entity_id: str) -> None:
        from .services import async_remove_players  # noqa: PLC0415

        try:
            LOGGER.info("Session %s: %s stopped before the end of the song — removing it from the session",
                        session.get("session_id"), entity_id)
            await async_remove_players(self.hass, self.entry, [entity_id])
        except HomeAssistantError as error:
            LOGGER.warning("Removing %s from session %s failed: %s", entity_id, session.get("session_id"), error)

    async def _async_resume(self, session: dict[str, Any], lead: str, position: float) -> None:
        """Phát lại bài của phiên trên các loa của nó rồi tua tới ``position`` (loa nào có SEEK)."""
        from .services import _async_play_session_item  # noqa: PLC0415

        session_id = str(session.get("session_id") or "")
        item = session.get("item") or {}
        try:
            LOGGER.info("Session %s interrupted on %s (TTS/announcement) — resuming at %.0f s",
                        session_id, lead, position)
            await _async_play_session_item(self.hass, self.entry, session, item)
            await self._async_seek_when_playing(session, lead, position)
        except HomeAssistantError as error:
            LOGGER.warning("Resuming session %s after an interruption failed: %s", session_id, error)
        finally:
            self._advancing.discard(session_id)

    async def _async_seek_when_playing(self, session: dict[str, Any], lead: str, position: float) -> None:
        """Chờ loa dẫn phát lại (theo SỰ KIỆN đổi trạng thái, tối đa 15 s) rồi tua mọi loa của phiên có SEEK tới
        ``position``."""
        import asyncio  # noqa: PLC0415

        from .sessions import PLAYING_STATES  # noqa: PLC0415

        if position < 3:
            return
        state = self.hass.states.get(lead)
        if state is None or state.state not in PLAYING_STATES:
            da_phat: asyncio.Future = self.hass.loop.create_future()

            @callback
            def _doi(event: Event[EventStateChangedData]) -> None:
                new_state = event.data["new_state"]
                if new_state is not None and new_state.state in PLAYING_STATES and not da_phat.done():
                    da_phat.set_result(None)

            unsub = async_track_state_change_event(self.hass, [lead], _doi)
            try:
                await asyncio.wait_for(da_phat, 15)
            except TimeoutError:
                LOGGER.debug("Resume: %s did not start playing again, not seeking", lead)
                return
            finally:
                unsub()
        seek = [
            entity_id for entity_id in session.get("output_entity_ids") or []
            if (st := self.hass.states.get(entity_id)) is not None
            and int(st.attributes.get("supported_features") or 0) & 2
        ]
        LOGGER.debug("Resume: %s playing again, seeking %s to %.0f s", lead, seek, position)
        if seek:
            await self.hass.services.async_call(
                "media_player", "media_seek", {"entity_id": seek, "seek_position": round(position)}, blocking=True)

    async def _async_advance(self, session: dict[str, Any]) -> None:
        # services imports HA actions lazily
        from .services import async_play_queue_next, async_skip  # noqa: PLC0415

        session_id = str(session.get("session_id") or "")
        try:
            await self._async_chuyen_bai_co_thu_lai(session, async_play_queue_next, async_skip)
        finally:
            self._advancing.discard(session_id)

    async def _async_chuyen_bai(
        self, session: dict[str, Any], fn_queue_next, fn_skip, buoc: int = 1
    ) -> None:
        """Chuyển sang bài kế một lần (không thử lại).

        ``buoc``: số bài nhảy qua so với con trỏ hiện tại. NV202: khi bài vừa
        thử hỏng VĨNH VIỄN, lần thử kế nhảy QUA nó (buoc+1) thay vì phát lại nó.
        """
        if self._next_from(session) == "queue":
            await fn_queue_next(self.hass, self.entry, session)
        else:
            await fn_skip(
                self.hass, self.entry, session.get("session_id"), buoc,
                giu_phien_khi_loi=True,
            )

    async def _async_chuyen_bai_co_thu_lai(
        self, session: dict[str, Any], fn_queue_next, fn_skip
    ) -> None:
        """Tự chuyển bài có phân loại lỗi (sửa bug tự dừng sau 2-3 bài).

        - Lỗi tạm thời (YouTube throttle/429 lúc extract, mất mạng): thử lại với
          chờ tăng dần. Lưu ý đường queue đã pop bài trước khi phát nên "thử lại"
          thực chất là thử bài kế — vẫn tốt hơn dừng hẳn.
        - Lỗi vĩnh viễn (video bị xoá/không tồn tại): bỏ qua bài ngay, chuyển bài kế.
        - Hết hàng đợi: dừng êm, không báo.
        Hết retry hoặc quá nhiều bài lỗi vĩnh viễn liên tiếp → báo người dùng qua
        persistent_notification thay vì im lặng như trước.
        """
        session_id = str(session.get("session_id") or "")
        bo_qua_vinh_vien = 0
        buoc = 1
        loi_cho_xu_ly: HomeAssistantError | None = None
        while True:
            try:
                if loi_cho_xu_ly is not None:
                    raise loi_cho_xu_ly
                await self._async_chuyen_bai(session, fn_queue_next, fn_skip, buoc=buoc)
                return
            except HomeAssistantError as error:
                loi_cho_xu_ly = None
                loai = _loai_loi_tu_dong_chuyen(error)
                if loai == "het":
                    LOGGER.debug("Auto-advance of session %s: hết hàng đợi, dừng êm", session_id)
                    return
                if loai == "vinh_vien":
                    bo_qua_vinh_vien += 1
                    if bo_qua_vinh_vien >= BO_QUA_VINH_VIEN_TOI_DA:
                        LOGGER.error(
                            "Auto-advance of session %s: %d bài lỗi vĩnh viễn liên tiếp — dừng",
                            session_id, bo_qua_vinh_vien)
                        await self._async_bao_loi_nguoi_dung(
                            session_id,
                            f"Tự chuyển bài dừng: {bo_qua_vinh_vien} bài liên tiếp không phát được "
                            "(video có thể đã bị xoá hoặc không tồn tại).")
                        return
                    # NV202: bài vừa thử hỏng vĩnh viễn → lần tới nhảy QUA nó
                    # (buoc+1), không phát lại nó. Bước nhảy tính từ con trỏ lúc
                    # bắt đầu nên đúng cả khi máy phát đã/không kịp ghi nhận bài hỏng.
                    buoc += 1
                    LOGGER.warning(
                        "Auto-advance of session %s: bỏ qua bài lỗi vĩnh viễn (%s), chuyển bài kế (%d/%d)",
                        session_id, error, bo_qua_vinh_vien, BO_QUA_VINH_VIEN_TOI_DA)
                    continue
                # loai == "tam_thoi"
                loi_cuoi = await self._async_thu_lai_tam_thoi(
                    session, fn_queue_next, fn_skip, session_id, error)
                if loi_cuoi is None:
                    return
                if _loai_loi_tu_dong_chuyen(loi_cuoi) == "tam_thoi":
                    LOGGER.error(
                        "Auto-advance of session %s: vẫn lỗi sau %d lần thử (%s) — dừng",
                        session_id, len(CHO_GIUA_CAC_LAN_THU_GIAY), loi_cuoi)
                    await self._async_bao_loi_nguoi_dung(
                        session_id,
                        "Tự chuyển bài dừng: máy phát nhạc không trả lời sau nhiều lần thử "
                        f"({loi_cuoi}). Hãy thử phát lại.")
                    return
                # Lỗi đổi loại trong lúc thử lại → vòng lặp phân loại lại từ đầu.
                loi_cho_xu_ly = loi_cuoi

    async def _async_thu_lai_tam_thoi(
        self, session: dict[str, Any], fn_queue_next, fn_skip,
        session_id: str, loi_dau: HomeAssistantError,
    ) -> HomeAssistantError | None:
        """Thử lại lỗi tạm thời với chờ tăng dần.

        Trả None nếu một lần thử thành công; ngược lại trả lỗi cuối cùng
        (có thể đã đổi loại — để vòng ngoài phân loại lại).
        """
        loi = loi_dau
        for lan, cho_giay in enumerate(CHO_GIUA_CAC_LAN_THU_GIAY, start=1):
            LOGGER.warning(
                "Auto-advance of session %s thất bại (lần thử %d/%d): %s — thử lại sau %d giây",
                session_id, lan, len(CHO_GIUA_CAC_LAN_THU_GIAY), loi, cho_giay)
            await asyncio.sleep(cho_giay)
            try:
                await self._async_chuyen_bai(session, fn_queue_next, fn_skip)
            except HomeAssistantError as loi_moi:
                if _loai_loi_tu_dong_chuyen(loi_moi) != "tam_thoi":
                    return loi_moi
                loi = loi_moi
            else:
                LOGGER.info(
                    "Auto-advance of session %s: thử lại lần %d thành công", session_id, lan)
                return None
        return loi

    async def _async_bao_loi_nguoi_dung(self, session_id: str, thong_bao: str) -> None:
        """Báo cho người dùng qua persistent notification (không im lặng như trước)."""
        try:
            await self.hass.services.async_call(
                "persistent_notification", "create",
                {"title": "TriTue YouTube Player",
                 "message": thong_bao,
                 "notification_id": f"tritue_youtube_advance_{session_id}"},
                blocking=False,
            )
        except Exception as error:  # noqa: BLE001 — báo lỗi không được làm hỏng luồng chính
            LOGGER.warning(
                "Không gửi được thông báo tự chuyển bài cho phiên %s: %s", session_id, error)
