// Shared Frontend Helpers
// Used by Calendar Forecast and Peak Butterfly for DOM access, API POST calls,
// formatting, and drawing 24-hour SVG line charts.

const $ = id => document.getElementById(id);

// Format an hour number as "HH:00" (e.g. 7 -> "07:00")
const hh = hour => String(hour).padStart(2, '0') + ':00';

// Format a number to 2 decimal places
const f1 = value => (+value).toFixed(2);


// Show a normal status message or a red error message in a status element
function say(id, message, isError) {
  const el = $(id);
  el.textContent = message;
  el.className = isError ? 'err' : 'msg';
}


// Send a JSON request to the backend and throw a readable error if it fails
async function call(url, options) {
  const response = await fetch(url, options);
  let data = null;
  try {
    data = await response.json();
  } catch (_) {}

  if (!response.ok) {
    const detail = data && data.detail
      ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
      : response.statusText;
    throw new Error(`${response.status}: ${detail}`);
  }

  return data;
}

const post = (url, body) => call(url, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});


// Draw a 24-hour SVG line chart inside `container`
// series = [{ d: [24 numbers], c: '#color', fill: true/false, dash: true/false }]
// threshold = optional horizontal dashed threshold line in kW
function chart(container, series, threshold) {
  const width = Math.max(300, container.clientWidth);
  const height = width < 450 ? 175 : 200;

  // Chart margins (left, bottom, top, right)
  const padLeft = 38;
  const padBottom = 24;
  const padTop = 10;
  const padRight = 8;

  // Compute y-axis ceiling rounded up to the nearest 0.5 kW
  const allValues = series.flatMap(s => s.d).concat(threshold || 0);
  const maxVal = Math.max(1, Math.ceil(Math.max(...allValues) * 2) / 2);

  // Coordinate converters: hour index (0..23) -> X pixel, kW value -> Y pixel
  const x = hour => padLeft + hour * (width - padLeft - padRight) / 23;
  const y = val => padTop + (height - padTop - padBottom) * (1 - val / maxVal);

  let svg = `<svg class="chart" viewBox="0 0 ${width} ${height}">`;

  // Horizontal grid lines and Y-axis labels
  for (let step = 0; step <= 4; step++) {
    const val = maxVal * step / 4;
    svg += `<line x1="${padLeft}" x2="${width - padRight}" y1="${y(val)}" y2="${y(val)}" stroke="#e2e8f0"/>`;
    svg += `<text x="${padLeft - 4}" y="${y(val) + 4}" font-size="11" text-anchor="end" fill="#64748b">${val.toFixed(1)}</text>`;
  }

  // X-axis hour labels (every 3 hours on desktop, every 6 hours on small screens)
  const hourStep = width < 450 ? 6 : 3;
  for (let hour = 0; hour < 24; hour += hourStep) {
    svg += `<text x="${x(hour)}" y="${height - 8}" font-size="11" text-anchor="middle" fill="#64748b">${hh(hour)}</text>`;
  }

  // Optional dashed threshold line
  if (threshold) {
    svg += `<line x1="${padLeft}" x2="${width - padRight}" y1="${y(threshold)}" y2="${y(threshold)}" stroke="#77818c" stroke-dasharray="5 4"/>`;
  }

  // Draw each data series (optional soft fill + polyline)
  for (const line of series) {
    const points = line.d.map((val, hour) => `${x(hour)},${y(val)}`).join(' ');
    if (line.fill) {
      svg += `<polygon points="${x(0)},${y(0)} ${points} ${x(23)},${y(0)}" fill="${line.c}" opacity=".08"/>`;
    }
    const dashAttr = line.dash ? 'stroke-dasharray="6 4"' : '';
    svg += `<polyline points="${points}" fill="none" stroke="${line.c}" stroke-width="2.5" ${dashAttr}/>`;
  }

  container.innerHTML = svg + '</svg>';
}


// Render color-swatch legend items below a chart
function legend(id, items) {
  $(id).innerHTML = items
    .map(([color, label]) => `<span><i style="background:${color}"></i>${label}</span>`)
    .join('');
}

export { $, post, say, hh, f1, chart, legend };
