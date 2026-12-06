// Floating Supplier Comparison Modal (balance-scale tab)
// Takes the user's December 2026 monthly kWh and sends it to /suppliers/compare
// to rank French electricity suppliers from cheapest to most expensive.

import { subscribe, refresh } from '/shared/monthly.js';

const API_BASE = typeof SUPPLIER_API !== 'undefined' ? SUPPLIER_API : '/suppliers';
const money = new Intl.NumberFormat('en-IE', { style: 'currency', currency: 'EUR' });

// Load and attach the floating button + modal HTML
const response = await fetch(new URL('./panel.html', import.meta.url));
if (!response.ok) {
  throw new Error('Could not load the alternative suppliers panel.');
}
document.body.insertAdjacentHTML('beforeend', await response.text());

const get = id => document.getElementById('supplier-' + id);
const dialog = get('window');
const compareBtn = get('go');
const statusEl = get('status');
const errorEl = get('error');
const tableWrap = get('table-wrap');
const rowsEl = get('rows');
let waiting = false;


function escapeHtml(text) {
  return String(text)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}


function sourceBadgeClass(source) {
  const text = String(source || '').toLowerCase();
  if (text.includes('wind')) return 'wind';
  if (text.includes('hydro')) return 'hydro';
  if (text.includes('solar')) return 'solar';
  if (text.includes('nuclear')) return 'nuclear';
  return 'other';
}


function formatUnitPrice(price) {
  return '€' + Number(price).toFixed(4);
}


function renderComparison(data) {
  const suppliers = Array.isArray(data.suppliers) ? data.suppliers : [];
  if (!suppliers.length) {
    tableWrap.hidden = true;
    statusEl.textContent = 'No supplier tariff records returned.';
    return;
  }

  rowsEl.innerHTML = suppliers
    .map((supplier, index) => {
      const isCheapest = index === 0;
      const badgeClass = sourceBadgeClass(supplier.major_energy_source);

      return `
        <tr class="${isCheapest ? 'is-cheapest' : ''}">
          <td class="supplier-name-cell">
            ${escapeHtml(supplier.supplier_name)}
            ${isCheapest ? '<span class="cheapest-tag">Lowest</span>' : ''}
          </td>
          <td>
            <span class="source-badge ${badgeClass}">${escapeHtml(supplier.major_energy_source)}</span>
          </td>
          <td class="num">${money.format(supplier.monthly_subscription)}</td>
          <td class="num">${formatUnitPrice(supplier.price_per_kwh)}</td>
          <td class="num bill-cell">${money.format(supplier.estimated_monthly_bill)}</td>
        </tr>
      `;
    })
    .join('');

  tableWrap.hidden = false;
  statusEl.textContent = '';
}


function resetModal() {
  waiting = false;
  compareBtn.disabled = false;
  statusEl.textContent = '';
  errorEl.textContent = '';
  rowsEl.innerHTML = '';
  tableWrap.hidden = true;
}


get('tab').onclick = () => {
  resetModal();
  dialog.showModal();
};

dialog.addEventListener('close', resetModal);

dialog.onclick = event => {
  const box = dialog.getBoundingClientRect();
  const clickedOutside =
    event.clientX < box.left || event.clientX > box.right ||
    event.clientY < box.top || event.clientY > box.bottom;

  if (event.target === dialog && clickedOutside) {
    dialog.close();
  }
};


// Once monthly kWh is ready, ask /suppliers/compare to rank all suppliers
subscribe(async value => {
  if (!waiting || !dialog.open) return;
  waiting = false;

  try {
    if (value.error) {
      throw new Error(value.error);
    }

    const monthlyKwh = Number(value.total.toFixed(2));
    const url = `${API_BASE}/compare?monthly_kwh=${encodeURIComponent(monthlyKwh)}`;
    const res = await fetch(url);

    let payload = null;
    try {
      payload = await res.json();
    } catch (_) {}

    if (!res.ok) {
      const detail = payload && payload.detail
        ? (typeof payload.detail === 'string' ? payload.detail : JSON.stringify(payload.detail))
        : res.statusText;
      throw new Error(detail || 'Failed to load supplier comparison.');
    }

    if (!dialog.open) return;
    renderComparison(payload);
  } catch (error) {
    tableWrap.hidden = true;
    statusEl.textContent = '';
    errorEl.textContent = error instanceof TypeError
      ? 'Could not reach the supplier comparison API. Make sure the FastAPI server is running.'
      : error.message;
  } finally {
    compareBtn.disabled = false;
  }
});


compareBtn.onclick = () => {
  errorEl.textContent = '';
  statusEl.textContent = 'Comparing suppliers…';
  compareBtn.disabled = true;
  waiting = true;
  refresh();
};
