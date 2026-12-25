const $ = (selector) => document.querySelector(selector);
const won = (amount) => `${new Intl.NumberFormat("ko-KR").format(amount)}원`;
const clock = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
let data = null;
let scenario = null;
let log = null;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function show(id) {
  for (const section of ["recommendation", "progress", "result"]) $("#" + section).hidden = section !== id;
}

const actionName = ({kind, area}) => ({
  wait: `${area}에서 대기`, move: `${area}으로 이동`, return: `${area}으로 복귀`,
})[kind];
const usesHistory = () => scenario.basis === "history";

function parts(candidate) {
  const list = [candidate.move_minutes ? `이동 ${candidate.move_minutes}분` : "이동 없음"];
  if (usesHistory()) list.push(`대기 약 ${candidate.wait_minutes}분`);
  if (candidate.toll) list.push(`통행료 ${won(candidate.toll)}`);
  return list.join(" · ");
}

function reason() {
  const [best, next] = scenario.candidates;
  if (!usesHistory()) {
    return `대기 기록이 ${data.assumptions.min_samples}건보다 적은 후보가 있어 이동 시간과 비용만 비교했습니다. 도착 후 얼마나 기다릴지는 알 수 없습니다.`;
  }
  const minutes = next.minutes - best.minutes;
  const time = minutes > 0 ? `다음 승차까지 약 ${minutes}분 빠르고` : minutes < 0
    ? `다음 승차는 약 ${-minutes}분 늦지만` : "다음 승차까지 걸리는 시간은 같고";
  const gain = next.cost - best.cost;
  const close = gain < best.cost * 0.05 ? " 차이가 작아 어느 쪽을 골라도 비슷합니다." : "";
  return `2순위 ${next.area}보다 ${time}, 시간과 비용을 합치면 ${won(gain)} 유리합니다.${close}`;
}

function renderCandidate(candidate, index, longest) {
  const row = element("li");
  const head = element("div", undefined, "candidate-head");
  head.append(element("strong", actionName(candidate)));
  if (index === 0) {
    head.append(element("span", "추천", "picked"));
  } else {
    const pick = element("button", "선택", "secondary");
    pick.type = "button";
    pick.setAttribute("aria-label", `${actionName(candidate)} 선택`);
    pick.addEventListener("click", () => choose(index));
    head.append(pick);
  }
  const bar = element("div", undefined, "bar");
  bar.setAttribute("aria-hidden", "true");
  const segments = [[candidate.move_minutes, ""], [usesHistory() ? candidate.wait_minutes : 0, "waiting"]];
  for (const [minutes, className] of segments) {
    if (!minutes) continue;
    const segment = element("span", undefined, className);
    segment.style.width = `${minutes / longest * 100}%`;
    bar.append(segment);
  }
  const history = candidate.samples ? `대기 기록 ${candidate.samples}건` : "대기 기록 없음";
  row.append(head, bar, element("p", `합계 약 ${candidate.minutes}분 · 환산 비용 ${won(candidate.cost)}`),
    element("p", `${parts(candidate)} · ${history}`, "situation"));
  return row;
}

function renderScenario() {
  const best = scenario.candidates[0];
  $("#situation").textContent = `${scenario.time} · ${scenario.place}에서 하차`;
  $("#best-action").textContent = actionName(best);
  $("#best-total").textContent = usesHistory()
    ? `다음 승차까지 약 ${best.minutes}분` : `이동 약 ${best.minutes}분 · 대기 시간은 알 수 없음`;
  $("#best-parts").textContent = usesHistory()
    ? `${parts(best)} · 비슷한 시간대 대기 기록 ${best.samples}건` : best.toll ? `통행료 ${won(best.toll)}` : "통행료 없음";
  $("#best-reason").textContent = reason();
  $("#legend").replaceChildren(element("span", "이동", "key"),
    ...(usesHistory() ? [element("span", "예상 대기", "key waiting")] : []));
  const longest = Math.max(...scenario.candidates.map((candidate) => candidate.minutes));
  $("#candidates").replaceChildren(
    ...scenario.candidates.map((candidate, index) => renderCandidate(candidate, index, longest)));
  const {hourly_value: hourly, cost_per_km: perKm, min_samples: samples} = data.assumptions;
  $("#method").textContent = `환산 비용 = 걸리는 시간 × 시간당 ${won(hourly)} + 거리 × km당 ${won(perKm)} + 통행료. `
    + `환산 비용이 가장 낮은 후보를 추천합니다. 대기 기록이 ${samples}건 미만인 후보가 있으면 모든 후보를 이동 시간과 비용으로만 비교합니다. `
    + "시간당 금액, km당 비용, 최소 건수는 아직 확정하지 않은 가정값입니다.";
  show("recommendation");
}

function choose(index) {
  const chosen = scenario.candidates[index];
  log = {chosen, followed: index === 0, events: [["선택", new Date()]]};
  $("#progress-choice").textContent = index === 0 ? "추천대로 선택함" : "추천과 다르게 선택함";
  showProgress(chosen.kind === "wait");
  $("#undo").hidden = false;
}

function showProgress(waiting) {
  $("#progress-title").textContent = waiting ? `${log.chosen.area}에서 대기 중` : `${log.chosen.area}으로 이동 중`;
  $("#progress-help").textContent = waiting
    ? "배차를 받거나 쉬러 갈 때 한 번만 누르세요."
    : "도착해서 정차한 뒤 누르세요. 가는 길에 배차를 받았다면 배차 받음을 누르세요.";
  $("#arrive").hidden = waiting;
  $("#dispatched").classList.toggle("secondary", !waiting);
  show("progress");
  $("#progress-title").focus();
}

function evaluation(outcome) {
  if (outcome !== "배차") return "대기 시간 계산에서 제외";
  const waited = log.chosen.kind === "wait" || log.events.some(([name]) => name === "대기 시작");
  if (!waited) return "이동 중 배차로 기록, 대기 시간 없음";
  return usesHistory() ? "예상 대기 시간과 실제 대기 시간을 비교" : "실제 대기 시간을 이 지역 기록에 추가";
}

function finish(outcome) {
  log.events.push([outcome, new Date()]);
  const rows = [
    ["상황", `${scenario.time} · ${scenario.place}`],
    ["추천", actionName(scenario.candidates[0])],
    ["선택", `${actionName(log.chosen)} (${log.followed ? "추천과 같음" : "추천과 다름"})`],
    ...log.events.map(([name, at]) => [`${name} 시각`, clock.format(at)]),
    ["평가", evaluation(outcome)],
  ];
  $("#record").replaceChildren(...rows.flatMap(([name, text]) => [element("dt", name), element("dd", text)]));
  show("result");
  $("#result-title").focus();
}

function backToChoices() {
  renderScenario();
  $("#best-action").focus();
}

async function load() {
  $("#retry").hidden = true;
  $("#load-status").hidden = false;
  $("#load-status").textContent = "추천을 불러오는 중…";
  try {
    const response = await fetch("/api/demo/recommendations");
    if (!response.ok) throw new Error();
    data = await response.json();
  } catch {
    $("#load-status").textContent = "추천을 불러오지 못했습니다. 연결을 확인하고 다시 시도하세요.";
    $("#retry").hidden = false;
    return;
  }
  $("#load-status").hidden = true;
  for (const item of data.scenarios) {
    const label = element("label");
    const input = element("input");
    input.type = "radio";
    input.name = "scenario";
    input.checked = item === data.scenarios[0];
    input.addEventListener("change", () => {
      scenario = item;
      renderScenario();
    });
    label.append(input, element("span", item.label));
    $("#scenarios").append(label);
  }
  $("#scenarios").disabled = false;
  scenario = data.scenarios[0];
  renderScenario();
}

$("#accept").addEventListener("click", () => choose(0));
$("#arrive").addEventListener("click", () => {
  log.events.push(["대기 시작", new Date()]);
  $("#undo").hidden = true;
  showProgress(true);
});
$("#dispatched").addEventListener("click", () => finish("배차"));
$("#stop").addEventListener("click", () => finish("중단"));
$("#undo").addEventListener("click", backToChoices);
$("#restart").addEventListener("click", backToChoices);
$("#retry").addEventListener("click", load);
load();
