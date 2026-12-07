// Regional Comparison Panel
// Compares the user's December 2026 electricity usage and bill against
// their chosen French region and the France national average (loaded from TiDB).

import { bill, usage, euros, subscribe, refresh } from '/shared/monthly.js';

const regionSelect = document.getElementById('region');
const calcButton = document.getElementById('calculate');
const statusEl = document.getElementById('status');

let averages = {};
let waiting = false;


// Fetch regional monthly averages from TiDB via /regional/averages
async function loadAverages() {
  const response = await fetch(WATTWISE_API + '/regional/averages');
  const payload = await response.json().catch(() => null);

  if (!response.ok || !payload || !payload.averages) {
    throw new Error((payload && payload.detail) || 'Could not load regional averages from TiDB.');
  }

  averages = payload.averages;
  calcButton.disabled = false;
  statusEl.textContent = 'Select a region to calculate your estimate.';
}


// Keep the dropdown and clickable SVG map of France in sync
regionSelect.addEventListener('change', () => {
  document.querySelectorAll('.region').forEach(shape => {
    shape.classList.toggle('selected', shape.dataset.regionName === regionSelect.value);
  });
});

document.querySelectorAll('.region').forEach(shape => {
  shape.addEventListener('click', () => {
    regionSelect.value = shape.dataset.regionName;
    regionSelect.dispatchEvent(new Event('change'));
  });
});


const formatUsage = val => (val == null ? '—' : usage(val));
const formatEuros = val => (val == null ? '—' : euros(val));


// Update the comparison cards when shared monthly data arrives
subscribe(value => {
  if (!waiting) return;
  waiting = false;
  calcButton.disabled = false;

  if (value.error) {
    statusEl.textContent = value.error;
    return;
  }

  const userMonthly = value.total;
  const regionAvg = averages[regionSelect.value];
  const franceAvg = averages.France;

  document.getElementById('your-average').textContent = formatUsage(userMonthly);
  document.getElementById('your-bill').textContent = formatEuros(value.price);

  document.getElementById('region-label').textContent = regionSelect.value + ' monthly avg';
  document.getElementById('region-average').textContent = formatUsage(regionAvg);
  document.getElementById('region-bill').textContent = formatEuros(bill(regionAvg));

  document.getElementById('national-average').textContent = formatUsage(franceAvg);
  document.getElementById('national-bill').textContent = formatEuros(bill(franceAvg));

  statusEl.textContent = '';
  try { window.WattWiseNotification?.comparison({ total: userMonthly, region: regionSelect.value, regionAvg, franceAvg, demo: value.demo }); } catch (_) {}
});


// Trigger calculation on form submit
document.getElementById('estimate-form').addEventListener('submit', event => {
  event.preventDefault();
  waiting = true;
  calcButton.disabled = true;
  statusEl.textContent = 'Loading…';
  refresh();
});


// Start loading regional averages right away
calcButton.disabled = true;
loadAverages().catch(error => {
  statusEl.textContent = error.message;
});