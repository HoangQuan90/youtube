# TriTue YouTube Player Integration

Custom integration clean-room kết nối Home Assistant với TriTue YouTube Player
`0.5.0` trở lên, chạy dưới dạng Home Assistant App hoặc Docker độc lập.

## Cài thủ công để kiểm thử

1. Sao chép thư mục
   `custom_components/tritue_youtube_player` vào
   `/config/custom_components/tritue_youtube_player` của Home Assistant.
2. Khởi động lại Home Assistant.
3. Vào **Settings → Devices & services → Add integration** và tìm
   **TriTue YouTube Player**.
4. Nhập URL và token bảo mật hiển thị trong log khởi động của player.

## Cài qua HACS

Repository `TriTue2011/youtube` là public và có thể thêm trực tiếp vào HACS:

1. Trong HACS, mở **Custom repositories**.
2. Thêm `https://github.com/TriTue2011/youtube` với loại **Integration**.
3. Tải **TriTue YouTube Player**, rồi khởi động lại Home Assistant.
4. Thêm integration trong **Settings → Devices & services**.

Khi repository còn private, dùng cách cài thủ công phía trên. CI luôn chạy
Hassfest; HACS validation sẽ tự được bật khi repository trở thành public.

URL mặc định `http://b5248dd0-youtube-player:8099` dành cho app được cài từ
`https://github.com/TriTue2011/youtube`. Nếu cài app local, dùng
`http://local-youtube-player:8099`. Nếu chạy Docker, dùng
`http://<IP-máy-Docker>:8099`.

## Sử dụng

Integration tạo một entity `media_player`, một sensor đếm lịch sử, action phát
nhiều loa và card Lovelace. Mở
**Settings → Devices & services → TriTue YouTube Player → Configure** để chọn
loa/màn hình `media_player` mặc định. Google Cast dùng trực tiếp ứng dụng
YouTube Cast chính thức; entity thuộc integration khác sẽ nhận URL YouTube và
chỉ phát được nếu entity đó hỗ trợ URL này.

Entity hỗ trợ **Browse media** và **Search media**. Tìm kiếm trả danh sách bài
hát từ YouTube Music để chọn và phát lên thiết bị mặc định, không cần YouTube
Data API key. Có thể gửi video, Shorts, playlist hoặc video ID bằng action chuẩn:

```yaml
action: media_player.play_media
target:
  entity_id: media_player.tritue_youtube_player_player
data:
  media_content_id: "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
  media_content_type: video
```

Dùng action `media_player.media_stop` để dừng cả trang web player và thiết bị
đích. Nếu không chọn thiết bị mặc định, integration giữ hành vi cũ và chỉ điều
khiển trang web player đang mở qua Ingress hoặc `IP:8099`.

Đối với Google Cast, playlist phải là URL `watch` có cả video bắt đầu và ID
playlist, ví dụ `https://www.youtube.com/watch?v=VIDEO_ID&list=PLAYLIST_ID`.
Ứng dụng YouTube chính thức có thể hiển thị quảng cáo như bình thường.

## Mỗi loa một bài, tự chuyển bài, Assist

- **Phiên theo nhóm loa.** Mỗi lần phát ra các loa đã chọn tạo một phiên; một
  loa chỉ thuộc một phiên, nên phát bài khác ra loa đó thì nó rời phiên cũ. Nhờ
  vậy vừa phát chung một bài cho nhiều loa, vừa phát mỗi loa một bài.
- **Tự chuyển bài phía Home Assistant.** Loa hết bài thì tích hợp tự phát bài
  kế của phiên ra đúng các loa đó — không cần mở card hay trình duyệt. Tạm dừng
  hoặc dừng giữa bài không làm chuyển bài.
- **Action:** `tritue_youtube_player.play_on_players` (thêm `session_id`,
  `join`), `skip` (`step: 1` bài kế, `-1` bài trước), `stop_session`,
  `remove_players`.
- **Assist (trợ lý dùng LLM).** Vào **Cài đặt → Trợ lý giọng nói**, mở trợ lý
  dùng LLM (OpenAI, Google, Ollama, OpenAI tương thích…) → tuỳ chọn → tích
  **TriTue Music** cạnh **Assist**. Rồi nói hoặc gõ "mở bài trót tin vào lời
  hứa": trợ lý hiện tối đa 10 bài để chọn, hỏi loa (một, nhiều hay tất cả) rồi
  phát; "bài kế ở bếp", "dừng loa phòng khách", "đang phát gì" cũng được.

### Next, thanh tua và vào lại thẻ

- **Next / Previous / tự chuyển bài** bền: bấm liên tiếp hoặc cách nhau đều tiến đúng từng bài; loa về `idle` thoáng qua ngay sau lệnh phát của tích hợp (chuyển bài) không bị coi là Stop.
- **Thanh tua** nằm dưới hàng nút và luôn hiện khi đang phát. Loa không báo vị trí thì thẻ ước giây bằng đồng hồ; loa có SEEK tua được, loa không có SEEK thì thẻ báo rõ lý do.
- **Vào lại thẻ** thì thẻ chọn lại đúng loa đã dùng lần cuối (nhiều bài trên nhiều loa: loa cuối cùng thoát app), hiện bài đang phát và giây ước. Thông tin này lưu trong trình duyệt của bạn (localStorage), không gửi đi đâu.

### Loa tự dừng giữa bài

Bài không có thời lượng (nguồn không khai): loa về `idle` thì luôn sang bài kế (hết bài kế hoặc Stop trong Home Assistant thì dừng hẳn); tích hợp không phân biệt được hết bài với luồng cắt nên không phát lại bài.

Nếu loa tự về `idle` giữa bài mà không ai ra lệnh trong Home Assistant (luồng bị ngắt, thiết bị trục trặc), tích hợp giữ nhạc chạy: loa tua được thì phát tiếp đúng chỗ, loa không tua được (không có SEEK) thì sang bài kế. Stop bấm trong Home Assistant (hoặc do automation) luôn được tôn trọng ngay. Nút Stop trên chính loa/remote không phân biệt được với luồng bị cắt, nên chỉ được cứu MỘT lần: bấm lần nữa trong 90 giây là dừng thật. Mỗi lần xảy ra có một dòng cảnh báo trong log Home Assistant (`went idle early`).

## Tham chiếu action (8 action)

Tất cả action thuộc domain `tritue_youtube_player`, gọi được từ automation,
script và Developer Tools → Actions. `entry_id` là ID của bản cài integration —
trong UI chọn từ danh sách thả xuống, không cần gõ tay.

### Lấy mã playlist / mã video ở đâu

- **playlist_code** (đúng 12 ký tự): nhấn nút **«Chép mã playlist (12 ký tự,
  dùng cho automation)»** (biểu tượng `mdi:code-tags`) ở mỗi dòng playlist trên
  thẻ `tritue-youtube-player-card`, hoặc nút ⧉ trong web app. Đây là mã nội bộ
  của thư viện, KHÔNG phải mã video YouTube (YouTube chỉ 11 ký tự) — gõ mã
  video vào đây sẽ bị từ chối. Nút **«Chia sẻ cho nhà khác (mã TTPL1)»** cạnh
  bên xuất mã chia sẻ `TTPL1.…` (toàn bộ playlist nén + base64, rất dài) để gửi
  cho nhà khác. Mã này cũng dùng được làm `playlist_code` và Assist `phat_playlist`:
  lần đầu playlist được NHẬP vào kho (như dán mã vào ô Playlist của thẻ), các lần
  sau dùng lại bản đã nhập nên chạy automation lặp không đẻ bản trùng. Mã 12 ký
  tự ngắn và rõ ràng hơn, nên dùng nó trong automation nếu playlist đã có trong kho.
- **queue_code** (không bắt buộc): mã 12 ký tự của hàng đợi DUY NHẤT cho cả nhà, chép từ nút
  «Chép mã hàng đợi» trên thẻ (dạng `queue_code: abcdef012345`). Bỏ trống = dùng luôn hàng đợi
  duy nhất đó. Khoá cũ (`media_player.loa_phong_khach`, `device:…`) vẫn được nhận và đều trỏ về
  cùng một hàng đợi nên automation cũ không phải sửa. Loa PHÁT chọn riêng ở `entity_id`.
- **target**: mã video YouTube 11 ký tự (phần `v=` trong URL), URL video đầy
  đủ, hoặc URL bài Zing lấy từ kết quả tìm kiếm của card/web app. Trên thẻ có
  nút chép mã/URL của video đang phát; web app có nút "⧉ Chép mã đang phát"
  và nút ⧉ ở từng mục lịch sử. Khi clipboard API bị chặn (app HA trên điện
  thoại hay gặp), cả hai đều mở `window.prompt` để copy tay.

### 1. play_on_players — phát một bài lên loa

| Tham số | Bắt buộc | Mô tả |
|---|---|---|
| `entry_id` | Có | ID bản cài integration |
| `source` | Có | `youtube`, `zing`, `facebook` hoặc `http` |
| `target` | Có | mã video/URL (xem cách lấy ở trên) |
| `entity_id` | Có | một hoặc nhiều `media_player` |
| `volume_level` | Không | 0–1, ví dụ `0.35` |
| `mode` | Không | danh sách chọn: `audio` (chỉ âm thanh, kể cả trên TV) hoặc `video` (để TV/hộp mở ứng dụng YouTube gốc). Không có mức 360p…1080p: chất lượng hình do ứng dụng trên thiết bị tự chọn. Chỉ áp dụng nguồn `youtube`; với `zing`/`facebook`/`http` thì bị bỏ qua |
| `session_id` | Không | ID phiên muốn nối vào |
| `join` | Không | `true` = cho loa vào phiên đang phát (mặc định `false`) |
| `playlist_id` | Không | tham số nâng cao, để trống khi dùng thông thường |

```yaml
action: tritue_youtube_player.play_on_players
data:
  entry_id: 01J00000000000000000000000
  source: youtube
  target: dQw4w9WgXcQ
  entity_id:
    - media_player.phong_khach
  volume_level: 0.35
  mode: video
```

Ví dụ HTTP audio trực tiếp:

```yaml
action: tritue_youtube_player.play_on_players
data:
  entry_id: 01J00000000000000000000000
  source: http
  target: https://audio.example/music/song.flac
  media_content_type: audio/flac
  entity_id:
    - media_player.phong_khach
```

### 2. play_playlist — phát playlist trong thư viện

| Tham số | Bắt buộc | Mô tả |
|---|---|---|
| `entry_id` | Có | ID bản cài integration |
| `playlist_code` | Có | mã thư viện 12 ký tự (chép từ thẻ) hoặc mã chia sẻ `TTPL1.…` (nhập vào kho một lần) |
| `entity_id` | Có | một hoặc nhiều `media_player` |
| `volume_level` | Không | 0–1 |
| `mode` | Không | như `play_on_players` |
| `shuffle` | Không | boolean (`true`/`false`); bỏ trống thì dùng tuỳ chọn tích hợp **Phát playlist ngẫu nhiên mặc định** (mặc định `false`). Khi `true`, bài đầu cũng chọn ngẫu nhiên và không lặp tới khi hết |

```yaml
action: tritue_youtube_player.play_playlist
data:
  entry_id: 01J00000000000000000000000
  playlist_code: abcdef012345
  entity_id:
    - media_player.phong_bep
  mode: audio
  shuffle: true
```

### 3. play_queue — phát hàng đợi đã lưu

| Tham số | Bắt buộc | Mô tả |
|---|---|---|
| `entry_id` | Có | ID bản cài integration |
| `queue_code` | Không | bỏ trống = hàng đợi duy nhất của nhà; mã 12 ký tự chép từ thẻ, hoặc khoá cũ `media_player.x` / `device:…` (tương thích, cùng trỏ một hàng đợi) |
| `entity_id` | Có | một hoặc nhiều `media_player` — loa PHÁT, chọn riêng, không ảnh hưởng hàng đợi |
| `volume_level` | Không | 0–1 |
| `mode` | Không | như `play_on_players` |
| `shuffle` | Không | boolean (`true`/`false`); bỏ trống thì dùng tuỳ chọn tích hợp **Phát playlist ngẫu nhiên mặc định** (mặc định `false`). Khi `true`, bài đầu cũng chọn ngẫu nhiên và không lặp tới khi hết |

**Giới hạn:** nhiều loa phát cùng lúc từ hàng đợi chung dùng chung MỘT con trỏ «bài hiện tại/đã phát» —
hai phiên chuyển bài độc lập trên hai loa sẽ làm nhau nhảy bài. Muốn hai loa phát hai danh sách khác
nhau thì dùng playlist.

```yaml
action: tritue_youtube_player.play_queue
data:
  entry_id: 01J00000000000000000000000
  queue_code: abcdef012345   # bỏ trống cũng được = hàng đợi duy nhất
  entity_id:
    - media_player.loa_phong_khach
  mode: audio
```

### 4. skip — chuyển bài trong phiên

| Tham số | Bắt buộc | Mô tả |
|---|---|---|
| `entry_id` | Có | ID bản cài integration |
| `session_id` | Không | ID phiên; bỏ trống = phiên mới nhất |
| `step` | Không | `1` = bài kế (mặc định), `-1` = bài trước |

```yaml
action: tritue_youtube_player.skip
data:
  entry_id: 01J00000000000000000000000
  step: 1
```

### 5. stop_session — dừng phiên phát

| Tham số | Bắt buộc | Mô tả |
|---|---|---|
| `entry_id` | Có | ID bản cài integration |
| `session_id` | Không | ID phiên; bỏ trống = phiên mới nhất |

```yaml
action: tritue_youtube_player.stop_session
data:
  entry_id: 01J00000000000000000000000
```

### 6. remove_players — gỡ loa khỏi phiên

| Tham số | Bắt buộc | Mô tả |
|---|---|---|
| `entry_id` | Có | ID bản cài integration |
| `entity_id` | Có | một hoặc nhiều `media_player` cần gỡ |

```yaml
action: tritue_youtube_player.remove_players
data:
  entry_id: 01J00000000000000000000000
  entity_id:
    - media_player.loa_cu
```

### 7. list_playlists — liệt kê playlist đã lưu (`SupportsResponse.ONLY`)

Đọc danh sách playlist sẵn có trong thư viện của server mà không gọi YouTube. Trường `code` dùng được ngay cho `play_playlist.playlist_code`.

| Tham số | Bắt buộc | Mô tả |
|---|---|---|
| `entry_id` | Không | ID bản cài integration (tuỳ chọn khi chỉ có 1 server đang nạp) |

Cấu trúc trả về:

```json
{
  "playlists": [
    {
      "code": "abcd1234efgh",
      "name": "Nhạc buổi sáng",
      "count": 24,
      "share_code": "TTPL1...."
    }
  ]
}
```

(`share_code` chỉ có khi playlist có mã chia sẻ.)

```yaml
action: tritue_youtube_player.list_playlists
data:
  entry_id: 01J00000000000000000000000   # tuỳ chọn nếu chỉ có 1 server
response_variable: ket_qua
```

### 8. recent_searching_playlist — danh sách tìm gần nhất (`SupportsResponse.ONLY`)

Trả từ khoá đang tìm và danh sách bài, đúng danh sách mà ⚡ Phát nhanh trong Nguồn phương tiện dùng.

| Tham số | Bắt buộc | Mô tả |
|---|---|---|
| `entry_id` | Không | ID bản cài integration (tuỳ chọn khi chỉ có 1 server đang nạp) |

Cấu trúc trả về:

```yaml
keyword: trót tin
count: 20
items:
  - index: 0
    source: youtube
    target: https://www.youtube.com/watch?v=dQw4w9WgXcQ
    id: dQw4w9WgXcQ
    title: Tên bài
    artist: Tên kênh
    duration: 245
    thumbnail: https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg
```

Ví dụ phát bài đầu rồi chạy tiếp:

```yaml
- action: tritue_youtube_player.recent_searching_playlist
  response_variable: tim
- condition: template
  value_template: "{{ tim.count > 0 }}"
- action: tritue_youtube_player.play_on_players
  data:
    entry_id: 01J00000000000000000000000
    source: "{{ tim['items'][0].source }}"
    target: "{{ tim['items'][0].target }}"
    entity_id:
      - media_player.loa_phong_khach
```

Trong template phải viết `tim['items']`, không viết `tim.items` (Jinja hiểu đó là hàm `items()` của dict).

Chưa tìm gì thì `keyword` rỗng và `items` là `[]`. Phát một bài là các bài sau trong danh sách thành hàng đợi của phiên (tự chuyển bài), trừ khi ở giữa đã có lần tìm khác, ví dụ trên thẻ. Để làm mới danh sách khi có lần tìm mới, đặt trigger theo ô text **Tìm kiếm** của tích hợp.

## Assist — trợ lý giọng nói (9 công cụ)

Bật trợ lý: **Cài đặt → Trợ lý giọng nói** → mở trợ lý dùng LLM (OpenAI,
Google, Ollama hoặc OpenAI tương thích…) → tuỳ chọn → tích **TriTue Music**
cạnh **Assist**. Sau đó nói hoặc gõ như dưới đây.

| # | Công cụ | Nói gì | Ví dụ |
|---|---|---|---|
| 1 | `tim_nhac` — tìm nhạc | Tên bài hoặc ca sĩ | "tìm bài trót tin vào lời hứa" |
| 2 | `danh_sach_loa` — liệt kê loa | Hỏi có loa nào | "có những loa nào" |
| 3 | `phat_nhac` — phát nhạc | Bài + loa (+ chế độ phát) | "phát bài số 2 ra loa phòng khách", "phát video 1080 bài này lên TV" |
| 4 | `dieu_khien_nhac` — điều khiển | 5 lệnh: tạm dừng, tiếp tục, bài kế, bài trước, dừng | "tạm dừng loa bếp", "bài kế ở phòng khách" |
| 5 | `dang_phat` — đang phát gì | Hỏi trạng thái | "đang phát gì" |
| 6 | `tim_playlist` — tìm playlist | Tên playlist | "tìm playlist nhạc lofi" |
| 7 | `phat_playlist` — phát playlist | Playlist + loa | "phát playlist lofi ra loa bếp" |
| 8 | `phat_hang_doi` — phát hàng đợi | Loa | "phát hàng đợi loa phòng khách" |
| 9 | `hang_doi` — quản lý hàng đợi | xem / xóa bài số N / nhảy tới bài N / xóa hết | "xem hàng đợi", "xóa bài số 3", "nhảy tới bài 5", "xóa hết hàng đợi" |

Ví dụ hội thoại đầy đủ: "tìm bài trót tin vào lời hứa" → trợ lý hiện tối đa
10 bài để chọn → "phát bài số 1 ra loa phòng khách và loa bếp" → nếu nhà có
nhiều loa mà anh không nêu loa, trợ lý HỎI LẠI danh sách loa thay vì tự đoán.

Giới hạn đã biết (đã soát):

- `dieu_khien_nhac` chỉ có 5 lệnh trên — **không có lệnh tua**; yêu cầu "tua
  tới phút 2" sẽ không thực hiện được.
- Phát ra nhiều loa mà không nêu tên loa → trợ lý trả danh sách loa để anh
  chọn, không tự phát lung tung.
- Chế độ chỉ có `audio` và `video`; trợ lý được dặn không bịa mức độ phân giải (360p, 720p, 1080p, 2k, 4k) vì tích hợp không chọn được chất lượng hình.

## Card tìm kiếm và chọn nhiều loa

Sau khi integration đã tải, vào **Settings → Dashboards → Resources**, thêm
resource kiểu **JavaScript module**:

```text
/tritue_youtube_player/tritue-youtube-player-card.js
```

Sau đó thêm card thủ công:

```yaml
type: custom:tritue-youtube-player-card
entity: media_player.tritue_youtube_player_player
title: Nhạc trong nhà
# Tuỳ chọn các loa được chọn sẵn:
entities:
  - media_player.phong_khach
  - media_player.phong_bep
# Tuỳ chọn cho URL ký số không có đuôi tệp:
# http_content_type: audio/mpeg
```

Card có ba nguồn YouTube/Zing/Link audio, ô tìm kiếm hoặc nhập URL trực tiếp,
danh sách kết quả, chọn nhiều loa,
hiển thị bài đang phát và cụm điều khiển.

Những gì card làm được:

- **Chưa chọn loa** → ▶ một bài YouTube là xem video ngay trên card, có hàng đợi
  riêng. **Có loa** → loa phát tiếng; mở video (▣) thì video tắt tiếng chạy theo loa,
  nút 🔊 bật tiếng trên máy đang mở card.
- **Tích loa nào xem loa đó**: bài, tiến độ, video của nhóm loa đó; các nhóm khác là
  nút nhỏ bên dưới; **«Cho … nghe cùng»** để loa đang tích vào bài đang xem.
- **Phóng to / Toàn màn hình**: điện thoại tự xoay ngang (Chrome Android), video 16:9
  không cắt, chỉ còn thanh nút bên dưới. Trình duyệt chặn tự phát có tiếng thì card
  hiện «Chạm vào video để phát có tiếng».
- **Danh sách loa**: thiết bị mất kết nối không hiện (tự hiện lại khi kết nối), nút ✕
  ẩn thiết bị, mục **Đã ẩn** để khôi phục; trình phát ảo của chính tích hợp không
  nằm trong danh sách. Trên điện thoại card thu gọn (nút tìm thành biểu tượng). Card tự đọc `supported_features` của
từng `media_player`: URL audio trực tiếp được giao cho driver Cast/DLNA/ESPHome,
Android TV mở YouTube bằng deep link, còn Chromecast có màn hình dùng ứng dụng
YouTube Cast chính thức. Các nút chỉ gửi tới entity khai báo hỗ trợ lệnh tương
ứng. Loa Cast chỉ có âm thanh không nhận trang YouTube như một luồng MP3; với
nhóm này hãy chọn nguồn audio HTTP trực tiếp hoặc bài Zing mà nhà cung cấp cho
phép phát công khai. Action có thể gọi trực tiếp trong automation:

Ở tab `HTTP Audio`, dán URL công khai mà chính thiết bị phát có thể truy cập.
Card nhận diện MP3, AAC, M4A, FLAC, OGG, OPUS, WAV và HLS; có thể đặt
`http_content_type` trong cấu hình card nếu URL ký số không có phần mở rộng.
HTTP Audio cũng đi qua action của integration để add-on lưu phiên phát; vì vậy
card trên máy khác có thể thấy title, nguồn và các loa đã nhận bài.

```yaml
action: tritue_youtube_player.play_on_players
data:
  entry_id: 01J00000000000000000000000
  source: youtube
  target: dQw4w9WgXcQ
  entity_id:
    - media_player.phong_khach
    - media_player.phong_bep
  volume_level: 0.35
```

Ví dụ HTTP audio trực tiếp:

```yaml
action: tritue_youtube_player.play_on_players
data:
  entry_id: 01J00000000000000000000000
  source: http
  target: https://audio.example/music/song.flac
  media_content_type: audio/flac
  entity_id:
    - media_player.phong_khach
```

YouTube dùng Cast/trình phát chính thức và không relay audio. Với Zing, add-on
chỉ relay bài công khai mà extractor hiện tại giải được, từ chối VIP. Hãy đặt
`public_base_url` trong add-on thành URL LAN `http://IP:8099` mà tất cả loa truy
cập được. Phải chọn bài từ kết quả search của card/API; URL Zing nhập trực tiếp
sẽ bị từ chối. Endpoint web của Zing không có tài liệu chính thức nên có thể
thay đổi.

Entity công bố phiên dùng chung gồm title, artist, album, ảnh bìa, duration,
queue và `output_entity_ids`. Trạng thái vẫn là **assumed state** khi không có
thiết bị mặc định: nó phản ánh lệnh gần nhất, không phải telemetry từ iframe.
Khi có thiết bị mặc định, entity ưu tiên trạng thái thật của thiết bị đó. Sensor
lịch sử chỉ lưu số đếm để không ghi cả danh sách URL vào Recorder sau mỗi lần
polling; danh sách đầy đủ vẫn có ở API và giao diện player.

Component nằm ở `custom_components/tritue_youtube_player` tại gốc repository để
HACS có thể nhận diện, đồng thời contract test bảo đảm nó luôn tương thích với
image/add-on trong cùng thay đổi.
