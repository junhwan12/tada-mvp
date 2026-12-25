// Turns the clock times of the trip form into dated times. Shared with tests/trip-time.test.js.
function nextDay(day) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().slice(0, 10);
}

// `day` is "" (automatic), "0" (work date) or "1" (the day after).
function datedTime({time, day, original, anchor, shift}) {
  if (!time) return null;
  const keep = (date) => original?.slice(0, 16) === `${date}T${time}` ? original : `${date}T${time}`;
  if (day) return keep(day === "0" ? shift.work_date : nextDay(shift.work_date));
  const unchanged = original?.slice(11, 16) === time;
  if (unchanged && (!anchor || original.slice(0, 16) >= anchor.slice(0, 16))) return original;

  // Without a shift start or a pickup to count from, keep the date chosen earlier.
  const from = anchor?.slice(0, 10) ?? original?.slice(0, 10) ?? shift.work_date;
  const crossesMidnight = anchor && time < anchor.slice(11, 16)
    && (anchor !== shift.started_at || shift.ended_at?.slice(0, 10) !== from);
  return keep(crossesMidnight ? nextDay(from) : from);
}

function datedTrip(input, saved, shift) {
  const pickup = datedTime({
    time: input.pickup_at, day: input.pickup_day, original: saved.pickup_at, anchor: shift.started_at, shift,
  });
  const dropoff = datedTime({
    time: input.dropoff_at, day: input.dropoff_day, original: saved.dropoff_at,
    anchor: pickup ?? shift.started_at, shift,
  });
  return {pickup_at: pickup, dropoff_at: dropoff};
}

if (typeof module !== "undefined") module.exports = {datedTrip};
