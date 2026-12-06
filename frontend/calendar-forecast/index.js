// Calendar Forecast Panel
// Sends the chosen date and peak threshold to the backend, draws the 24-hour
// forecast curve (plus holiday/weekend scenario if applicable), and shows KPIs.

import { $, post, say, hh, f1, chart, legend } from '/shared/dashboard-utils.js';

let forecast = null;  // Stores the latest 24 hourly kW values


async function runForecast() {
  const selectedDate = $('f-date').value;
  const threshold = +$('f-thr').value;

  if (!selectedDate) {
    return say('f-msg', 'Pick a date.', true);
  }

  try { window.WattWiseNotification?.forecastPending(selectedDate); } catch (_) {}
  say('f-msg', 'Loading…');
  $('f-go').disabled = true;

  try {
    let baseline = null;
    let scenario = null;
    let summary = {};

    // First try the full endpoint (Render ML forecast + French holiday/weekend scenario)
    try {
      const data = await post(WATTWISE_API + '/forecast-by-date-with-scenario', {
        selected_date: selectedDate,
        threshold_kw: threshold,
      });

      baseline = data.baseline_kw;
      scenario = data.scenario_kw;
      summary = {
        energy: data.baseline_metrics.daily_energy_kwh,
        peak: data.baseline_metrics.peak_demand_kw,
        hour: data.baseline_metrics.peak_hour,
        risk: data.baseline_peak_risk.risk_assessment.risk_level,
        category: data.day_category,
        peakDiff: data.comparison.peak_demand_difference_kw,
      };
    } catch (_) {
      // Fallback: if holiday scenario is unavailable, still show the plain ML forecast
      const data = await post(WATTWISE_API + '/forecast-by-date', {
        selected_date: selectedDate,
        threshold_kw: threshold,
      });

      baseline = data.forecast.map(point => point.predicted_power_kw);
      const maxPeak = Math.max(...baseline);
      summary = {
        energy: baseline.reduce((a, b) => a + b, 0),
        peak: maxPeak,
        hour: baseline.indexOf(maxPeak),
        risk: data.risk_assessment.risk_level,
        category: '-',
        peakDiff: null,
      };
    }

    forecast = baseline.map(v => +(+v).toFixed(4));

    // Draw the 24-hour chart and legend
    const chartSeries = [{ d: baseline, c: '#62639b', fill: true }];
    if (scenario) {
      chartSeries.push({ d: scenario, c: '#b37e52', dash: true });
    }
    chart($('f-chart'), chartSeries, threshold);

    const legendItems = [['#62639b', 'Forecast demand (kW)']];
    if (scenario) {
      legendItems.push(['#b37e52', 'Holiday/weekend scenario']);
    }
    legendItems.push(['#77818c', 'Threshold']);
    legend('f-legend', legendItems);

    // Render the summary KPI cards
    const riskClass = summary.risk === 'HIGH' ? 'bad' : summary.risk === 'LOW' ? 'good' : '';
    const dayTypeText = String(summary.category).toLowerCase().replace(/_/g, ' ');
    const scenarioDiffCard = summary.peakDiff == null
      ? ''
      : `<div class="kpi">Scenario peak change<b>${summary.peakDiff > 0 ? '+' : ''}${f1(summary.peakDiff)} kW</b></div>`;

    $('f-kpis').innerHTML = `
      <div class="kpi">Daily energy<b>${f1(summary.energy)} kWh</b></div>
      <div class="kpi">Forecast peak<b>${f1(summary.peak)} kW <small>at ${hh(summary.hour)}</small></b></div>
      <div class="kpi ${riskClass}">Peak risk<b>${summary.risk}</b></div>
      <div class="kpi">Day type<b class="day-type">${dayTypeText}</b></div>
      ${scenarioDiffCard}
    `;

    try { window.WattWiseNotification?.forecast({hourly: baseline, threshold, risk: summary.risk}, selectedDate); } catch (_) {}
    say('f-msg', '');
  } catch (error) {
    try { window.WattWiseNotification?.forecastFailed(selectedDate); } catch (_) {}
    say('f-msg', 'Forecast failed: ' + error.message, true);
  } finally {
    $('f-go').disabled = false;
  }
}


// Wire up the button and automatically run for today's date on page load
$('f-go').onclick = runForecast;
$('f-date').value = new Date().toISOString().slice(0, 10);
runForecast();

export { forecast, runForecast };
