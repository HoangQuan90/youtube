import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import gioi_han
from playlists import PlaylistError, PlaylistStore, is_share_code, read_share_code, share_code
from search import (
    SearchUnavailableError,
    fetch_youtube_playlist,
    search_facebook,
    search_youtube,
    search_zing,
    youtube_playlist_id,
)
from session import PlaybackSession
from streaming import (
    InvalidStreamTokenError,
    StreamUnavailableError,
    build_signed_stream_url,
    fetch_zing_playlist,
    normalize_public_base_url,
    resolve_facebook_audio,
    resolve_facebook_video,
    resolve_youtube_audio,
    resolve_youtube_video,
    resolve_zing_stream,
    stream_cache_seconds,
    validate_stream_target,
    validate_zing_target,
    verify_stream_token,
    youtube_video_target,
    zing_playlist_id,
)

# Tham số BẮT BUỘC cho khung nhúng, và vì sao từng cái có mặt:
#   enablejsapi=1  — mở đường postMessage để TRANG BIẾT khung báo lỗi. Thiếu nó
#                    thì YouTube vẽ hộp lỗi của riêng nó và giao diện không hề
#                    hay biết, nên không thể nói gì với người dùng. Chủ máy gửi
#                    ảnh đúng cảnh đó 20/09/2026: hộp "Lỗi 153" đè lên chữ.
#   playsinline=1  — điện thoại phát ngay trong trang thay vì bung toàn màn.
#   rel=0          — hết bài không gợi ý video của kênh khác.
EMBED_PARAMS = "enablejsapi=1&playsinline=1&rel=0"

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
PLAYLIST_ID = re.compile(r"^[A-Za-z0-9_-]{10,80}$")
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}
STATIC_DIR = Path(__file__).with_name("static")
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
APP_VERSION = "0.8.1"
API_VERSION = "1"

#: Size of each chunk the proxy asks Google for. Measured 21/09/2026 on an 82 MB
#: track: asking open-ended gives 0.033 MB/s, asking for 4 MB chunks gives 15 MB/s
#: (~450x). Smaller chunks mean more connections; 4 MB already arrives at full rate
#: on the first chunk (0.09 s), so sound still starts promptly.
STREAM_CHUNK = 4 * 1024 * 1024
STREAM_RETRY_DELAYS = (0.5, 1.0, 2.0, 2.0, 2.0)
MAX_STREAM_RETRIES = 5


def _kiem_tra_ban_noi(response, expected_offset: int, expected_total: int | None):
    """Kiem tra ban noi tu nguon: PHAI la HTTP 206, Content-Range bat dau dung offset va cung tong co."""
    status = getattr(response, "status", None)
    if status is None:
        status = getattr(response, "code", None)
    if status is None and callable(getattr(response, "getcode", None)):
        status = response.getcode()
    if status != 206:
        return False, f"status {status} != 206"

    cr = ""
    if hasattr(response, "headers") and response.headers:
        if hasattr(response.headers, "get"):
            cr = response.headers.get("Content-Range") or ""
            if not cr:
                for k, v in response.headers.items():
                    if k.lower() == "content-range":
                        cr = v
                        break
    cr = str(cr).strip()
    match = re.match(r"^bytes\s+(\d+)-(\d+)/(\d+)$", cr, re.IGNORECASE)
    if not match:
        return False, f"Content-Range khong hop le: {cr!r}"

    cr_start = int(match.group(1))
    cr_total = int(match.group(3))

    if cr_start != expected_offset:
        return False, f"offset bat dau {cr_start} != {expected_offset}"

    if expected_total is not None and cr_total != expected_total:
        return False, f"tong co doi thanh {cr_total} != {expected_total}"

    return True, ""


def stream_total_size(response) -> int:
    """The REAL size of the whole file, read from "Content-Range: bytes a-b/TOTAL".

    Content-Length is no help for a chunk: it only describes that chunk.
    """
    total = str(response.headers.get("Content-Range") or "").rsplit("/", 1)[-1].strip()
    if total.isdigit():
        return int(total)
    length = str(response.headers.get("Content-Length") or "").strip()
    return int(length) if length.isdigit() else 0


FACEBOOK_ID = re.compile(r"^[0-9]{5,25}$")
FACEBOOK_HOSTS = {
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "web.facebook.com",
}


def normalize_facebook_target(raw_target):
    """Mã video Facebook, từ chính mã số hoặc từ một link người dùng dán.

    Nhận: /reel/<mã>, /watch/?v=<mã>, /<trang>/videos/<mã>/, /videos/<mã>.
    KHÔNG nhận link chia sẻ dạng /share/v/<mã ngắn> — đo 19/09/2026: bộ bóc luồng
    không nhận dạng được dạng đó ("No suitable extractor"), và mã trong đó không phải
    mã video. Nhận bừa dạng ấy chỉ đẩy lỗi xuống sâu hơn rồi báo sai nguyên nhân."""
    target = str(raw_target or "").strip()
    if FACEBOOK_ID.fullmatch(target):
        return target
    parsed = urlsplit(target if "//" in target else f"https://{target}")
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in FACEBOOK_HOSTS:
        raise ValueError("invalid_facebook_target")
    phan = [doan for doan in parsed.path.split("/") if doan]
    video_id = ""
    if parsed.path.rstrip("/").endswith("/watch") or parsed.path == "/watch":
        video_id = parse_qs(parsed.query).get("v", [""])[0]
    elif phan and phan[0] == "reel" and len(phan) > 1:
        video_id = phan[1]
    elif "videos" in phan:
        # Quét tìm đoạn LÀ CHUỖI SỐ (Facebook chèn tên bài vào giữa) — xem chú thích
        # cùng nội dung ở `facebook_url_query` trong search.py.
        sau = phan[phan.index("videos") + 1 :]
        video_id = next((doan for doan in sau if FACEBOOK_ID.fullmatch(doan)), "")
    if not FACEBOOK_ID.fullmatch(video_id):
        raise ValueError("invalid_facebook_target")
    return video_id


def facebook_video_target(video_id, max_height):
    """Đích cho phần HÌNH: "<mã>:<chiều cao>". Facebook chỉ có hai bậc gộp sẵn (hd/sd)
    nên chiều cao ở đây chỉ dùng để chọn giữa hai bậc ấy."""
    try:
        height = int(max_height or 0)
    except (TypeError, ValueError):
        height = 0
    chon = 720 if height >= 720 or height == 0 else 480
    return f"{video_id}:{chon}"


def normalize_target(raw_target):
    target = str(raw_target or "").strip()
    video_id = target if VIDEO_ID.fullmatch(target) else None
    playlist_id = None

    if video_id is None:
        parsed = urlsplit(target)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or host not in YOUTUBE_HOSTS:
            raise ValueError("invalid_youtube_target")
        if host == "youtu.be":
            video_id = parsed.path.strip("/").split("/", 1)[0]
        elif parsed.path == "/watch":
            query = parse_qs(parsed.query)
            video_id = query.get("v", [""])[0]
            playlist_id = query.get("list", [""])[0]
        elif parsed.path.startswith(("/shorts/", "/embed/")):
            video_id = parsed.path.rstrip("/").rsplit("/", 1)[-1]
        elif parsed.path == "/playlist":
            playlist_id = parse_qs(parsed.query).get("list", [""])[0]

    if VIDEO_ID.fullmatch(video_id or ""):
        target = {
            "kind": "video",
            "id": video_id,
            "embed_url": (
                f"https://www.youtube-nocookie.com/embed/{video_id}"
                f"?autoplay=1&{EMBED_PARAMS}"
            ),
        }
        if PLAYLIST_ID.fullmatch(playlist_id or ""):
            target["playlist_id"] = playlist_id
            target["embed_url"] = (
                f"https://www.youtube-nocookie.com/embed/{video_id}"
                f"?list={playlist_id}&autoplay=1&{EMBED_PARAMS}"
            )
        return target

    if PLAYLIST_ID.fullmatch(playlist_id or ""):
        return {
            "kind": "playlist",
            "id": playlist_id,
            "embed_url": (
                "https://www.youtube-nocookie.com/embed/videoseries"
                f"?list={playlist_id}&autoplay=1&{EMBED_PARAMS}"
            ),
        }

    raise ValueError("invalid_youtube_target")


class PlayerServer(ThreadingHTTPServer):
    def __init__(
        self,
        address,
        handler,
        *,
        data_dir,
        app_title,
        max_history,
        integration_token,
        public_base_url="",
    ):
        super().__init__(address, handler)
        self.data_dir = Path(data_dir)
        self.app_title = app_title
        self.max_history = max_history
        self.integration_token = integration_token
        self.public_base_url = (
            normalize_public_base_url(public_base_url) if public_base_url else ""
        )
        self.history_lock = threading.Lock()
        self.player_lock = threading.Lock()
        self.search_lock = threading.Lock()
        self.zing_result_lock = threading.Lock()
        self.stream_lock = threading.Lock()
        self.zing_result_cache = {}
        self.stream_cache = {}
        self.prefetching = set()
        # Dia chi LAN ma Home Assistant vua dung de goi add-on. Hoc tu chinh
        # ket noi da xac thuc bang token, nen Ingress (khong mang token) khong
        # bao gio lot vao day va lam quang ba dia chi noi bo cua Supervisor.
        self.address_lock = threading.Lock()
        self.learned_base_url = ""
        self.prefetch_streams = True
        self.playback_session = PlaybackSession()
        # Playlists shared by the whole household (the same store as c2a's).
        self.playlists = PlaylistStore(self.data_dir / "playlists.json")

    @property
    def history_path(self):
        return self.data_dir / "history.json"

    def load_history(self):
        with self.history_lock:
            if not self.history_path.exists():
                return []
            try:
                value = json.loads(self.history_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return []
            return value if isinstance(value, list) else []

    def add_history(self, target):
        with self.history_lock:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            history = []
            if self.history_path.exists():
                try:
                    value = json.loads(self.history_path.read_text(encoding="utf-8"))
                    history = value if isinstance(value, list) else []
                except (OSError, json.JSONDecodeError):
                    history = []
            history = [target] + [item for item in history if item != target]
            history = history[: self.max_history]
            temporary_path = self.history_path.with_suffix(".json.tmp")
            temporary_path.write_text(
                json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temporary_path.replace(self.history_path)

    def clear_history(self):
        with self.history_lock:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            temporary_path = self.history_path.with_suffix(".json.tmp")
            temporary_path.write_text("[]\n", encoding="utf-8")
            temporary_path.replace(self.history_path)

    def get_player(self):
        with self.player_lock:
            session = self.playback_session.snapshot()
        return {"state": session["state"], "item": session["item"]}

    def get_session(self):
        with self.player_lock:
            return self.playback_session.snapshot()

    def get_sessions(self):
        with self.player_lock:
            return self.playback_session.snapshot(), self.playback_session.snapshots()

    def play(self, target, *, raw_target=""):
        with self.player_lock:
            session = self.playback_session.start(
                "youtube", raw_target or target.get("id"), fallback_item=target
            )
        self.add_history(session["item"])
        return session

    def record_session(
        self,
        source,
        target,
        *,
        output_entity_ids,
        media_content_type="",
        volume_level=None,
        session_id=None,
        controller="",
        auto_advance=True,
        playlist_id=None,
    ):
        queue_items = self.playlists.get(playlist_id)["items"] if playlist_id else None
        if source == "youtube":
            fallback = normalize_target(target)
        elif source == "zing":
            target = self.require_public_zing_result(target)
            fallback = {"source": "zing", "kind": "song", "id": target, "url": target}
        elif source == "facebook":
            # Thiếu nhánh này thì NGHE TRÊN MÁY chạy còn PHÁT RA LOA hỏng: đường ra loa
            # đi qua đây, đường nghe trên máy thì không. Hai đường khác nhau nên sửa
            # một chỗ mà tưởng xong là kiểu sót kinh điển.
            video_id = normalize_facebook_target(target)
            target = video_id
            fallback = {
                "source": "facebook",
                "kind": "video",
                "id": video_id,
                "url": f"https://www.facebook.com/watch/?v={video_id}",
            }
        elif source == "http":
            fallback = None
        else:
            raise ValueError("unsupported_session_source")
        with self.player_lock:
            session = self.playback_session.start(
                source,
                target,
                fallback_item=fallback,
                output_entity_ids=output_entity_ids,
                media_content_type=media_content_type,
                volume_level=volume_level,
                session_id=session_id,
                controller=controller,
                auto_advance=auto_advance,
                queue_items=queue_items,
            )
        self.add_history(session["item"])
        self.prefetch_next(session)
        return session

    def prefetch_next(self, session):
        """Resolve the session's next song in the background, so "next" and
        auto-advance start at once instead of waiting for yt-dlp."""
        queue = (session or {}).get("queue") or {}
        items = queue.get("items") or []
        index = int(queue.get("index", -1)) + 1
        if not self.prefetch_streams or not session.get("output_entity_ids") or not 0 < index < len(items):
            return
        item = items[index]
        source = item.get("source")
        target = item.get("url") or item.get("id")
        if source not in {"youtube", "zing"} or item.get("kind") not in {"video", "song"} or not target:
            return
        key = (source, target)
        with self.stream_lock:
            if key in self.prefetching:
                return
            self.prefetching.add(key)

        def run():
            try:
                self.prepare_stream(source, target)
            except (ValueError, StreamUnavailableError, OSError):
                pass  # a failed prefetch only means "next" resolves on demand
            finally:
                with self.stream_lock:
                    self.prefetching.discard(key)

        threading.Thread(target=run, name="prefetch-next", daemon=True).start()

    def stop(self, expected_revision=None, session_id=None):
        with self.player_lock:
            return self.playback_session.stop(expected_revision, session_id)

    def set_session_outputs(self, session_id, output_entity_ids):
        with self.player_lock:
            return self.playback_session.set_outputs(session_id, output_entity_ids)

    def playlist_action(self, payload):
        """One playlist command from the card. Returns {"playlists": [...], ...}.

        list · create {name, items} · rename {id, name} · delete {id} · add {id | name, items}
        · remove {id, index} · move {id, index, to} · export {id} → code · import {text, name}
        (a YouTube playlist link, a Zing MP3 album/playlist link, or a share code)."""
        payload = payload if isinstance(payload, dict) else {}
        action = str(payload.get("action") or "list")
        store = self.playlists
        extra = {}
        items = payload.get("items") if isinstance(payload.get("items"), list) else []
        if action == "list":
            pass
        elif action == "create":
            extra["playlist"] = store.create(payload.get("name"), items)
        elif action == "rename":
            extra["playlist"] = store.rename(payload.get("id"), payload.get("name"))
        elif action == "delete":
            store.delete(payload.get("id"))
        elif action == "add":
            playlist_id = payload.get("id") or store.create(payload.get("name"))["id"]
            extra["playlist"], extra["added"] = store.add(playlist_id, items)
        elif action == "remove":
            extra["playlist"] = store.remove(payload.get("id"), payload.get("index"))
        elif action == "move":
            extra["playlist"] = store.move(payload.get("id"), payload.get("index"), payload.get("to"))
        elif action == "export":
            extra["code"] = share_code(store.get(payload.get("id")))
        elif action == "import":
            name, found, source_url = self._read_playlist_source(str(payload.get("text") or ""))
            if not found:
                raise PlaylistError("playlist_empty")
            extra["playlist"] = store.create(
                str(payload.get("name") or "").strip() or name, found, source_url=source_url
            )
        else:
            raise PlaylistError("invalid_playlist_action")
        return {"playlists": store.list(), **extra}

    def _read_playlist_source(self, text):
        text = text.strip()
        if is_share_code(text):
            name, found = read_share_code(text)
            return name or "Playlist chia sẻ", found, ""
        if youtube_playlist_id(text):
            name, found = fetch_youtube_playlist(text)
            return name, found, text
        if zing_playlist_id(text):
            name, found = fetch_zing_playlist(text)
            return name, found, text
        raise PlaylistError("invalid_playlist_link")

    def search(self, source, query, limit):
        """Run one metadata search at a time to bound child processes."""
        with self.search_lock:
            if source == "youtube":
                results = search_youtube(query, limit=limit)
                with self.player_lock:
                    self.playback_session.remember_search(source, results)
                return results
            if source == "zing":
                results = search_zing(query, limit=limit)
                self.remember_public_zing_results(results)
                with self.player_lock:
                    self.playback_session.remember_search(source, results)
                return results
            if source == "facebook":
                # Chỉ tra cứu được bằng LINK DÁN VÀO; `search_facebook` tự ném
                # `invalid_search_query` nếu đưa vào chữ thường.
                results = search_facebook(query, limit=limit)
                with self.player_lock:
                    self.playback_session.remember_search(source, results)
                return results
            raise ValueError("invalid_search_source")

    def remember_public_zing_results(self, results, *, ttl=3600):
        """Temporarily authorize Zing URLs that passed public search filters."""
        now = time.monotonic()
        with self.zing_result_lock:
            self.zing_result_cache = gioi_han.cat_bo_nho_dem({
                url: expiry
                for url, expiry in self.zing_result_cache.items()
                if expiry > now
            })
            for item in results:
                if (
                    not isinstance(item, dict)
                    or item.get("source") != "zing"
                    or item.get("kind") != "song"
                ):
                    continue
                try:
                    target_url = validate_zing_target(item.get("url"))
                except ValueError:
                    continue
                self.zing_result_cache[target_url] = now + int(ttl)

    def require_public_zing_result(self, target_url):
        """Accept only a Zing URL recently returned by public search (or saved in a playlist)."""
        target_url = validate_zing_target(target_url)
        if self.playlists.contains("zing", target_url):
            return target_url
        now = time.monotonic()
        with self.zing_result_lock:
            expiry = self.zing_result_cache.get(target_url, 0)
            if expiry <= now:
                self.zing_result_cache.pop(target_url, None)
                raise ValueError("unverified_zing_target")
        return target_url

    def note_reachable_address(self, host, port):
        """Ghi nho dia chi LAN dung duoc, de loa khoi phai cau hinh tay.

        Log that 17/09/2026: loi goi cua integration den tu 172.30.32.1 — mang
        NOI BO cua Supervisor, khong phai LAN. Qua NAT thi getsockname() chi tra
        ve dia chi cua chinh container, nen KHONG BAO GIO ra IP LAN cua host o
        cau hinh thuong gap. Vi vay phai tu choi cac dai docker/Supervisor:
        quang ba mot URL noi bo thi loa khong voi toi, va con te hon la im lang
        thay vi bao public_base_url_required.

        Docker cap 172.17.0.0/16 .. 172.31.0.0/16 (Supervisor dung
        172.30.32.0/23). Dai 172.16.0.0/16 KHONG bi chan vi day la LAN that o
        nhieu nha.
        """
        try:
            ip = ipaddress.ip_address(str(host))
            port = int(port)
        except (TypeError, ValueError):
            return
        if ip.is_loopback or ip.is_unspecified or ip.is_link_local or ip.is_multicast:
            return
        if ip.version == 4 and ipaddress.IPv4Address("172.17.0.0") <= ip <= ipaddress.IPv4Address("172.31.255.255"):
            return
        if not 1 <= port <= 65535:
            return
        host_part = ip.compressed if ip.version == 4 else "[" + ip.compressed + "]"
        base = "http://" + host_part + ":" + str(port)
        with self.address_lock:
            self.learned_base_url = base

    def create_stream_url(self, source, target, hint=None):
        """Create a signed LAN URL a speaker can fetch without HA credentials."""
        # Thu tu uu tien: tuy chon dat tay > goi y cua Home Assistant > dia chi
        # hoc duoc. Goi y den tu loi goi da xac thuc bang token nen dang tin nhu
        # phan con lai cua API.
        goi_y = ""
        if hint:
            try:
                goi_y = normalize_public_base_url(hint)
            except ValueError:
                goi_y = ""
        with self.address_lock:
            base_url = self.public_base_url or goi_y or self.learned_base_url
        if not base_url:
            raise ValueError("public_base_url_required")
        return build_signed_stream_url(
            base_url,
            target,
            self.integration_token,
            source=source,
            ttl=3600,
        )

    def prepare_stream(self, source, target, max_height=720):
        """Authorize, resolve and briefly cache one stream before a speaker uses it.

        `youtube_video` = the picture only (no sound) for a browser, up to `max_height`."""
        if source == "zing":
            target = self.require_public_zing_result(target)
        elif source in {"youtube", "youtube_video"}:
            normalized = normalize_target(target)
            if normalized.get("kind") != "video" or not normalized.get("id"):
                raise ValueError("youtube_audio_requires_video")
            target = normalized["id"] if source == "youtube" else youtube_video_target(normalized["id"], max_height)
        elif source in {"facebook", "facebook_video"}:
            video_id = normalize_facebook_target(target)
            target = video_id if source == "facebook" else facebook_video_target(video_id, max_height)
        else:
            raise ValueError("unsupported_stream_source")
        return target, self._resolve_stream(source, target)

    def _resolve_stream(self, source, target):
        """Resolve and briefly cache one already validated audio stream."""
        key = (source, target)
        with self.stream_lock:
            cached = self.stream_cache.get(key)
            if cached and cached[0] >= time.monotonic():
                return dict(cached[1])
        # Hai nhánh Facebook PHẢI đứng trước cái `else` bên dưới: `else` là nhánh mặc
        # định rơi về Zing, nên thiếu chúng thì đích Facebook sẽ bị đem đi giải bằng
        # bộ giải Zing và hỏng ở một chỗ chẳng liên quan gì.
        if source == "youtube":
            resolved = resolve_youtube_audio(target)
        elif source == "youtube_video":
            resolved = resolve_youtube_video(target)
        elif source == "facebook":
            resolved = resolve_facebook_audio(target)
        elif source == "facebook_video":
            resolved = resolve_facebook_video(target)
        else:
            resolved = resolve_zing_stream(target)
        with self.stream_lock:
            now = time.monotonic()
            self.stream_cache = {
                cached_key: value
                for cached_key, value in self.stream_cache.items()
                if value[0] >= now
            }
            self.stream_cache[key] = (now + stream_cache_seconds(resolved.get("url")), dict(resolved))
            self.stream_cache = gioi_han.cat_bo_nho_dem(self.stream_cache, het_han=lambda gia_tri: gia_tri[0])
        return dict(resolved)

    def forget_stream(self, source, target):
        with self.stream_lock:
            self.stream_cache.pop((source, target), None)

    def resolve_stream(self, source, target):
        """Return the prepared stream, resolving again after cache expiry."""
        return self._resolve_stream(source, validate_stream_target(source, target))


class PlayerHandler(BaseHTTPRequestHandler):
    server: PlayerServer

    def do_GET(self):
        request_url = urlsplit(self.path)
        path = request_url.path
        if path == "/api/health":
            self.send_json(200, {"status": "ok"})
            return
        if path == "/api/history":
            self.send_json(200, {"items": self.server.load_history()})
            return
        if path == "/api/player":
            self.send_json(200, self.server.get_player())
            return
        if path == "/api/config":
            self.send_json(
                200,
                {
                    "app_title": self.server.app_title,
                    "max_history": self.server.max_history,
                    "sources": ["youtube", "zing", "facebook"],
                },
            )
            return
        if path.startswith("/api/stream/"):
            self.proxy_stream(path.removeprefix("/api/stream/"))
            return
        if path.startswith("/api/integration/") and not self.authorize_integration():
            return
        if path == "/api/integration/health":
            self.send_json(
                200,
                {
                    "success": True,
                    "status": "ok",
                    "api_version": API_VERSION,
                    "app_version": APP_VERSION,
                    "capabilities": [
                        "history",
                        "play",
                        "playlists",
                        "search",
                        "session",
                        "sessions",
                        "status",
                        "stop",
                        "youtube_stream",
                        "zing_stream",
                    ],
                    "sources": ["youtube", "zing", "facebook"],
                    "playback_sources": ["youtube", "zing", "facebook", "http"],
                },
            )
            return
        if path == "/api/integration/search":
            query_values = parse_qs(request_url.query)
            query = str(query_values.get("q", [""])[0]).strip()
            source = str(query_values.get("source", ["youtube"])[0]).strip().lower()
            try:
                limit = int(query_values.get("limit", ["20"])[0])
                if not 1 <= len(query) <= 2048 or not 1 <= limit <= 30:
                    raise ValueError
                items = self.server.search(source, query, limit)
            except ValueError as error:
                error_code = (
                    "invalid_search_source"
                    if str(error) == "invalid_search_source"
                    else "invalid_search_query"
                )
                self.send_json(400, {"error": error_code})
                return
            except SearchUnavailableError:
                self.send_json(502, {"error": "search_unavailable"})
                return
            self.send_json(
                200,
                {
                    "success": True,
                    "source": source,
                    "items": items,
                    "total": len(items),
                },
            )
            return
        if path == "/api/integration/status":
            session, sessions = self.server.get_sessions()
            self.send_json(
                200,
                {
                    "success": True,
                    "api_version": API_VERSION,
                    "app_version": APP_VERSION,
                    "state": session["state"],
                    "item": session["item"],
                    "session": session,
                    "sessions": sessions,
                    "history_count": len(self.server.load_history()),
                },
            )
            return
        if path == "/api/integration/playlists":
            self.send_json(200, {"success": True, **self.server.playlist_action({"action": "list"})})
            return
        if path == "/api/integration/history":
            items = self.server.load_history()
            self.send_json(200, {"success": True, "items": items, "total": len(items)})
            return
        if path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            self.send_file(STATIC_DIR / filename, content_type)
            return
        self.send_json(404, {"error": "not_found"})

    def do_HEAD(self):
        """Answer DLNA renderers that probe the stream with HEAD before GET."""
        path = urlsplit(self.path).path
        if not path.startswith("/api/stream/"):
            self.send_head_only(404)
            return
        self.head_stream(path.removeprefix("/api/stream/"))

    def send_head_only(self, status, headers=None):
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        if not headers or "Content-Length" not in headers:
            self.send_header("Content-Length", "0")
        self.end_headers()

    def head_stream(self, token):
        """Return stream headers (type, size, ranges) without transferring audio."""
        if not token or len(token) > 4096:
            self.send_head_only(403)
            return
        try:
            source, target = verify_stream_token(token, self.server.integration_token)
            resolved = self.server.resolve_stream(source, target)
        except InvalidStreamTokenError:
            self.send_head_only(403)
            return
        except (StreamUnavailableError, ValueError, OSError):
            self.send_head_only(502)
            return
        content_type = resolved.get("content_type", "audio/mpeg")
        total = None
        try:
            headers = {
                **resolved["headers"],
                "Accept-Encoding": "identity",
                "Range": "bytes=0-0",
            }
            with urlopen(Request(resolved["url"], headers=headers), timeout=15) as up:
                content_type = up.headers.get("Content-Type", content_type)
                content_range = up.headers.get("Content-Range", "")
                if "/" in content_range:
                    tail = content_range.rsplit("/", 1)[-1].strip()
                    if tail.isdigit():
                        total = int(tail)
        except (OSError, ValueError):
            pass
        head_headers = {
            "Content-Type": content_type,
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        }
        if total is not None:
            head_headers["Content-Length"] = str(total)
        self.send_head_only(200, head_headers)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/integration/") and not self.authorize_integration():
            return
        if path == "/api/integration/stop":
            try:
                expected_revision = None
                session_id = None
                if int(self.headers.get("Content-Length", "0")):
                    payload = self.read_json_body(maximum=256)
                    expected_revision = payload.get("expected_revision")
                    session_id = payload.get("session_id") or None
                    if expected_revision is not None and (
                        isinstance(expected_revision, bool)
                        or not isinstance(expected_revision, int)
                        or expected_revision < 0
                    ):
                        raise ValueError("invalid_session_revision")
                    if expected_revision is None and session_id is None:
                        raise ValueError("invalid_session_revision")
                result = self.server.stop(expected_revision, session_id)
            except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
                self.send_json(400, {"error": "invalid_session_revision"})
                return
            session = result["session"]
            self.send_json(
                200,
                {
                    "success": True,
                    "stopped": result["stopped"],
                    "state": session["state"],
                    "session": session,
                },
            )
            return
        if path == "/api/integration/session/outputs":
            try:
                payload = self.read_json_body(maximum=4096)
                result = self.server.set_session_outputs(
                    payload.get("session_id"), payload.get("output_entity_ids")
                )
            except ValueError as error:
                error_code = str(error)
                if error_code not in {"invalid_session_id", "invalid_output_entity_ids"}:
                    error_code = "invalid_request"
                self.send_json(400, {"error": error_code})
                return
            except (AttributeError, json.JSONDecodeError, UnicodeDecodeError):
                self.send_json(400, {"error": "invalid_request"})
                return
            self.send_json(200, {"success": True, **result})
            return
        if path == "/api/integration/session":
            try:
                payload = self.read_json_body(maximum=8192)
                source = str(payload.get("source") or "").lower()
                session = self.server.record_session(
                    source,
                    payload.get("target"),
                    output_entity_ids=payload.get("output_entity_ids"),
                    media_content_type=payload.get("media_content_type") or "",
                    volume_level=payload.get("volume_level"),
                    session_id=payload.get("session_id") or None,
                    controller=payload.get("controller") or "",
                    auto_advance=payload.get("auto_advance") is not False,
                    playlist_id=payload.get("playlist_id") or None,
                )
            except ValueError as error:
                error_code = str(error)
                if error_code == "playlist_not_found":
                    self.send_json(404, {"error": error_code})
                    return
                if error_code == "unverified_zing_target":
                    self.send_json(403, {"error": error_code})
                    return
                if error_code not in {
                    "invalid_http_audio_target",
                    "invalid_output_entity_ids",
                    "invalid_session_id",
                    "invalid_volume_level",
                    "invalid_youtube_target",
                    "unsupported_session_source",
                }:
                    error_code = "invalid_request"
                self.send_json(400, {"error": error_code})
                return
            except (AttributeError, json.JSONDecodeError, UnicodeDecodeError):
                self.send_json(400, {"error": "invalid_request"})
                return
            self.send_json(200, {"success": True, "session": session})
            return
        if path == "/api/integration/playlists":
            try:
                # A share code of a 500-song playlist is well under 300 kB.
                result = self.server.playlist_action(self.read_json_body(maximum=400_000))
            except (SearchUnavailableError, StreamUnavailableError):
                # Reading the playlist from YouTube/Zing failed: wrong link, private, or the source is down.
                self.send_json(502, {"error": "playlist_unavailable"})
                return
            except ValueError as error:
                self.send_json(400, {"error": str(error) if isinstance(error, PlaylistError) else "invalid_request"})
                return
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.send_json(400, {"error": "invalid_request"})
                return
            self.send_json(200, {"success": True, **result})
            return
        if path == "/api/integration/stream":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 4096:
                    raise ValueError("invalid_request")
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError("invalid_request")
                source = payload.get("source")
                if source not in {"zing", "youtube", "youtube_video", "facebook", "facebook_video"}:
                    raise ValueError("unsupported_stream_source")
                # youtube_video: the picture only, for the card when YouTube refuses the embed.
                heights = [payload.get("max_height") or 720] if source == "youtube_video" else []
                target, resolved = self.server.prepare_stream(
                    source, payload.get("target"), *heights
                )
                stream_url = self.server.create_stream_url(
                    source, target, hint=payload.get("public_base_url")
                )
                # Lúc dựng luồng yt-dlp đã đo được thời lượng thật: ghi vào phiên
                # đang phát đúng luồng ấy để thẻ có `tong` mà vẽ thanh tua.
                # (NV203: bài Facebook từ playlist lưu sẵn / action với target
                # trần thường duration=0 ở metadata.)
                try:
                    self.server.playback_session.note_stream_duration(
                        source, target, resolved.get("duration")
                    )
                except Exception as error:
                    # Ghi thời lượng là phụ: luồng vẫn phải chạy dù bước này lỗi.
                    self.log_message("note_stream_duration failed: %r", error)
            except StreamUnavailableError:
                self.send_json(502, {"error": "stream_unavailable"})
                return
            except ValueError as error:
                error_code = str(error)
                if error_code == "public_base_url_required":
                    self.send_json(409, {"error": error_code})
                    return
                if error_code == "unverified_zing_target":
                    self.send_json(403, {"error": error_code})
                    return
                if error_code not in {
                    "invalid_request",
                    "invalid_youtube_target",
                    "invalid_zing_target",
                    "unsupported_stream_source",
                    "youtube_audio_requires_video",
                }:
                    error_code = "invalid_request"
                self.send_json(400, {"error": error_code})
                return
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.send_json(400, {"error": "invalid_request"})
                return
            self.send_json(
                200,
                {
                    "success": True,
                    "source": source,
                    "stream_url": stream_url,
                    "media_content_type": resolved.get("content_type", "audio/mpeg"),
                    "expires_in": 3600,
                    # Thời lượng yt-dlp đo được lúc dựng luồng (số đo thật);
                    # vắng khi không đo được — bên nhận giữ "chưa biết".
                    **(
                        {"duration": int(resolved["duration"])}
                        if isinstance(resolved.get("duration"), (int, float))
                        and resolved["duration"] > 0
                        else {}
                    ),
                    # Có từ 0.9.10, chỉ nguồn youtube: nhận Cast chỉ biết mã video.
                    **{
                        khoa: resolved[khoa]
                        for khoa in ("title", "artist", "thumbnail")
                        if resolved.get(khoa)
                    },
                    # direct_url is bound to the home's Internet address: a browser at
                    # home plays it without going through the add-on; failing that it is
                    # away from home and the signed stream_url costs the home's upload.
                    **(
                        {
                            "height": resolved.get("height"),
                            "bitrate_kbps": resolved.get("bitrate_kbps"),
                            "direct_url": resolved.get("url"),
                        }
                        if source == "youtube_video"
                        else {}
                    ),
                },
            )
            return
        if path not in {"/api/history", "/api/integration/play"}:
            self.send_json(404, {"error": "not_found"})
            return
        try:
            payload = self.read_json_body(maximum=4096)
            raw_target = payload.get("target")
            target = normalize_target(raw_target)
        except ValueError as error:
            error_code = str(error)
            if error_code not in {"invalid_request", "invalid_youtube_target"}:
                error_code = "invalid_request"
            self.send_json(400, {"error": error_code})
            return
        except (AttributeError, json.JSONDecodeError, UnicodeDecodeError):
            self.send_json(400, {"error": "invalid_request"})
            return

        session = self.server.play(target, raw_target=raw_target)
        if path == "/api/integration/play":
            self.send_json(
                200,
                {
                    "success": True,
                    "item": session["item"],
                    "session_revision": session["revision"],
                },
            )
        else:
            self.send_json(201, session["item"])

    def do_DELETE(self):
        if urlsplit(self.path).path != "/api/history":
            self.send_json(404, {"error": "not_found"})
            return
        self.server.clear_history()
        self.send_json(200, {"items": []})

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_bytes(status, body, "application/json; charset=utf-8")

    def read_request_body(self, *, maximum):
        """Read a request body sent either with Content-Length or chunked.

        Home Assistant Ingress re-streams POST bodies with
        ``Transfer-Encoding: chunked`` and no Content-Length, so relying on
        Content-Length alone drops the body for every request from the panel.
        """
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            return self._read_chunked_body(maximum)
        length = int(self.headers.get("Content-Length", "0"))
        if length < 1 or length > maximum:
            raise ValueError("invalid_request")
        return self.rfile.read(length)

    def _read_chunked_body(self, maximum):
        body = bytearray()
        while True:
            size_line = self.rfile.readline(72)
            if not size_line:
                raise ValueError("invalid_request")
            try:
                size = int(size_line.split(b";", 1)[0].strip(), 16)
            except ValueError as error:
                raise ValueError("invalid_request") from error
            if size == 0:
                while self.rfile.readline(72).strip():
                    pass
                break
            if len(body) + size > maximum:
                raise ValueError("invalid_request")
            body.extend(self.rfile.read(size))
            self.rfile.read(2)  # trailing CRLF after each chunk
        if not body:
            raise ValueError("invalid_request")
        return bytes(body)

    def read_json_body(self, *, maximum):
        payload = json.loads(self.read_request_body(maximum=maximum))
        if not isinstance(payload, dict):
            raise ValueError("invalid_request")
        return payload

    def proxy_stream(self, token):
        """Resolve and relay a signed public audio request to a speaker."""
        if not token or len(token) > 4096:
            self.send_json(403, {"error": "invalid_stream_token"})
            return
        response_started = False
        try:
            source, target = verify_stream_token(token, self.server.integration_token)
            range_header = self.headers.get("Range")
            if range_header and not re.fullmatch(r"bytes=\d*-\d*", range_header):
                self.send_json(400, {"error": "invalid_range"})
                return
            # "bytes=-500" (the LAST 500 bytes) cannot be turned into chunks without
            # knowing the size first, and players hardly ever send it: leave it whole.
            asked = re.fullmatch(r"bytes=(\d+)-(\d*)", range_header or "bytes=0-")
            start = int(asked.group(1)) if asked else 0
            asked_end = int(asked.group(2)) if asked and asked.group(2) else None
            first_end = None if not asked else start + STREAM_CHUNK - 1
            if asked_end is not None:
                first_end = asked_end if first_end is None else min(first_end, asked_end)
            response, resolved = self.open_upstream(source, target, start, first_end)
            total = stream_total_size(response)
            end = asked_end if asked_end is not None else (total - 1 if total else None)
            try:
                self.send_response(206 if (range_header and total) else 200)
                self.send_header(
                    "Content-Type",
                    response.headers.get(
                        "Content-Type", resolved.get("content_type", "audio/mpeg")
                    ),
                )
                self.send_header("Accept-Ranges", "bytes")
                if end is not None:
                    self.send_header("Content-Length", str(end - start + 1))
                if range_header and total:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.send_header("Cache-Control", "private, no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
            except (BrokenPipeError, ConnectionResetError, OSError):
                response.close()
                return
            response_started = True

            at = start
            if end is None:
                # Khong biet tong co (end is None) thi KHONG noi (khong biet diem ket thuc dung)
                try:
                    with response:
                        while piece := response.read(64 * 1024):
                            try:
                                self.wfile.write(piece)
                            except (BrokenPipeError, ConnectionResetError, OSError):
                                return
                            at += len(piece)
                except (StreamUnavailableError, OSError) as error:
                    self.log_message(
                        "ERROR proxy_stream: luong_that_bai offset=%d nguon=%s: %s",
                        at, source, type(error).__name__,
                    )
                return

            current_response = response
            so_lan_noi_lai = 0
            consecutive_retries = 0
            loi_hien_tai = None

            while at <= end:
                if current_response is not None:
                    read_error = None
                    speaker_closed = False
                    at_dau_khuc = at
                    try:
                        with current_response:
                            while at <= end:
                                try:
                                    piece = current_response.read(64 * 1024)
                                except (StreamUnavailableError, OSError) as error:
                                    read_error = error
                                    break
                                if not piece:
                                    break
                                try:
                                    self.wfile.write(piece)
                                except (BrokenPipeError, ConnectionResetError, OSError):
                                    speaker_closed = True
                                    break
                                at += len(piece)
                                consecutive_retries = 0
                    except (StreamUnavailableError, OSError) as error:
                        read_error = error
                    finally:
                        current_response = None

                    if speaker_closed:
                        # Loa da dong: dung NGAY, KHONG noi lai
                        return

                    if at > end:
                        break

                    if read_error is None and at == at_dau_khuc:
                        # Khuc hop le nhung khong co byte nao: khong tien duoc thi la that bai, khong mo lai mai
                        read_error = ValueError("khuc_rong")

                    if read_error is not None:
                        loi_hien_tai = read_error
                    else:
                        loi_hien_tai = None

                # Can response moi tai offset `at`:
                if loi_hien_tai is None:
                    try:
                        resp, resolved = self.open_upstream(
                            source, target, at, min(at + STREAM_CHUNK - 1, end)
                        )
                        hop_le, ly_do = _kiem_tra_ban_noi(resp, at, total)
                        if hop_le:
                            current_response = resp
                            continue
                        resp.close()
                        loi_hien_tai = ValueError(ly_do or "ban_noi_sai")
                    except (StreamUnavailableError, OSError) as error:
                        loi_hien_tai = error

                # Thu lai / noi lai khi co loi nguon hoac ban noi sai
                while consecutive_retries < MAX_STREAM_RETRIES:
                    consecutive_retries += 1
                    loai_loi = (
                        type(loi_hien_tai).__name__
                        if isinstance(loi_hien_tai, Exception)
                        else str(loi_hien_tai)
                    )
                    self.log_message(
                        "WARNING proxy_stream: luong_dut_noi_lai offset=%d lan=%d loi=%s nguon=%s",
                        at, consecutive_retries, loai_loi, source,
                    )
                    time.sleep(STREAM_RETRY_DELAYS[consecutive_retries - 1])
                    try:
                        resp, resolved = self.open_upstream(
                            source, target, at, min(at + STREAM_CHUNK - 1, end)
                        )
                    except (StreamUnavailableError, OSError) as error:
                        loi_hien_tai = error
                        continue

                    hop_le, ly_do = _kiem_tra_ban_noi(resp, at, total)
                    if not hop_le:
                        resp.close()
                        loi_hien_tai = ValueError(ly_do or "ban_noi_sai")
                        continue

                    current_response = resp
                    so_lan_noi_lai += 1
                    loi_hien_tai = None
                    break

                if current_response is None:
                    # Qua 5 lan thu: ngat luong
                    self.log_message(
                        "ERROR proxy_stream: luong_that_bai offset=%d nguon=%s: da thu %d lan",
                        at, source, MAX_STREAM_RETRIES,
                    )
                    break

            if at > end and so_lan_noi_lai > 0:
                self.log_message(
                    "INFO proxy_stream: luong_hoan_tat so_byte=%d so_lan_noi_lai=%d nguon=%s",
                    at - start, so_lan_noi_lai, source,
                )

        except InvalidStreamTokenError:
            self.send_json(403, {"error": "invalid_stream_token"})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (StreamUnavailableError, OSError) as error:
            if not response_started:
                self.send_json(502, {"error": "stream_unavailable"})
            else:
                self.log_message(
                    "ERROR proxy_stream: luong_that_bai offset=%d nguon=%s: %s",
                    at if "at" in locals() else 0,
                    source if "source" in locals() else "unknown",
                    type(error).__name__,
                )

    def open_upstream(self, source, target, tu, den):
        """Open one BOUNDED chunk of the audio upstream.

        Google throttles every OPEN-ENDED request down to listening speed and only
        serves at full rate when asked for a chunk with a start and an end. Measured
        on the server 21/09/2026 against an 82 MB track, at the same moment:

            no Range, or "bytes=0-"      ->  0.033 MB/s
            chunks of "bytes=a-b", 4 MB  ->  15 MB/s      (~450x faster)

        A short track hides this (the whole file is smaller than one chunk), which is
        what made the first fix look finished.

        A cached URL YouTube already refused is resolved once more (URLs are reused
        for hours, see stream_cache_seconds).
        """
        for attempt in (1, 2):
            resolved = self.server.resolve_stream(source, target)
            headers = {**resolved["headers"], "Accept-Encoding": "identity",
                       "Range": f"bytes={tu}-{den}" if den is not None else f"bytes={tu}-"}
            try:
                response = urlopen(Request(resolved["url"], headers=headers), timeout=30)
            except HTTPError as error:
                if attempt == 2 or error.code not in {403, 404, 410}:
                    raise
                self.server.forget_stream(source, target)
                continue
            return response, resolved

    def authorize_integration(self):
        token = self.server.integration_token
        if not token:
            self.send_json(503, {"error": "integration_not_configured"})
            return False
        provided = self.headers.get("Authorization", "")
        if not hmac.compare_digest(provided, f"Bearer {token}"):
            self.send_json(401, {"error": "invalid_auth"})
            return False
        # Loi goi nay da xac thuc va den tu LAN: dia chi no cham tay duoc chinh
        # la dia chi loa dung duoc.
        try:
            local = self.connection.getsockname()
        except OSError:
            local = None
        if local and len(local) >= 2:
            self.server.note_reachable_address(local[0], local[1])
        return True

    def send_file(self, path, content_type):
        try:
            body = path.read_bytes()
        except OSError:
            self.send_json(500, {"error": "asset_unavailable"})
            return
        self.send_bytes(200, body, content_type)

    def send_bytes(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-src https://www.youtube-nocookie.com; "
            "connect-src 'self'; img-src 'self' data:; style-src 'self'; "
            "script-src 'self'",
        )
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, message, *args):
        print(f"{self.address_string()} - {message % args}", flush=True)


def create_server(
    *,
    host,
    port,
    data_dir,
    app_title,
    max_history,
    integration_token="",
    public_base_url="",
):
    return PlayerServer(
        (host, port),
        PlayerHandler,
        data_dir=data_dir,
        app_title=app_title,
        max_history=max_history,
        integration_token=integration_token,
        public_base_url=public_base_url,
    )


def read_options(data_dir):
    path = Path(data_dir) / "options.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def bounded_integer(value, default, minimum, maximum):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if minimum <= parsed <= maximum else default


def resolve_integration_token(data_dir, configured_token):
    token = str(configured_token or "").strip()
    if token:
        return token

    data_path = Path(data_dir)
    token_path = data_path / "integration_token"
    try:
        stored_token = token_path.read_text(encoding="utf-8").strip()
    except OSError:
        stored_token = ""
    if stored_token:
        return stored_token

    data_path.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    temporary_path = token_path.with_suffix(".tmp")
    temporary_path.write_text(token, encoding="utf-8")
    temporary_path.chmod(0o600)
    temporary_path.replace(token_path)
    return token


def main():
    data_dir = Path(os.environ.get("DATA_DIR", "/data"))
    options = read_options(data_dir)
    host = os.environ.get("HOST", "0.0.0.0")
    port = bounded_integer(os.environ.get("PORT"), 8099, 1, 65535)
    app_title = os.environ.get("APP_TITLE") or options.get(
        "app_title", "TriTue YouTube Player"
    )
    max_history = bounded_integer(
        os.environ.get("MAX_HISTORY", options.get("max_history")), 20, 1, 100
    )
    gioi_han.dat_so_cho(bounded_integer(
        os.environ.get("YT_TRICH_XUAT_DONG_THOI", options.get("max_extract")), gioi_han.TRICH_XUAT_DONG_THOI, 1, 8))
    integration_token = resolve_integration_token(
        data_dir,
        os.environ.get("INTEGRATION_TOKEN") or options.get("integration_token", ""),
    )
    public_base_url = os.environ.get("PUBLIC_BASE_URL") or options.get(
        "public_base_url", ""
    )
    server = create_server(
        host=host,
        port=port,
        data_dir=data_dir,
        app_title=str(app_title),
        max_history=max_history,
        integration_token=str(integration_token),
        public_base_url=str(public_base_url),
    )

    def request_shutdown(_signal_number, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)
    print(f"TriTue YouTube Player listening on {host}:{port}", flush=True)
    print(
        "Integration API token (security credential, not a license key): "
        f"{integration_token}",
        flush=True,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
