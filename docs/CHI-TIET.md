# TriTue YouTube Player — tài liệu chi tiết

Tài liệu này giữ **nguyên văn** các phần chi tiết của README cũ (cài đặt từng cách, các cách nghe nhạc, từng thiết bị, tuỳ biến thẻ, giới hạn đã biết kèm số đo). README ở thư mục gốc chỉ giữ phần cần để cài và dùng nhanh.

---

## 2. Cài đặt chi tiết

Làm theo đúng thứ tự: máy phát → tích hợp → thẻ.

### 2.1. Máy phát

#### Cách A — Add-on của Home Assistant (khuyến nghị)

**Settings → Add-ons → Add-on Store → ⋮ → Repositories**, thêm:

```text
https://github.com/TriTue2011/youtube
```

Cài **TriTue YouTube Player**. Supervisor tự tải image dựng sẵn đúng kiến trúc máy.

**Để phát ra loa không có app YouTube** (DLNA, ESPHome, amply…): loa cần tải luồng từ
cổng `8099` của add-on.

- Add-on **cài mới** từ 0.8.2 trở lên: cổng được công bố sẵn, không phải làm gì.
- Add-on **đã cài từ trước**: vào tab **Network** của add-on và bật cổng `8099`. Khai
  cổng trong cấu hình không tự mở cổng cho bản đã cài — Supervisor để nó ở trạng thái
  tắt. nếu trùng cổng sử dụng đổi cổng khác thì public_base_url cũng đổi theo
- Chỉ phải điền `public_base_url: http://IP_HOME_ASSISTANT:8099` khi bạn **đổi cổng**
  ở tab Network, hoặc loa vẫn không ra tiếng.

- Trong config addon có mục token, để trống xem log. Khuyên nên đặt token bất kỳ (không phải long token). Token dùng để add vào tích hợp.
  
Cổng này chỉ mở trong mạng nhà. **Không NAT/forward ra Internet.** Địa chỉ phát có
chữ ký và tự hết hạn.

Loa Cast, Android TV và tivi webOS luôn phát YouTube bằng app gốc của chúng, nên
không cần cổng này.

#### Cách B — Docker Compose độc lập

Từ thư mục `youtube_player`:

```bash
PUBLIC_BASE_URL='http://IP_MAY_DOCKER:8099' docker compose up -d --build
```

Token tự sinh xem bằng `docker logs`. Chi tiết tuỳ chọn: [youtube_player/DOCS.md](youtube_player/DOCS.md).

#### Cách C — Trình phát có sẵn trong c2a

Nếu nhà đã chạy **c2a (chatgpt2api)** thì không cần add-on: c2a có một máy phát cùng
giao thức. Địa chỉ và token chép ở tab **YouTube** của c2a. Dạng địa chỉ:
`http://IP_C2A:3030/yt` (cần tích hợp ≥ 0.9.4 để nhận địa chỉ có `/yt`).

Cài song song được: mỗi kết nối là một mục riêng trong tích hợp.

### 2.2. Tích hợp

#### Qua HACS

**HACS → Custom repositories** → thêm `https://github.com/TriTue2011/youtube` loại
**Integration** → tải **TriTue YouTube Player** → khởi động lại Home Assistant.

#### Thủ công

Chép `custom_components/tritue_youtube_player` vào `/config/custom_components/`, rồi
khởi động lại Home Assistant.

#### Nối tích hợp với máy phát

**Settings → Devices & services → Add integration → TriTue YouTube Player.** Nhập địa
chỉ máy phát và token (in trong log máy phát khi khởi động):

| Máy phát | Địa chỉ |
|---|---|
| Add-on cài từ repo này | `http://b5248dd0-youtube-player:8099` |
| Add-on local | `http://local-youtube-player:8099` |
| Docker độc lập | `http://IP_MAY_DOCKER:8099` |
| c2a | `http://IP_C2A:3030/yt` |

Có thể chọn **loa phát mặc định** trong phần cấu hình của tích hợp.

### 2.3. Thêm thẻ

Tích hợp **tự đăng ký thẻ** vào Lovelace Resources, kèm `?v=<phiên_bản>` để trình
duyệt tự lấy bản mới sau mỗi lần cập nhật. Việc đăng ký chạy khi Home Assistant khởi
động, nên sau lần cài đầu tiên hãy **khởi động lại HA một lần**.

Sau đó: sửa dashboard → **Thêm thẻ** → tìm **TriTue YouTube Player**. Hoặc thêm thẻ
thủ công:

```yaml
type: custom:tritue-youtube-player-card
entity: media_player.tritue_youtube_player_<host_may_phat>
```

`entity` là `media_player` ảo của tích hợp — tên có kèm host của máy phát. Chỉ cần
hai dòng trên; thẻ tự đọc các loa khác trong nhà.

### 2.4. Thẻ không hiện hoặc báo "Custom element doesn't exist"

Thẻ đã đăng ký đúng ở máy chủ nhưng trình duyệt còn giữ bản cũ. Làm theo thứ tự:

1. **Khởi động lại Home Assistant**, hoặc reload nhanh: Settings → Devices & services →
   TriTue YouTube Player → ⋮ → **Reload**.
2. **Xoá bộ nhớ đệm của trình duyệt.** HA có service worker nên `Ctrl/Cmd+Shift+R`
   thường không đủ: mở **DevTools → Application → Storage → Clear site data** (sẽ phải
   đăng nhập lại). Trên app HA của điện thoại: thoát hẳn app rồi mở lại, hoặc
   **Settings → Companion App → Debugging → Reset frontend cache**.
3. **Kiểm resource** ở Settings → Dashboards → ⋮ → **Resources**: phải có dòng
   `/tritue_youtube_player/tritue-youtube-player-card.js?v=<phiên_bản>`.
4. Chưa có thì **thêm tay**: Add resource → URL
   `/tritue_youtube_player/tritue-youtube-player-card.js`, loại **JavaScript Module**.
   Lần khởi động lại sau, tích hợp tự gắn `?v=`.

---

## 3. Các cách nghe nhạc

Mỗi bài trong kết quả tìm kiếm có hai nút: **xem** (video) và **nghe** (chỉ tiếng).
Chúng làm gì tuỳ vào việc bạn **có tích loa hay không**:

| Bạn muốn | Làm thế nào | Tiếng ra ở đâu | Tắt màn hình điện thoại |
|---|---|---|---|
| Nghe ra loa trong nhà | Tích một hoặc nhiều loa → bấm **nghe** | Loa | Loa vẫn phát, vẫn tự chuyển bài |
| Xem video ra tivi | Tích tivi → bấm **xem** | Tivi (app YouTube gốc) | Tivi vẫn phát |
| Nghe ngay trên điện thoại | Không tích loa nào → bấm **nghe** | Điện thoại | Xem [mục 4](#4-mỗi-thiết-bị-nghe-thế-nào) |
| Xem video ngay trên thẻ | Không tích loa nào → bấm **xem** | Điện thoại / máy tính | Tắt công tắc «Nghe khi tắt màn hình»: dừng. Bật: tiếng vẫn chạy |
| Loa phát, điện thoại nghe cùng | Loa đang phát → bấm **Nghe trên máy này** | Loa **và** điện thoại | Xem mục 4 |
| Loa phát, thẻ hiện hình | Tích loa → bấm **xem** | Loa (hình trên thẻ tắt tiếng, chạy theo loa) | Loa vẫn phát |

### 3.1. Phát ra loa

- **Nhiều loa cùng lúc**, khác loại cũng được — ví dụ tivi + loa Google + loa DLNA
  trong một lượt.
- **Âm lượng từng loa:** mỗi loa đã tích có thanh trượt riêng. Thẻ không ép một mức
  chung, nên Cast và DLNA giữ âm lượng độc lập.
- **Tích thêm loa khi đang phát** thì loa đó tự vào bài; **bỏ tích** thì chỉ loa đó
  dừng, các loa khác tiếp tục.
- **Mỗi lần phát là một nhóm.** Tích loa nào thì thẻ hiện bài, tiến độ và video của
  loa đó. Nút **«Cho … nghe cùng»** đưa loa khác vào đúng bài, đúng chỗ đang phát.
- **Tự chuyển bài không cần mở thẻ:** Home Assistant thấy loa hết bài thì tự phát bài
  kế của nhóm, kể cả khi bạn đã đóng trình duyệt.
- **Chuyển bài nhanh:** máy phát lấy sẵn bài kế của mỗi nhóm loa, và dùng lại link
  tới gần lúc hết hạn.

### 3.2. Nghe hoặc xem ngay trên máy đang mở thẻ

Không tích loa nào rồi bấm **nghe**: tiếng phát ngay trên máy đó, có hàng đợi, tự sang
bài, và nút điều khiển trên màn hình khoá.

Bấm **xem**: video mở ngay trên thẻ. Có nút phóng to và toàn màn hình; trên điện thoại
Android, toàn màn hình **tự xoay ngang**. Trình duyệt chặn tự phát có tiếng thì thẻ
hiện «Chạm vào video để phát có tiếng» — iPhone luôn đòi một cú chạm vào chính video.

### 3.3. Nghe cùng loa

Loa đang phát mà bạn muốn điện thoại cũng có tiếng: bấm **Nghe trên máy này**. Thẻ giữ
tiếng trên máy cho tới khi loa thật sự lên tiếng, nên không có quãng im lặng ở giữa.

### 3.4. Nghe khi tắt màn hình

Công tắc **«Nghe khi tắt màn hình»** (mặc định tắt).

- **Tắt:** tắt màn hình hoặc chuyển ứng dụng thì tiếng trên máy dừng; mở lại thì phát
  tiếp từ chỗ cũ.
- **Bật:** tắt màn hình vẫn nghe tiếp — trong giới hạn của từng nền tảng, xem
  [mục 4](#4-mỗi-thiết-bị-nghe-thế-nào).

Loa thì luôn phát tiếp kể cả khi đóng trình duyệt hay app, vì Home Assistant tự chuyển
bài.

### 3.5. Playlist chung cả nhà

- Dán link **playlist YouTube** hoặc **album Zing** vào ô tìm kiếm → **«Lưu cả playlist
  này»**.
- Nút **+** ở mỗi bài để thêm vào playlist có sẵn.
- Phát cả playlist ra loa (tự chuyển bài) hoặc nghe trên máy.
- **Chia sẻ:** chép **mã chia sẻ** gửi người khác; họ dán mã để lưu về.
- Thẻ trong HA và trang web c2a nối cùng máy phát **thấy chung một danh sách**.

### 3.6. Từ khoá nhanh và video ghim

Khi chưa tìm gì, thẻ hiện **Bài hát gợi ý**: một hàng **từ khoá nhanh** (bấm là tìm) và
các **mục** chứa **video ghim sẵn** (bấm là phát).

- Nút **ghim** ở mỗi kết quả tìm kiếm: chọn mục để gắn bài vào, hoặc tạo mục mới ngay
  tại chỗ. Ghim được bài YouTube và Facebook.
- Nút **✕** trên từ khoá, trên mục, hay trên video ghim là **xoá thật**, không phải ẩn.
- Có thể **dán link video** để ghim thẳng vào một mục.
- Dữ liệu lưu trong Home Assistant, **dùng chung cả nhà**. Ai đăng nhập cũng xem được;
  **chỉ quản trị viên** được thêm, sửa, xoá.

### 3.7. Nói với trợ lý Assist

Bật **TriTue Music** trong trợ lý (LLM) của Home Assistant để tìm và điều khiển nhạc bằng giọng nói tự nhiên:

- **Bài hát:**
  - *"Tìm bài Nơi này có anh"* → trợ lý gọi `tim_nhac`, trả danh sách đánh số 1..N.
  - *"Phát số 1 ở phòng khách"* hoặc *"Phát bài theo mã dQw4w9WgXcQ ra phòng ngủ"* → trợ lý gọi `phat_nhac`. Hỗ trợ chọn chế độ `mode: video` hoặc `audio`.
- **Playlist:**
  - Gồm hai loại nguồn do agent hội thoại quyết định theo câu nói: `kho` (playlist lưu trong nhà) hoặc `youtube` (playlist trên YouTube).
  - *"Tìm playlist của tôi / trong kho"* hoặc *"Tìm playlist Sơn Tùng trên YouTube"* → trợ lý gọi `tim_playlist` với `nguon_playlist: kho` hoặc `youtube`.
  - *"Phát playlist số 1"* hoặc *"Phát playlist mã abcd1234efgh"* → trợ lý gọi `phat_playlist`.
- **Hàng đợi (Queue):**
  - *"Phát hàng đợi ở phòng khách"* → trợ lý gọi `phat_hang_doi` (chạy luôn không hỏi lại; nếu không nói rõ loa thì tự chọn loa theo thứ tự ưu tiên hoặc hỏi 1 lần).
  - *"Xem hàng đợi"*, *"Xoá bài 2 khỏi hàng đợi"*, *"Xoá hết hàng đợi"*, *"Nhảy tới bài 2"* → trợ lý gọi `hang_doi`.
- **Điều khiển phát:**
  - *"Tạm dừng"*, *"Tiếp tục"*, *"Bài tiếp theo"*, *"Bài trước"*, *"Dừng phát"*, *"Đang phát bài gì"*.

#### Dùng cùng Music Assistant hoặc các nguồn nhạc khác

TriTue Player tuân theo nguyên tắc mở, không độc quyền nguồn phát. Nếu ngôi nhà có nhiều nguồn nhạc (ví dụ Music Assistant, Spotify, TriTue YouTube Player):
- Khi câu nói của người dùng đã chỉ rõ nguồn (ví dụ: *"trên YouTube"*, *"trong kho"*, *"trên Music Assistant"*), trợ lý gọi đúng công cụ của nguồn đó.
- Khi người dùng chỉ nói chung chung *"Bật nhạc Trịnh Công Sơn"* mà nhiều nguồn đều đáp ứng được, trợ lý LLM sẽ liệt kê các nguồn khả dĩ thành danh sách đánh số (1. TriTue YouTube / Kho gia đình, 2. Music Assistant...) để người dùng lựa chọn trước khi phát.

### 3.8. Tự động hoá và Actions

Mọi thông tin trên thẻ đều có thể lấy mã bằng nút **Chép mã** (`mdi:content-copy`, chép đoạn YAML 2 dòng dán thẳng vào automation) để chạy trong automation, script, hoặc Developer Tools:

| Action | Làm gì |
|---|---|
| `tritue_youtube_player.play_on_players` | Phát một bài YouTube, Zing công khai hoặc link HTTP theo mã/URL; tuỳ chọn `mode` (audio/video, chỉ áp dụng cho YouTube), âm lượng |
| `tritue_youtube_player.play_playlist` | Phát playlist theo id 12 ký tự trong kho (chép từ nút «Chép id playlist» trên thẻ) ra các loa; tuỳ chọn `shuffle: true` (chọn ngẫu nhiên cả bài đầu, không lặp tới khi hết) |
| `tritue_youtube_player.play_queue` | Phát hàng đợi (MỘT hàng đợi chung của nhà, mã 12 ký tự `queue_code`, bỏ trống cũng được) ra các loa (`entity_id` bắt buộc, tích nhiều loa); tuỳ chọn `shuffle: true` |
| `tritue_youtube_player.list_playlists` | Trả danh sách playlist đã lưu trong thư viện (`{playlists: [{code, name, count, share_code?}]}`), không gọi YouTube; dùng `response_variable`, `entry_id` tuỳ chọn khi chỉ có 1 server |
| `tritue_youtube_player.recent_searching_playlist` | Trả từ khoá tìm gần nhất và danh sách bài (`keyword`, `count`, `items`), khớp «Phát nhanh» trong Nguồn phương tiện; `source` + `target` dùng thẳng cho `play_on_players` |
| `tritue_youtube_player.get_stream` | Trả luồng nhạc tạm thời của một bài (`stream_url`, `media_content_type`, `expires_in`; `title`, `artist`, `thumbnail`, `duration` nếu biết, cần add-on 0.9.10), không phát và không tạo phiên |
| `tritue_youtube_player.skip` | Sang bài kế (hoặc lùi bài) của một phiên phát |
| `tritue_youtube_player.stop_session` | Dừng hẳn phiên phát trên các loa |
| `tritue_youtube_player.remove_players` | Rút một số loa khỏi phiên, các loa còn lại tiếp tục |

> [!NOTE]
> `list_playlists` chỉ liệt kê playlist **đã lưu trong kho gia đình** (không gọi YouTube). Các action phát nhạc vẫn **phát theo mã cụ thể** (lấy từ nút chép mã trên thẻ, từ `list_playlists`, hoặc dán từ YouTube). Để tìm kiếm YouTube tương tác bằng ngôn ngữ tự nhiên, hãy dùng trợ lý Assist.

**Ví dụ 1 — Phát bài hát theo mã (chế độ video trên TV):**

```yaml
action: tritue_youtube_player.play_on_players
data:
  entry_id: 01J00000000000000000000000   # chọn qua danh sách config_entry
  source: youtube
  target: dQw4w9WgXcQ                    # mã video hoặc link
  entity_id:
    - media_player.tv_phong_khach
  mode: video
  volume_level: 0.4
```

**Ví dụ 2 — Phát playlist theo ID trong kho (ngẫu nhiên):**

```yaml
alias: Phát nhạc sáng ngẫu nhiên
triggers:
  - trigger: time
    at: "07:00:00"
actions:
  - action: tritue_youtube_player.play_playlist
    data:
      entry_id: 01J00000000000000000000000
      playlist_code: abcd1234efgh        # mã 12 ký tự trong kho chép từ nút Chép id playlist trên thẻ
      entity_id:
        - media_player.loa_phong_khach
      mode: audio
      shuffle: true                      # chọn ngẫu nhiên cả bài đầu, không lặp tới khi hết
      volume_level: 0.3
```

**Ví dụ 3 — Phát hàng đợi đã lưu ra loa:**

```yaml
action: tritue_youtube_player.play_queue
data:
  entry_id: 01J00000000000000000000000
  queue_code: abcd1234efgh   # mã hàng đợi (12 ký tự) — chọn trong danh sách hoặc chép từ nút ở tiêu đề «Hàng đợi»; bỏ trống cũng được
  entity_id:
    - media_player.loa_phong_khach
  shuffle: false             # tuỳ chọn; bỏ trống để theo tuỳ chọn mặc định của tích hợp
```

**Ví dụ 4 — Lấy danh sách playlist đã lưu (`list_playlists`):**

```yaml
action: tritue_youtube_player.list_playlists
data:
  entry_id: 01J00000000000000000000000   # tuỳ chọn nếu chỉ có 1 server đang nạp
response_variable: ket_qua
# ket_qua có dạng:
# playlists:
#   - code: abcd1234efgh
#     name: Nhạc buổi sáng
#     count: 24
#     share_code: TTPL1...   # chỉ xuất hiện khi playlist có mã chia sẻ
```

**Ví dụ: danh sách tìm gần nhất (`recent_searching_playlist`) — phát bài đầu rồi chạy tiếp:**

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

Dữ liệu trả về:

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

Chưa tìm gì thì `keyword` rỗng và `items` là `[]`. Phát một bài là các bài sau trong danh sách thành hàng đợi của phiên (tự chuyển bài), trừ khi ở giữa đã có lần tìm khác, ví dụ trên thẻ. Để làm mới danh sách khi có lần tìm mới, đặt trigger theo ô text **Tìm kiếm** của tích hợp.

**Ví dụ 5 — Kết nối ESP32 / ESPHome (hiển thị danh sách và bấm phát):**

Home Assistant gọi `tritue_youtube_player.list_playlists` để đổ danh sách playlist vào một `input_select` (hoặc trả trực tiếp dữ liệu qua `response_variable` cho script). ESP32 có thể đồng bộ `input_select` này lên màn hình/nút chọn, rồi gọi `homeassistant.action` để làm mới danh sách hoặc phát bài ngẫu nhiên.

*Trên Home Assistant (`configuration.yaml` / Scripts):*

```yaml
input_select:
  playlist_esp32:
    name: Playlist ESP32
    options:
      - "(chưa tải)"

script:
  cap_nhat_playlist_esp32:
    alias: Cập nhật danh sách playlist cho ESP32
    sequence:
      - action: tritue_youtube_player.list_playlists
        response_variable: ket_qua
      - action: input_select.set_options
        target:
          entity_id: input_select.playlist_esp32
        data:
          options: >-
            {% set ns = namespace(items=[]) %}
            {% for p in ket_qua.playlists %}
              {% set ns.items = ns.items + [p.code ~ ' | ' ~ p.name ~ ' (' ~ p.count ~ ')'] %}
            {% endfor %}
            {{ ns.items if ns.items else ['(trống)'] }}

  phat_playlist_esp32:
    alias: Phát playlist đang chọn trên ESP32
    sequence:
      - variables:
          ma: "{{ states('input_select.playlist_esp32').split(' | ')[0] | trim }}"
      - condition: template
        value_template: "{{ ma not in ['(chưa tải)', '(trống)', ''] }}"
      - action: tritue_youtube_player.play_playlist
        data:
          entry_id: 01J00000000000000000000000
          playlist_code: "{{ ma }}"
          entity_id:
            - media_player.loa_phong_khach
          shuffle: true
```

*Trên ESPHome (nút bấm gọi thẳng `play_playlist` hoặc script cập nhật danh sách):*

```yaml
button:
  - platform: template
    name: "Làm mới danh sách playlist"
    on_press:
      - homeassistant.action:
          action: script.cap_nhat_playlist_esp32

  - platform: template
    name: "Phát playlist đang chọn"
    on_press:
      - homeassistant.action:
          action: script.phat_playlist_esp32

  - platform: template
    name: "Phát nhanh playlist cố định (ngẫu nhiên)"
    on_press:
      - homeassistant.action:
          action: tritue_youtube_player.play_playlist
          data:
            entry_id: 01J00000000000000000000000
            playlist_code: abcd1234efgh
            entity_id: media_player.loa_phong_khach
            shuffle: true
```

Tham số đầy đủ xem trong **Developer tools → Actions**, hoặc tệp
[`services.yaml`](custom_components/tritue_youtube_player/services.yaml).

---

## 4. Mỗi thiết bị nghe thế nào

Mỗi nền tảng có luật riêng về phát tiếng và tự phát, nên thẻ chọn đường khác nhau cho
từng máy. Bảng dưới là **số đo trên máy thật**, không phải lý thuyết:

| Thiết bị | Nghe trên máy | Xem video trên thẻ | Tắt màn hình khi đang nghe |
|---|---|---|---|
| **Android** (app HA hoặc Chrome) | Phần tử âm thanh | Khung YouTube | ✅ Nghe tiếp |
| **iPhone / iPad** (app HA) | Phần tử âm thanh (từ 0.26.74) | Khung YouTube | ✅ Nghe tiếp khi đang **nghe**, hoặc khi **xem** với công tắc «Nghe khi tắt màn hình» bật (từ 0.26.75) |
| **Chrome trên máy tính** | Phần tử âm thanh | Khung YouTube | — |
| **Safari trên máy Mac** | Phần tử âm thanh | ❌ Lỗi 153, thẻ tự chuyển sang chỉ nghe tiếng | — |

**Vì sao iPhone tắt màn thì video dừng mà nhạc vẫn chạy?** Khi khoá máy, iOS treo trang
để tiết kiệm pin. Tiếng chỉ sống sót nếu nó phát ra từ **phần tử âm thanh của chính
trang**; khung nhúng của bên thứ ba như YouTube thì bị treo ngay. Đo trong hộp đen: khoá
màn lúc video ở giây 308,3 thì 88 giây sau vẫn là 308,3.

Nên trên iPhone, tiếng khi tắt màn luôn phải đi qua phần tử âm thanh. App Home Assistant
cho iOS có khai quyền phát tiếng nền (`UIBackgroundModes: audio`), và đã thử thật với một
bài Zing: khoá màn vẫn nghe tiếp. Từ 0.26.74, bấm **nghe** một bài YouTube là đi đúng phần
tử ấy.

Muốn **xem** mà tắt màn vẫn nghe thì bật công tắc «Nghe khi tắt màn hình» trước. Từ
0.26.75, lúc ấy thẻ **cho tiếng lên trước rồi mới bật hình**: tiếng phát ra từ phần tử âm
thanh, hình tắt tiếng chạy theo. Khi khoá màn, hình đứng lại còn tiếng chạy tiếp; mở màn
lên thì hình tự đuổi kịp. Thứ tự này là thứ đã đo chạy được trên iPhone — ngược lại, để
khung video chạy trước thì phần tử âm thanh không chen vào được.

Trên iPhone, tiếng thường cần vài giây mới lên, chậm hơn Android — trình phát của iOS nạp
tệp dài lâu hơn.

**Lần đầu phải tự bấm phát trên iPhone** là đúng thiết kế của Apple: trang phải được một
cú chạm thật trước khi được phép phát tiếng. Chạm một lần, những lần sau trong cùng phiên
không cần nữa.

---

## 5. Tuỳ biến thẻ

### 5.1. Trình sửa bằng giao diện

Bấm **Sửa thẻ** trên dashboard là có trình sửa với ba tab:

- **Cấu hình** — entity của máy phát, tiêu đề, loa chọn sẵn.
- **Hiển thị** — nền, màu, độ đục, cỡ chữ, kiểu sóng nhạc, ẩn/hiện từng nguồn.
- **Bố trí** — xếp ngang hay dọc, bề rộng cột video.

Không cần nhớ khoá YAML nào; bảng dưới chỉ để tham khảo khi sửa bằng tay.

### 5.2. Toàn bộ khoá cấu hình

| Khoá | Mặc định | Ý nghĩa |
|---|---|---|
| `entity` | *(bắt buộc)* | `media_player` ảo của tích hợp |
| `entry_id` | — | Mã mục cấu hình của tích hợp. Thêm vào nếu entity đôi lúc chớp tắt, để thẻ khỏi phụ thuộc trạng thái entity |
| `entities` | loa mặc định của tích hợp | Danh sách loa được **tích sẵn** khi mở thẻ |
| `title` | `TriTue Music` | Tiêu đề thẻ |
| `layout` | `horizontal` | `horizontal`: hai cột; `vertical`: xếp dọc một cột. Chọn rõ `horizontal` thì thẻ giữ hai cột **kể cả khi hẹp** |
| `player_width` | — | 20–80: bề rộng cột video, tính theo % (chỉ áp cho bố cục hai cột) |
| `waveStyle` | `bars` | Kiểu sóng nhạc: `bars`, `simple`, `dots` |
| `bg_style` | `gradient` | `gradient`, `solid`, hoặc `none` (trong suốt, ăn theo dashboard) |
| `bg_color` | — | Màu nền, dạng `#rrggbb` |
| `accent_color` | — | Màu nhấn (nút, viền, sóng nhạc) |
| `accent2_color` | — | Màu nhấn phụ |
| `text_color` | — | Màu chữ chính |
| `text_dim_color` | — | Màu chữ phụ |
| `surface_color` | — | Màu mặt các ô nổi, bảng chọn |
| `line_color` | — | Màu viền, đường kẻ |
| `danger_color` | — | Màu cảnh báo, nút xoá |
| `opacity` | `100` | 0–100: độ đục của nền |
| `zoom` | `100` | 50–150: thu phóng chữ và nút |
| `show_youtube` | `true` | Hiện nguồn YouTube trong hàng chọn nguồn |
| `show_zing` | `true` | Hiện nguồn Zing MP3 |
| `show_facebook` | `true` | Hiện nguồn Facebook |
| `show_playlist` | `true` | Hiện tab Playlist |

Các khoá màu **để trống là giữ nguyên diện mạo gốc**. Ẩn một nguồn chỉ ẩn khỏi giao
diện, không khoá nó phía máy phát: bài của nguồn ấy vẫn phát lại được từ hàng đợi hay
playlist.

### 5.3. Ví dụ đầy đủ

```yaml
type: custom:tritue-youtube-player-card
entity: media_player.tritue_youtube_player_172_16_10_38
title: Nhạc cả nhà
entities:
  - media_player.phong_khach
layout: vertical
waveStyle: dots
bg_style: solid
bg_color: "#141210"
accent_color: "#ff8a3d"
opacity: 90
zoom: 110
show_facebook: false
```

### 5.4. Muốn thẻ rộng hơn

Bề rộng của thẻ **không** chỉnh bằng CSS, mà do kiểu dashboard quyết định:

- **Dashboard kiểu Sections:** thẻ đã tự lấy trọn bề ngang của section. Nếu vẫn chật
  thì section đang hẹp — vào cài đặt view, giảm **"Max number of sections wide"** xuống
  1 để section trải hết màn hình.
- **Dashboard kiểu Masonry:** thẻ rộng đúng bằng một cột; không có cách nào kéo rộng hơn.
- **View kiểu Panel:** một thẻ chiếm trọn màn hình — hợp nhất nếu muốn xem video to.

Thẻ rộng ra **không đè** lên thẻ khác: dashboard xếp theo lưới, các thẻ tự giãn chỗ.

### 5.5. Ẩn thiết bị

- Loa hay tivi đang **mất kết nối** (`unavailable`) tự ẩn khỏi thẻ và tự hiện lại khi có
  kết nối.
- Nút **ẩn thiết bị** trên thẻ để giấu hẳn những loa bạn không bao giờ dùng. Danh sách ẩn
  lưu trong Home Assistant, áp cho mọi máy.

---

## 6. Giới hạn đã biết

### 6.1. Safari trên máy Mac không xem được video — lỗi 153

**Triệu chứng:** bấm **xem** trên Safari của máy Mac, khung video hiện *"Lỗi cấu hình
trình phát video — Lỗi 153"*. Thẻ tự chuyển sang phát tiếng của bài đó, nên vẫn nghe
được, chỉ mất hình. **Chrome trên cùng máy Mac, Android và iPhone đều xem bình thường.**

**Đã biết chắc:**

- YouTube trả mã 153 khi nó **không nhận được referrer** — tức không biết trang nào đang
  nhúng. Kiểm được bằng cách dán thẳng `https://www.youtube.com/embed/<mã video>` vào
  thanh địa chỉ: lúc ấy không trình duyệt nào gửi referrer, và **cả Chrome lẫn Safari**
  đều ra 153.
- Home Assistant trả tiêu đề `Referrer-Policy: no-referrer` cho mọi trang của nó.
- Thẻ chống lại bằng thuộc tính `referrerpolicy="strict-origin-when-cross-origin"` đặt
  trên khung video — đúng như mã nhúng chính thức lấy từ nút *Chia sẻ → Nhúng* của
  YouTube. Chrome và iPhone tôn trọng thuộc tính ấy nên chạy tốt.

**Đã thử và loại trừ, mỗi thứ bằng một phép đo:**

| Nghi can | Cách thử | Kết quả |
|---|---|---|
| Mở HA bằng địa chỉ IP | Mở bằng tên miền | Vẫn 153 |
| Tên miền nhúng | Tự đổi sang `youtube-nocookie.com` (0.26.73) | Vẫn 153 |
| Video bị giới hạn | Hỏi YouTube: `age_limit=0`, `playable_in_embed=True`, công khai | Không phải |
| Bảo vệ chống theo dõi nâng cao | Tắt trong Safari → Nâng cao | Vẫn 153 |
| Ngăn theo dõi giữa các trang, cửa sổ riêng tư, tiện ích | Tắt / mở cửa sổ thường | Vẫn 153 |

**Chưa giải được.** Còn một hướng chưa thử: cho tích hợp tự phục vụ một trang trung gian
cùng tên miền với Home Assistant, mang chính sách referrer riêng, rồi đặt khung YouTube
bên trong. Đây là cách đã có người làm chạy được trong app iOS, nhưng hiện **tạm dừng**.

**Cách dùng trong lúc chờ:** trên máy Mac, **xem video bằng Chrome**. Bấm **nghe** trên
Safari thì vẫn chạy bình thường.

### 6.2. Video trên iPhone dừng khi khoá màn

Khung YouTube bị iOS treo ngay khi khoá máy — không vá được từ phía thẻ. Tiếng thì giữ
được: bấm **nghe**, hoặc bật công tắc «Nghe khi tắt màn hình» rồi mới bấm **xem**. Xem
[mục 4](#4-mỗi-thiết-bị-nghe-thế-nào).

### 6.3. Đồng bộ nhiều loa — khớp vị trí, không khớp từng mẫu âm

Tích loa nào thì các loa đó tự **khớp vị trí phát** với loa chuẩn (loa đầu danh sách, hoặc loa đang phát khi bạn tích thêm
loa mới), kể cả khi khác loại (Cast, DLNA…): loa mới vào **không còn phát từ đầu**, và trong lúc phát tích hợp kiểm trôi
mỗi 90 giây rồi kéo lại khi lệch quá 1 giây. Cách làm và tuỳ chọn (`dong_bo`, `dong_bo_adjust_ms`, `dong_bo_chu_ky_s`):
xem `youtube_player_integration/CHANGELOG.md` mục 0.28.0.

**Giới hạn:** Cast và DLNA không có đồng hồ chung, nên sai lệch còn lại cỡ vài trăm mili giây (có thể nghe thấy tiếng vang
nhẹ nếu hai loa đặt cùng phòng). Loa không hỗ trợ tua (`seek`) bị bỏ qua. Cần khớp chặt trong cùng một phòng thì dùng
**Cast group** (các loa Google) hoặc **Snapcast**.

### 6.4. Loa ESP32 / ESPHome

YouTube trả định dạng `m4a`/`opus`. Cast và DLNA phát tốt, nhưng firmware media_player của
ESPHome thường chỉ giải mã MP3/FLAC/WAV, nên **có thể không phát được bài YouTube**. Zing
(MP3) và link HTTP thì vẫn ổn.

### 6.5. Một số video không cho nhúng

Một số video của hãng đĩa (VEVO…) bị YouTube từ chối nhúng. Thẻ tự chuyển sang phát tiếng
của bài đó.

### 6.6. Bảo mật token

Token tích hợp là khoá xác thực giữa tích hợp và máy phát. Nó hiện trong log để bạn sao
chép; đừng chia sẻ ra ngoài.

---

## 7. Nhật ký

Thẻ **không** ghi nhật ký chẩn đoán vào Home Assistant. Bản cũ viết một dòng mỗi
vài giây mỗi lần bấm phát (`tritue_youtube_player.the`), nên file log và cơ sở dữ
liệu của người cài thẻ tăng liên tục.

---
