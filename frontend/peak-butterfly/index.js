// Peak Butterfly Panel
// Lets users select up to 6 appliances, set their preferred run windows,
// send them to /peak/plan, and view the before-vs-after peak optimization results.

import { $, post, say, f1, chart, legend } from '/shared/dashboard-utils.js';

let catalog = [];            // All appliances loaded from TiDB via /peak/appliances
const selectedIds = new Set();
const escapeName = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));


// ------------------------------------------------------------------------------
// Step 1: Draw the configuration table for currently selected appliances
// ------------------------------------------------------------------------------

function drawConfigTable() {
  const previous = new Map([...document.querySelectorAll('#a-cfg tr[data-id]')].map(row => [row.dataset.id, ['dur','pw','from','to','usual'].map(key => row.querySelector('.' + key).value)]));
  const rows = catalog
    .filter(app => selectedIds.has(app.appliance_id))
    .map(app => `
      <tr data-id="${app.appliance_id}">
        <td>${escapeName(app.appliance_name)}</td>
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
  for (const row of document.querySelectorAll('#a-cfg tr[data-id]')) {
    const values = previous.get(row.dataset.id);
    if (values) ['dur','pw','from','to','usual'].forEach((key, i) => row.querySelector('.' + key).value = values[i]);
  }
}


// ------------------------------------------------------------------------------
// Step 2: Load the appliance buttons from the backend on startup
// ------------------------------------------------------------------------------

fetch(PEAK_API + '/appliances')
  .then(res => { if (!res.ok) throw new Error(`HTTP ${res.status}`); return res.json(); })
  .then(appliances => {
    catalog = appliances;

    $('a-grid').innerHTML = appliances
      .map(app => `
        <button type="button" class="app" aria-pressed="false" data-id="${app.appliance_id}">
          <b>${escapeName(app.appliance_name)}</b>${app.power_w} W · ${app.default_duration_minutes} min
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
    $('a-add').disabled = false;
  })
  .catch(error => say('a-msg', 'Could not load appliances: ' + error.message, true));


// Add custom appliances through the existing database-backed API.
const addForm = $('a-add-form');
let savingAppliance = false;
function toggleAddForm(open) {
  addForm.hidden = !open;
  $('a-add').setAttribute('aria-expanded', String(open));
  if (open) $('a-new-name').focus();
}
function addStatus(message, error = false) {
  $('a-add-msg').hidden = !message;
  say('a-add-msg', message, error);
}
$('a-add').onclick = () => { if (!savingAppliance) { addStatus(''); toggleAddForm(addForm.hidden); } };
$('a-cancel').onclick = () => { if (!savingAppliance) { addForm.reset(); toggleAddForm(false); addStatus(''); } };
addForm.onsubmit = async event => {
  event.preventDefault();
  if (savingAppliance) return;
  const name = $('a-new-name').value.trim();
  const power = Number($('a-new-power').value);
  const duration = Number($('a-new-duration').value);
  const category = $('a-new-category').value.trim();
  if (!name || name.length > 100 || category.length > 100 || !Number.isInteger(power) || power < 1 || power > 2147483647 || !Number.isInteger(duration) || duration < 1 || duration > 1440) {
    return addStatus('Enter a valid name, whole-number power (W), and duration (1–1440 minutes).', true);
  }
  if (catalog.some(app => app.appliance_name.trim().toLowerCase() === name.toLowerCase())) {
    return addStatus('An appliance with that name already exists.', true);
  }
  savingAppliance = true;
  const controls = [...addForm.querySelectorAll('input, button')];
  controls.forEach(el => el.disabled = true);
  $('a-add').disabled = true;
  addStatus('Saving appliance…');
  try {
    const created = await post(PEAK_API + '/appliances', {
      appliance_name: name, power_w: power, default_duration_minutes: duration, category: category || null
    });
    if (!created || !Number.isInteger(created.appliance_id) || created.appliance_id <= 0 || typeof created.appliance_name !== 'string' || !Number.isInteger(created.power_w) || !Number.isInteger(created.default_duration_minutes)) {
      throw new Error('Unexpected save response; reload the catalog before retrying.');
    }
    if (!catalog.some(app => app.appliance_id === created.appliance_id)) {
      catalog.push(created);
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'app';
      button.dataset.id = String(created.appliance_id);
      button.setAttribute('aria-pressed', 'false');
      const title = document.createElement('b');
      title.textContent = created.appliance_name;
      button.append(title, `${created.power_w} W · ${created.default_duration_minutes} min`);
      $('a-grid').append(button);
    }
    addForm.reset();
    toggleAddForm(false);
    addStatus('Appliance saved to the database and ready to select.');
  } catch (error) {
    addStatus('Could not confirm appliance save: ' + error.message, true);
  } finally {
    savingAppliance = false;
    controls.forEach(el => el.disabled = false);
    $('a-add').disabled = false;
  }
};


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
    // Always schedule for today's date (independent of the Calendar Forecast date picker)
    const planDate = new Date().toISOString().slice(0, 10);

    const thresholdVal = ($('f-thr') && +$('f-thr').value > 0)
      ? +$('f-thr').value
      : null;

    const payload = { date: planDate, mode, appliances };
    if (thresholdVal !== null) {
      payload.threshold_kw = thresholdVal;
    }

    const result = await post(PEAK_API + '/plan', payload);
    renderResults(result);
    try { window.WattWiseNotification?.peak(result, planDate); } catch (_) {}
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
          <td>${escapeName(app.appliance_name)}</td>
          <td>${app.recommended_start} – ${app.recommended_end}</td>
          <td>${app.duration_minutes} min</td>
          <td>${app.power_w} W</td>
          <td>${f1(app.energy_kwh)} kWh</td>
        </tr>
      `)
      .join('');
}
