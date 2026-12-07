// Shared Monthly Usage Store (December 2026)
// Fetches the 31 daily totals from /monthly/december once and shares the result
// with Bill Calculator, Regional Comparison, and Supplier Comparison.

// Standard French tariff estimate: €15.86 fixed monthly charge + €0.2001/kWh
export const bill = kwh => (kwh == null ? null : 15.86 + kwh * 0.2001);
export const usage = kwh => kwh.toFixed(2) + ' kWh';
export const euros = amount => '€' + amount.toFixed(2);


// Count how many days of December 2026 have passed so far (Paris time, 0..31)
export function completedDays(now = new Date()) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Paris',
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
  }).formatToParts(now);

  const d = Object.fromEntries(parts.map(p => [p.type, Number(p.value)]));
  const diffDays = (Date.UTC(d.year, d.month - 1, d.day) - Date.UTC(2026, 11, 1)) / 86400000;
  return Math.max(0, Math.min(31, diffDays));
}


// Call the backend endpoint for December 2026 daily totals
async function fetchDecemberDays(completedCount) {
  const url = WATTWISE_API + '/monthly/december?completed=' + completedCount;
  const response = await fetch(url, { cache: 'no-store' });
  const data = await response.json();

  if (!response.ok) {
    throw new Error(data.detail || 'Monthly data unavailable.');
  }
  return data;
}


// Simple subscriber pattern so multiple panels can share one API fetch
let pendingRequest = null;
let lastCompletedCount = null;
const listeners = new Set();

export function subscribe(callback) {
  listeners.add(callback);
  return () => listeners.delete(callback);
}

export async function refresh() {
  const count = completedDays();

  if (!pendingRequest || lastCompletedCount !== count) {
    lastCompletedCount = count;
    pendingRequest = fetchDecemberDays(count);
  }

  try {
    const { days, demo } = await pendingRequest;
    if (count !== lastCompletedCount) return;

    if (days.length !== 31 || !days.every(x => Number.isFinite(x) && x >= 0)) {
      throw new Error('Incomplete December readings.');
    }

    const sum = arr => arr.reduce((a, b) => a + b, 0);
    const recorded = sum(days.slice(0, count));
    const predicted = sum(days.slice(count));
    const total = recorded + predicted;

    for (const callback of listeners) {
      callback({ total, price: bill(total), count, demo });
    }
  } catch (error) {
    if (count !== lastCompletedCount) return;
    pendingRequest = null;
    for (const callback of listeners) {
      callback({ error: error.message });
    }
  }
}


// Automatically refresh if the calendar date rolls over while the tab is open
setInterval(() => {
  if (pendingRequest && completedDays() !== lastCompletedCount) refresh();
}, 30000);

document.addEventListener('visibilitychange', () => {
  if (!document.hidden && pendingRequest && completedDays() !== lastCompletedCount) refresh();
});