const $ = (selector) => document.querySelector(selector);
const shiftForm = $("#shift-form");
const tripForm = $("#trip-form");
const filterForm = $("#filter");
const tollMode = $("#toll-mode");
const tollRows = $("#toll-rows");
const moneyKeys = ["fare", "app_total", "tip", "extra_fee"];
const shiftCountKeys = ["app_trip_count", "satisfied_count", "dissatisfied_count", "personal_toll"];
let activeShiftId = null;
let activeTripId = null;
let savedShift = null;
let savedTrip = null;
let shiftView = 0;
let listView = 0;

const value = (form, key) => form.elements.namedItem(key).value;
const textOrNull = (input) => input.trim() || null;
const numberOrNull = (input) => input === "" ? null : Number(input);
const count = (input) => input == null ? "미입력" : input;
const localTime = (value) => value ? value.slice(0, 19) : "";
const todayInSeoul = () => new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10);

function status(message, error = false) {
  $("#status").textContent = message;
  $("#status").classList.toggle("error", error);
}

async function api(path, method = "GET", payload, requestKey) {
  const response = await fetch(path, {
    method,
    ...(payload === undefined ? {} : {
      headers: {
        "Content-Type": "application/json",
        ...(requestKey ? {"Idempotency-Key": requestKey} : {}),
      },
      body: JSON.stringify(payload),
    }),
  });
  if (response.ok) return response.json();

  const detail = (await response.json().catch(() => ({}))).detail;
  if (Array.isArray(detail)) {
    const message = detail[0]?.msg?.replace(/^Value error, /, "");
    throw new Error(detail[0]?.type === "value_error" ? message : "입력값 형식을 확인하세요.");
  }
  throw new Error(detail || "서버 요청에 실패했습니다.");
}

function listItem(list, label, onClick) {
  const row = document.createElement("li");
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", () => run(onClick));
  row.append(button);
  list.append(row);
}

function run(action) {
  Promise.resolve().then(action).catch((error) => status(error.message, true));
}

async function loadList() {
  const view = ++listView;
  const workDate = value(filterForm, "work_date");
  const suffix = workDate ? "?" + new URLSearchParams({work_date: workDate}) : "";
  const records = await api("/api/shifts" + suffix);
  if (view !== listView) return;
  const list = $("#shift-list");
  list.replaceChildren();
  for (const record of records) {
    const kind = record.kind === "daily_total" ? "일별 합산" : "근무";
    const label = `${record.work_date} · ${kind} #${record.id} · 앱 운행 ${count(record.app_trip_count)} · 등록 상세 ${record.recorded_trip_count}`;
    listItem(list, label, () => openShift(record.id, true));
  }
  if (!records.length) {
    const row = document.createElement("li");
    row.textContent = "조회된 근무가 없습니다.";
    list.append(row);
  }
}

function fill(form, record) {
  form.reset();
  delete form.dataset.requestKey;
  for (const [name, fieldValue] of Object.entries(record)) {
    const input = form.elements.namedItem(name);
    if (!input) continue;
    if (input.type === "time") {
      input.value = fieldValue?.slice(11, 16) ?? "";
    } else {
      input.value = input.type === "datetime-local" ? localTime(fieldValue) : fieldValue ?? "";
    }
  }
}

function updateKind() {
  const isDaily = value(shiftForm, "kind") === "daily_total";
  $("#daily-fields").hidden = !isDaily;
  $("#daily-fields").disabled = !isDaily;
  $("#trip-section").hidden = isDaily || activeShiftId === null;
}

function clearError(form) {
  form.querySelector(".form-error")?.remove();
}

function renderShift(record, focus) {
  activeShiftId = record.id ?? null;
  savedShift = record;
  $("#shift-section").hidden = false;
  $("#shift-title").textContent = record.id ? `${record.work_date} 기록 #${record.id}` : "새 기록";
  fill(shiftForm, record);
  clearError(shiftForm);
  shiftForm.elements.namedItem("kind").disabled = Boolean(record.id);
  updateKind();
  tripForm.hidden = true;
  activeTripId = null;
  const list = $("#trip-list");
  list.replaceChildren();
  for (const trip of record.trips ?? []) {
    listItem(list, `${trip.pickup_area} → ${trip.dropoff_area} · ${localTime(trip.pickup_at).replace("T", " ") || "승차 시각 미입력"}`,
      () => openTrip(trip));
  }
  if (focus) $("#shift-title").focus();
}

async function openShift(id, focus) {
  const view = ++shiftView;
  const record = await api("/api/shifts/" + id);
  if (view === shiftView) renderShift(record, focus);
}

function addTollRow(mode, toll = {}) {
  const row = document.createElement("div");
  row.className = "grid toll-row";
  const makeInput = (labelText, key, type, initial) => {
    const label = document.createElement("label");
    label.textContent = labelText;
    const input = document.createElement("input");
    input.type = type;
    input.dataset.toll = key;
    input.value = initial ?? "";
    if (type === "number") input.min = 0;
    if (type === "text") input.maxLength = 80;
    label.append(input);
    row.append(label);
  };
  if (mode === "roads") makeInput("도로 또는 톨게이트", "road", "text", toll.road);
  makeInput(mode === "total" ? "합계 (원)" : "통행료 (원)", "amount", "number", toll.amount);
  if (mode === "roads") {
    row.querySelector('[data-toll="road"]').required = true;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "secondary";
    remove.textContent = "도로 삭제";
    remove.addEventListener("click", () => row.remove());
    row.append(remove);
  } else {
    row.querySelector('[data-toll="amount"]').required = true;
  }
  tollRows.append(row);
}

function setTollMode(mode, tolls = []) {
  tollMode.value = mode;
  tollRows.replaceChildren();
  $("#add-toll").hidden = mode !== "roads";
  if (mode === "none") return;
  for (const toll of tolls.length ? tolls : [{}]) addTollRow(mode, toll);
}

function openTrip(trip = {}) {
  activeTripId = trip.id ?? null;
  savedTrip = trip;
  fill(tripForm, trip);
  $("#trip-day-adjustment").open = false;
  updateTripTimePreview();
  clearError(tripForm);
  const tolls = trip.tolls ?? [];
  setTollMode(tolls.length ? (tolls[0].road ? "roads" : "total") : "none", tolls);
  tripForm.hidden = false;
  $("#trip-title").textContent = trip.id ? "운행 수정" : "운행 추가";
  $("#trip-title").focus();
}

function nextDay(day) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().slice(0, 10);
}

function tripDateTime(key, dayKey, anchor) {
  const time = value(tripForm, key);
  if (!time) return null;
  const dayChoice = value(tripForm, dayKey);
  const original = savedTrip[key];
  if (dayChoice !== "") {
    const day = dayChoice === "0" ? savedShift.work_date : nextDay(savedShift.work_date);
    if (original?.slice(0, 16) === `${day}T${time}`) return original;
    return `${day}T${time}`;
  }
  if (original?.slice(11, 16) === time) return original;
  if (original) return `${original.slice(0, 10)}T${time}`;

  const day = anchor?.slice(0, 10) ?? savedShift.work_date;
  const crossesMidnight = anchor && time < anchor.slice(11, 16)
    && (anchor !== savedShift.started_at || savedShift.ended_at?.slice(0, 10) !== day);
  return `${crossesMidnight ? nextDay(day) : day}T${time}`;
}

function tripTimes() {
  const pickupAt = tripDateTime("pickup_at", "pickup_day", savedShift.started_at);
  const dropoffAt = tripDateTime("dropoff_at", "dropoff_day", pickupAt ?? savedShift.started_at);
  return {pickup_at: pickupAt, dropoff_at: dropoffAt};
}

function updateTripTimePreview() {
  const {pickup_at: pickupAt, dropoff_at: dropoffAt} = tripTimes();
  const show = (dateTime) => dateTime ? dateTime.slice(0, 16).replace("T", " ") : "미입력";
  $("#trip-time-preview").textContent = pickupAt || dropoffAt
    ? `저장될 시각 · 승차 ${show(pickupAt)} / 하차 ${show(dropoffAt)}`
    : `근무일 · ${savedShift.work_date}`;
}

function onSave(form, save) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.submitter;
    if (form.dataset.saving) return;
    form.dataset.saving = "true";
    if (button) button.disabled = true;
    clearError(form);
    try {
      await save();
    } catch (error) {
      const message = document.createElement("p");
      message.className = "form-error";
      message.setAttribute("role", "alert");
      message.textContent = error.message;
      form.append(message);
    } finally {
      delete form.dataset.saving;
      if (button) button.disabled = false;
    }
  });
}

function creationKey(form, existingId) {
  if (existingId) return undefined;
  form.dataset.requestKey ||= crypto.randomUUID();
  return form.dataset.requestKey;
}

const fields = (form, keys, convert) =>
  Object.fromEntries(keys.map((key) => [key, convert(value(form, key))]));

onSave(shiftForm, async () => {
  const view = shiftView;
  const kind = value(shiftForm, "kind");
  const path = activeShiftId ? `/api/shifts/${activeShiftId}` : "/api/shifts";
  const requestKey = creationKey(shiftForm, activeShiftId);
  const result = await api(path, activeShiftId ? "PUT" : "POST", {
    work_date: value(shiftForm, "work_date"),
    kind,
    notes: value(shiftForm, "notes"),
    ...fields(shiftForm, ["started_at", "ended_at"], textOrNull),
    ...fields(shiftForm, shiftCountKeys, numberOrNull),
    ...(kind === "daily_total" ? fields(shiftForm, [...moneyKeys, "passenger_toll"], numberOrNull) : {}),
  }, requestKey);
  status("기록을 저장했습니다.");
  if (view === shiftView) await openShift(result.id, true);
  await loadList();
});

onSave(tripForm, async () => {
  const shiftId = activeShiftId;
  const view = shiftView;
  const path = `/api/shifts/${shiftId}/trips` + (activeTripId ? `/${activeTripId}` : "");
  const tolls = [...tollRows.children].map((row) => ({
    road: textOrNull(row.querySelector('[data-toll="road"]')?.value ?? ""),
    amount: numberOrNull(row.querySelector('[data-toll="amount"]').value),
  }));
  const requestKey = creationKey(tripForm, activeTripId);
  await api(path, activeTripId ? "PUT" : "POST", {
    ...fields(tripForm, ["pickup_area", "dropoff_area"], textOrNull),
    ...tripTimes(),
    ...fields(tripForm, moneyKeys, numberOrNull),
    tolls,
  }, requestKey);
  status("운행을 저장했습니다.");
  if (view === shiftView) await openShift(shiftId, true);
  await loadList();
});

$("#new-shift").addEventListener("click", () => {
  shiftView++;
  renderShift({work_date: todayInSeoul(), kind: "shift"}, true);
});
filterForm.addEventListener("submit", (event) => {
  event.preventDefault();
  run(loadList);
});
$("#clear-filter").addEventListener("click", () => {
  filterForm.reset();
  run(loadList);
});
shiftForm.elements.namedItem("kind").addEventListener("change", updateKind);
$("#new-trip").addEventListener("click", () => openTrip());
$(".time-range").addEventListener("input", updateTripTimePreview);
$("#trip-day-adjustment").addEventListener("change", updateTripTimePreview);
$("#cancel-trip").addEventListener("click", () => {
  tripForm.hidden = true;
  activeTripId = null;
  $("#new-trip").focus();
});
tollMode.addEventListener("change", () => setTollMode(tollMode.value));
$("#add-toll").addEventListener("click", () => addTollRow("roads"));
run(loadList);
