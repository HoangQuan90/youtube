"use strict";
/* Hàm thuần «trộn playlist» của thẻ (khối CARD-SHUFFLE-HELPERS) + kiểm tra dấu nối giao diện ngẫu nhiên.
   Chạy: node youtube_player_integration/tests/test-card-playlist-shuffle.js */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const CARD = path.join(__dirname, "..", "..", "custom_components", "tritue_youtube_player", "www", "tritue-youtube-player-card.js");
const src = fs.readFileSync(CARD, "utf8");
const begin = "/* === BEGIN CARD-SHUFFLE-HELPERS === */";
const end = "/* === END CARD-SHUFFLE-HELPERS === */";
const i0 = src.indexOf(begin);
const i1 = src.indexOf(end);
assert.ok(i0 !== -1 && i1 !== -1 && i1 > i0, "thieu khoi CARD-SHUFFLE-HELPERS trong file card");

const helpers = src.slice(i0 + begin.length, i1);
const sandbox = {};
vm.createContext(sandbox);
vm.runInContext(helpers, sandbox, { filename: "card-shuffle-helpers" });
const { cardShuffleItems } = sandbox;
assert.equal(typeof cardShuffleItems, "function", "co cardShuffleItems");

function makeSeededRng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (Math.imul(1664525, s) + 1013904223) >>> 0;
    return s / 0x100000000;
  };
}

// 1. Trả về đúng hoán vị: cùng độ dài, không trùng, không thiếu
const original = [
  { id: "v1" },
  { id: "v2" },
  { id: "v3" },
  { id: "v4" },
  { id: "v5" },
  { id: "v6" },
];
const snapshot = original.slice();
const shuffled = cardShuffleItems(original, makeSeededRng(42));
assert.equal(shuffled.length, original.length, "cung do dai");
assert.deepEqual(
  shuffled.map((x) => x.id).sort(),
  original.map((x) => x.id).sort(),
  "du phan tu, khong trung, khong thieu",
);

// 2. KHÔNG làm thay đổi mảng đầu vào
assert.deepEqual(original, snapshot, "khong mutate mang dau vao");
assert.notEqual(shuffled, original, "tra ve mang moi");

// 3. Đầu vào rỗng / 1 phần tử / không phải mảng
// (vm.runInContext tạo literal [] thuộc realm khác nên so sánh qua Array.isArray + Array.from)
for (const [label, input] of [
  ["mang rong", []],
  ["null -> mang rong", null],
  ["undefined -> mang rong", undefined],
  ["string -> mang rong", "abc"],
]) {
  const out = cardShuffleItems(input);
  assert.ok(Array.isArray(out), `${label} (isArray)`);
  assert.deepEqual(Array.from(out), [], label);
}
assert.deepEqual(Array.from(cardShuffleItems(["only"])), ["only"], "1 phan tu");

// 4. RNG xác định cho ra thứ tự khác nhau và có thể chọn bài không phải bài đầu tiên lên đầu
const ids = Array.from({ length: 10 }, (_, idx) => idx);
const runA = cardShuffleItems(ids, makeSeededRng(1));
const runB = cardShuffleItems(ids, makeSeededRng(2));
const runC = cardShuffleItems(ids, makeSeededRng(3));
assert.notDeepEqual(runA, ids, "khac thu tu goc");
assert.notDeepEqual(runA, runB, "hai seed khac nhau -> thu tu khac nhau");
assert.ok(
  [runA[0], runB[0], runC[0]].some((first) => first !== ids[0]),
  "co the chon bai khong phai bai dau tien",
);

// RNG cố định 0 luôn đổi phần tử đầu đi chỗ khác
const zeroShuffled = cardShuffleItems(["a", "b", "c", "d"], () => 0);
assert.notEqual(zeroShuffled[0], "a", "rng=0 dua phan tu khac len dau");
assert.deepEqual(zeroShuffled.slice().sort(), ["a", "b", "c", "d"], "van la hoan vi hop le");

// 5. Kiểm tra thẻ có đủ dấu nối UI, khoá localStorage và tham số service shuffle: true
assert.ok(src.includes(".playlist-shuffle-toggle"), "co selector .playlist-shuffle-toggle");
assert.ok(src.includes("tritue_youtube_playlist_shuffle"), "co khoa localStorage tritue_youtube_playlist_shuffle");
assert.ok(src.includes("shuffle: true"), "co tham so shuffle: true khi goi play_playlist");

console.log("OK: test-card-playlist-shuffle.js — tat ca assert xanh");
