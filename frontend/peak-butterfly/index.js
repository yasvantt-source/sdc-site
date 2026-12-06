// Peak Butterfly Panel
// Lets users select up to 6 appliances, set their preferred run windows,
// send them to /peak/plan, and view the before-vs-after peak optimization results.

import { $, post, say, f1, chart, legend } from '/shared/dashboard-utils.js';

let catalog = [];            // All appliances loaded from TiDB via /peak/appliances
const selectedIds = new Set();


// ------------------------------------------------------------------------------
// Step 1: Draw the configuration table for currently selected appliances
// ------------------------------------------------------------------------------

function drawConfigTable() {
  const rows = catalog
    .filter(app => selectedIds.has(app.appliance_id))
    .map(app => `
      <tr data-id="${app.appliance_id}">
        <td>${app.appliance_name}</td>
        <td><input type="number" class="dur" value="${app.default_duration_minutes}" min="1" max="1440"></td>
        <td><input type="number" class="pw" value="${app.power_w}" min="1"></td>
        <td><input type="number" class="from" value="6" min="0" max="23"></td>
        <td><input type="number" class="to" value="22" min="1" max="24"></td>
        <td><input type="number" class="usual" placeholder="opt." min="0" max="23"></td>
      </tr>
    `)
    .join('');

  $('a-cfg').innerHTML = rows
    ? `<table class="cfg">
         <tr>
           <th>Appliance</th><th>Minutes</th><th>Power W</th>
           <th>Earliest h</th><th>Latest finish h</th><th>Usual start h</th>
         </tr>
         ${rows}
       </table>`
    : '';
}


// ------------------------------------------------------------------------------
// Step 2: Load the appliance buttons from the backend on startup
// ------------------------------------------------------------------------------

fetch(PEAK_API + '/appliances')
  .then(res => res.json())
  .then(appliances => {
    catalog = appliances;

    $('a-grid').innerHTML = appliances
      .map(app => `
        <button type="button" class="app" aria-pressed="false" data-id="${app.appliance_id}">
          <b>${app.appliance_name}</b>${app.power_w} W · ${app.default_duration_minutes} min
        </button>
      `)
      .join('');

    // Toggle appliance selection when clicked (maximum 6 appliances)
    $('a-grid').onclick = event => {
      const btn = event.target.closest('.app');
      if (!btn) return;

      const id = +btn.dataset.id;
      if (selectedIds.has(id)) {
        selectedIds.delete(id);
      } else if (selectedIds.size < 6) {
        selectedIds.add(id);
      }

      btn.setAttribute('aria-pressed', String(selectedIds.has(id)));
      drawConfigTable();
    };

    drawConfigTable();
  })
  .catch(error => say('a-msg', 'Could not load appliances: ' + error.message, true));


// ------------------------------------------------------------------------------
// Step 3: Submit the selected appliances to /peak/plan
// ------------------------------------------------------------------------------

$('a-go').onclick = async () => {
  const rows = [...document.querySelectorAll('#a-cfg tr[data-id]')];
  if (!rows.length) {
    return say('a-msg', 'Select at least one appliance.', true);
  }

  // Check whether the user filled in "Usual start h" (reschedule mode vs new mode)
  const usualHours = rows.map(row => row.querySelector('.usual').value);
  const filledCount = usualHours.filter(v => v !== '').length;

  if (filledCount > 0 && filledCount < rows.length) {
    return say('a-msg', 'Fill "Usual start h" for all selected appliances, or leave all blank.', true);
  }

  const mode = filledCount > 0 ? 'reschedule' : 'new';

  const appliances = rows.map(row => {
    const app = catalog.find(item => item.appliance_id === +row.dataset.id);
    const duration = +row.querySelector('.dur').value;
    const power = +row.querySelector('.pw').value;

    const entry = {
      appliance_id: app.appliance_id,
      earliest_hour: +row.querySelector('.from').value,
      latest_hour: +row.querySelector('.to').value,
    };

    if (mode === 'reschedule') {
      entry.original_start_hour = +row.querySelector('.usual').value;
    } else {
      if (duration !== app.default_duration_minutes) entry.duration_minutes = duration;
      if (power !== app.power_w) entry.power_w = power;
    }

    return entry;
  });

  say('a-msg', 'Loading…');
  $('a-go').disabled = true;

  try {
    const planDate = ($('f-date') && $('f-date').value)
      ? $('f-date').value
      : new Date().toISOString().slice(0, 10);

    const thresholdVal = ($('f-thr') && +$('f-thr').value > 0)
      ? +$('f-thr').value
      : null;

    const payload = { date: planDate, mode, appliances };
    if (thresholdVal !== null) {
      payload.threshold_kw = thresholdVal;
    }

    const result = await post(PEAK_API + '/plan', payload);
    renderResults(result);
    say('a-msg', '');
  } catch (error) {
    say('a-msg', 'Scheduling failed: ' + error.message, true);
  } finally {
    $('a-go').disabled = false;
  }
};


// ------------------------------------------------------------------------------
// Step 4: Render optimization chart, KPIs, and recommended schedule table
// ------------------------------------------------------------------------------

function renderResults(data) {
  const reduction = data.peak_reduction_kw;
  const badgeClass = reduction > 0 ? 'good' : reduction < 0 ? 'bad' : '';

  $('r-kpis').innerHTML = `
    <div class="kpi">Original peak<b>${f1(data.original.maximum_kw)} kW</b></div>
    <div class="kpi">Optimized peak<b>${f1(data.planned.maximum_kw)} kW</b></div>
    <div class="kpi ${badgeClass}">Peak ${reduction >= 0 ? 'reduction' : 'increase'}<b>${f1(Math.abs(reduction))} kW</b></div>
    <div class="kpi">Appliance energy<b>${f1(data.selected_appliance_energy_kwh)} kWh</b></div>
  `;

  const beforeLabel = data.mode === 'reschedule'
    ? 'Before scheduling (forecast + appliances)'
    : 'Forecast only';

  chart(
    $('r-chart'),
    [
      { d: data.hourly.map(h => h.original_kw), c: '#ac745a', fill: true },
      { d: data.hourly.map(h => h.planned_kw), c: '#3c7c72', fill: true },
    ],
    data.threshold_kw
  );

  legend('r-legend', [
    ['#ac745a', beforeLabel],
    ['#3c7c72', 'After scheduling (optimized)'],
    ['#77818c', `Threshold ${f1(data.threshold_kw)} kW`],
  ]);

  $('r-table').innerHTML =
    '<tr><th>Appliance</th><th>Recommended time</th><th>Duration</th><th>Power</th><th>Energy</th></tr>' +
    data.appliances
      .map(app => `
        <tr>
          <td>${app.appliance_name}</td>
          <td>${app.recommended_start} – ${app.recommended_end}</td>
          <td>${app.duration_minutes} min</td>
          <td>${app.power_w} W</td>
          <td>${f1(app.energy_kwh)} kWh</td>
        </tr>
      `)
      .join('');
}
