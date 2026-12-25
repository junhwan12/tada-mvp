const $ = (selector) => document.querySelector(selector);
const shiftForm = $("#shift-form");
const tripForm = $("#trip-form");
const filterForm = $("#filter");
const tollMode = $("#toll-mode");
const tollRows = $("#toll-rows");
const placeControls = [...tripForm.querySelectorAll("[data-place]")];
const routeButton = $("#estimate-route");
const routeOutput = $("#route-estimate");
const seoulClock = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", dateStyle: "short", timeStyle: "short",
});
const koreanNumber = new Intl.NumberFormat("ko-KR", {maximumFractionDigits: 1});
const moneyKeys = ["fare", "app_total", "tip", "extra_fee"];
const shiftCountKeys = ["app_trip_count", "satisfied_count", "dissatisfied_count", "personal_toll"];
let activeShiftId = null;
let activeTripId = null;
let savedShift = null;
let savedTrip = null;
let shiftView = 0;
let listView = 0;
let mapView = null;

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
  $("#delete-shift").hidden = !record.id;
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
  resetMapView();
  $("#trip-day-adjustment").open = false;
  updateTripTimePreview();
  clearError(tripForm);
  const tolls = trip.tolls ?? [];
  setTollMode(tolls.length ? (tolls[0].road ? "roads" : "total") : "none", tolls);
  tripForm.hidden = false;
  $("#delete-trip").hidden = !trip.id;
  $("#trip-title").textContent = trip.id ? "운행 수정" : "운행 추가";
  $("#trip-title").focus();
}

const tripTimes = () => datedTrip(
  Object.fromEntries(["pickup_at", "dropoff_at", "pickup_day", "dropoff_day"].map((key) => [key, value(tripForm, key)])),
  savedTrip, savedShift,
);

function updateTripTimePreview() {
  const {pickup_at: pickupAt, dropoff_at: dropoffAt} = tripTimes();
  const show = (dateTime) => dateTime ? dateTime.slice(0, 16).replace("T", " ") : "미입력";
  $("#trip-time-preview").textContent = pickupAt || dropoffAt
    ? `저장될 시각 · 승차 ${show(pickupAt)} / 하차 ${show(dropoffAt)}`
    : `근무일 · ${savedShift.work_date}`;
  const automatic = pickupAt && !value(tripForm, "pickup_day") && !savedTrip.pickup_at;
  $("#trip-time-warning").hidden = Boolean(savedShift.started_at) || !automatic;
  showEstimate();
}

function resetMapView() {
  mapView = {points: {}, searches: {}, estimate: null, revision: 0};
  routeButton.disabled = false;
  routeOutput.textContent = "";
  for (const control of placeControls) {
    control.querySelector("[data-search]").disabled = false;
    control.querySelector("[data-feedback]").textContent = "";
    control.querySelector("[data-results]").replaceChildren();
  }
}

function invalidateEstimate() {
  mapView.revision++;
  mapView.estimate = null;
  routeOutput.textContent = "";
}

function bindPlaceSearch(control) {
  const key = control.dataset.place;
  const input = tripForm.elements.namedItem(key);
  const search = control.querySelector("[data-search]");
  const feedback = control.querySelector("[data-feedback]");
  const results = control.querySelector("[data-results]");
  input.addEventListener("input", () => {
    delete mapView.points[key];
    delete mapView.searches[key];
    search.disabled = false;
    feedback.textContent = "";
    results.replaceChildren();
    invalidateEstimate();
  });
  search.addEventListener("click", async () => {
    const query = input.value.trim();
    if (!query) {
      feedback.textContent = "검색할 장소 이름을 입력하세요.";
      input.focus();
      return;
    }
    const view = mapView;
    const request = Symbol();
    view.searches[key] = request;
    const current = () => view === mapView && view.searches[key] === request && !tripForm.hidden;
    search.disabled = true;
    results.replaceChildren();
    feedback.textContent = "검색 중…";
    try {
      const places = await api("/api/maps/places", "POST", {query});
      if (!current()) return;
      feedback.textContent = places.length ? "장소를 선택하세요." : "검색 결과가 없습니다.";
      for (const place of places) {
        const label = place.address ? `${place.title} · ${place.address}` : place.title;
        listItem(results, label, () => {
          input.value = place.title;
          view.points[key] = place.point;
          results.replaceChildren();
          feedback.textContent = `선택 · ${place.title}`;
          if (key === "pickup_area") {
            tripForm.elements.namedItem("pickup_district").value = place.district ?? "";
            if (!place.district) feedback.textContent += " · 서울 주소가 아닙니다. 승차 장소를 확인하세요.";
          }
          invalidateEstimate();
          input.focus();
        });
      }
    } catch (error) {
      if (current()) feedback.textContent = error.message;
    } finally {
      if (current()) search.disabled = false;
    }
  });
}

function showEstimate() {
  const result = mapView?.estimate;
  if (!result) return;
  const {pickup_at: pickup, dropoff_at: dropoff} = tripTimes();
  const at = (dateTime) => Date.parse(dateTime.length === 16 ? `${dateTime}:00+09:00` : dateTime);
  const actual = pickup && dropoff ? at(dropoff) - at(pickup) : null;
  const minutes = (ms) => Math.round(ms / 60000);
  const lines = [
    `네이버 조회 시점 예상 ${minutes(result.duration_ms)}분 · ${koreanNumber.format(result.distance_m / 1000)}km · 통행료 ${koreanNumber.format(result.toll_fare)}원`,
    `조회 시각 ${seoulClock.format(new Date(result.queried_at))} (한국시간)`,
  ];
  if (actual === null) {
    lines.push("승차·하차 시각을 입력하면 실제 시간과 비교할 수 있습니다.");
  } else if (Number.isFinite(actual) && actual >= 0) {
    const difference = minutes(actual - result.duration_ms);
    lines.push(`실제 ${minutes(actual)}분 · 실제−예상 ${difference > 0 ? "+" : ""}${difference}분`);
  } else {
    lines.push("실제 운행을 비교하려면 승차·하차 날짜와 시각을 확인하세요.");
  }
  routeOutput.textContent = lines.join("\n");
}

routeButton.addEventListener("click", async () => {
  const view = mapView;
  const {pickup_area: origin, dropoff_area: destination} = view.points;
  if (!origin || !destination) {
    routeOutput.textContent = "검색 결과에서 승차와 하차 장소를 각각 선택하세요.";
    return;
  }
  const revision = view.revision;
  const current = () => view === mapView && revision === view.revision && !tripForm.hidden;
  view.estimate = null;
  routeButton.disabled = true;
  routeOutput.textContent = "경로 조회 중…";
  try {
    const result = await api("/api/maps/route", "POST", {origin, destination});
    if (!current()) return;
    view.estimate = result;
    showEstimate();
  } catch (error) {
    if (current()) routeOutput.textContent = error.message;
  } finally {
    if (view === mapView) routeButton.disabled = false;
  }
});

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
    ...fields(tripForm, ["pickup_district", "pickup_area", "dropoff_area"], textOrNull),
    ...tripTimes(),
    ...fields(tripForm, moneyKeys, numberOrNull),
    tolls,
  }, requestKey);
  status("운행을 저장했습니다.");
  if (view === shiftView) await openShift(shiftId, true);
  await loadList();
});

function onDelete(button, question, remove) {
  button.addEventListener("click", () => run(async () => {
    if (!confirm(question())) return;
    button.disabled = true;
    try {
      await remove();
    } finally {
      button.disabled = false;
    }
  }));
}

onDelete($("#delete-shift"), () => {
  const trips = savedShift.trips?.length ?? 0;
  return `${savedShift.work_date} 기록 #${activeShiftId}을 삭제할까요?`
    + (trips ? ` 등록한 상세 운행 ${trips}건도 함께 삭제됩니다.` : "") + " 되돌릴 수 없습니다.";
}, async () => {
  await api(`/api/shifts/${activeShiftId}`, "DELETE");
  shiftView++;
  activeShiftId = null;
  $("#shift-section").hidden = true;
  status("기록을 삭제했습니다.");
  await loadList();
  $("#new-shift").focus();
});

onDelete($("#delete-trip"), () =>
  `${savedTrip.pickup_area} → ${savedTrip.dropoff_area} 운행을 삭제할까요? 되돌릴 수 없습니다.`,
async () => {
  const shiftId = activeShiftId;
  await api(`/api/shifts/${shiftId}/trips/${activeTripId}`, "DELETE");
  status("운행을 삭제했습니다.");
  await openShift(shiftId, true);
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
placeControls.forEach(bindPlaceSearch);
run(loadList);
