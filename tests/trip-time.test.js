const test = require("node:test");
const assert = require("node:assert/strict");
const {datedTrip} = require("../app/static/trip-time.js");

const night = {
  work_date: "2026-12-05",
  started_at: "2026-12-05T20:00:00+09:00",
  ended_at: "2026-12-06T02:00:00+09:00",
};
const saved = (pickup, dropoff) => ({pickup_at: `2026-12-${pickup}:00+09:00`, dropoff_at: `2026-12-${dropoff}:00+09:00`});
const dated = (pickup, dropoff, before = {}, shift = night, days = {}) => {
  const result = datedTrip({pickup_at: pickup, dropoff_at: dropoff, pickup_day: "", dropoff_day: "", ...days}, before, shift);
  return [result.pickup_at, result.dropoff_at].map((value) => value && value.slice(8, 16));
};

test("new trips after midnight fall on the next day", () => {
  assert.deepEqual(dated("23:30", "00:10"), ["05T23:30", "06T00:10"]);
  assert.deepEqual(dated("01:00", "01:45"), ["06T01:00", "06T01:45"]);
});

test("editing the dropoff across midnight moves its date both ways", () => {
  assert.deepEqual(dated("23:30", "00:10", saved("05T23:30", "05T23:50")), ["05T23:30", "06T00:10"]);
  assert.deepEqual(dated("23:30", "23:50", saved("05T23:30", "06T00:10")), ["05T23:30", "05T23:50"]);
});

test("editing the pickup across midnight moves its date both ways", () => {
  assert.deepEqual(dated("00:05", "00:40", saved("05T23:30", "06T00:40")), ["06T00:05", "06T00:40"]);
  assert.deepEqual(dated("23:30", "00:40", saved("06T00:05", "06T00:40")), ["05T23:30", "06T00:40"]);
});

test("unchanged times keep their stored value, including seconds", () => {
  const before = {pickup_at: "2026-12-05T23:30:12+09:00", dropoff_at: "2026-12-05T23:50:40+09:00"};
  const input = {pickup_at: "23:30", dropoff_at: "23:50", pickup_day: "", dropoff_day: ""};
  assert.deepEqual(datedTrip(input, before, night), before);
});

test("a chosen day wins over the automatic one", () => {
  assert.deepEqual(dated("01:00", "01:45", {}, {work_date: "2026-12-05"}, {pickup_day: "1", dropoff_day: "1"}),
    ["06T01:00", "06T01:45"]);
});

test("without a shift start, an earlier choice of day survives an edit", () => {
  assert.deepEqual(dated("01:10", "01:45", saved("06T01:00", "06T01:45"), {work_date: "2026-12-05"}),
    ["06T01:10", "06T01:45"]);
});

test("daytime shifts never jump to the next day for a time before the start", () => {
  const day = {work_date: "2026-12-05", started_at: "2026-12-05T09:00:00+09:00", ended_at: "2026-12-05T18:00:00+09:00"};
  assert.deepEqual(dated("08:00", "", {}, day), ["05T08:00", null]);
});
