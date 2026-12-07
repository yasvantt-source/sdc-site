(function () {
  'use strict';
  const finite = v => typeof v === 'number' && Number.isFinite(v) && v >= 0;
  const label = v => typeof v === 'string' && v.trim() && v.length <= 120;
  const time = v => typeof v === 'string' && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(v);
  const fmt = v => Number(v.toFixed(2)).toString();
  function peak(data, date) {
    if (!data || !['new','reschedule'].includes(data.mode) || !finite(data.original?.maximum_kw) || !finite(data.planned?.maximum_kw) || !Array.isArray(data.appliances) || !data.appliances.length || typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
    const app = data.appliances.find(a => a && label(a.appliance_name) && time(a.recommended_start));
    if (!app) return null;
    const before = data.original.maximum_kw, after = data.planned.maximum_kw, diff = before - after;
    const schedule = `For ${date}, schedule ${app.appliance_name} at ${app.recommended_start}${data.appliances.length > 1 ? ' as part of the combined plan' : ''}.`;
    let outcome;
    if (data.mode === 'new') {
      outcome = diff < -0.000001 ? `Adding appliances raises the forecast peak from ${fmt(before)} to ${fmt(after)} kW.` : `The planned peak is ${fmt(after)} kW; no reduction from a previous appliance schedule is established.`;
    } else if (diff > 0.000001) {
      outcome = `The combined simulated plan reduces peak demand by ${fmt(diff)} kW (${fmt(diff / before * 100)}%).`;
    } else if (diff < -0.000001) {
      outcome = `The combined simulated plan increases peak demand by ${fmt(-diff)} kW; review your preferred hours.`;
    } else outcome = 'The combined simulated plan leaves peak demand unchanged.';
    return { title: 'Plan your appliance usage', message: `${schedule} ${outcome}`, source: 'Peak Butterfly · Simulated schedule', personalized: true, priority: diff < -0.000001 ? 2 : 3, date };
  }
  function comparison(data) {
    if (!data || !finite(data.total) || !label(data.region) || typeof data.demo !== 'boolean') return null;
    const regional = finite(data.regionAvg) && data.regionAvg > 0;
    const national = finite(data.franceAvg) && data.franceAvg > 0;
    if (!regional && !national) return null;
    const baseline = regional ? data.regionAvg : data.franceAvg;
    const name = regional ? data.region : 'France';
    const diff = (data.total - baseline) / baseline * 100;
    const comparison = Math.abs(diff) < 0.005 ? `matches the ${name} average` : `is ${fmt(Math.abs(diff))}% ${diff > 0 ? 'above' : 'below'} the ${name} average`;
    return { title: data.demo ? 'Demo electricity comparison' : 'Compare your monthly electricity usage', message: `The December 2026 ${data.demo ? 'demo' : 'estimated'} usage (${fmt(data.total)} kWh) ${comparison}. ${diff > 0.005 ? 'Consider reducing standby consumption and unnecessary appliance use.' : 'Continue monitoring appliance usage.'}`, source: data.demo ? 'Compare Electricity Usage · Demo data' : 'Compare Electricity Usage · Monthly estimate', personalized: !data.demo, priority: !data.demo && diff > 0.005 ? 4 : 6 };
  }
  function forecast(data, date) {
    if (!data || !Array.isArray(data.hourly) || data.hourly.length !== 24 || !data.hourly.every(finite) || !finite(data.threshold) || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
    const risk = String(data.risk).toUpperCase();
    const peak = Math.max(...data.hourly), hour = data.hourly.indexOf(peak);
    const high = risk === 'HIGH' || peak > data.threshold;
    const now = new Date();
    const today = `${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}-${String(now.getDate()).padStart(2,'0')}`;
    const first = date === today ? now.getHours()+1 : 0;
    const candidates = data.hourly.map((v,i)=>({v,i})).filter(x=>x.i>=first);
    const low = candidates.sort((a,b)=>a.v-b.v || a.i-b.i)[0];
    const hh = h => `${String(h).padStart(2,'0')}:00`;
    const advice = date < today ? 'This is a historical-date prediction, not a current measurement.' : low ? `A lower-demand hour is ${hh(low.i)} (${fmt(low.v)} kW predicted); consider flexible appliance use then.` : 'No later full hour remains today; review the next day forecast.';
    return {title: high ? 'High forecast peak demand' : 'Plan around forecast demand', message: `For ${date}, predicted peak demand is ${fmt(peak)} kW at ${hh(hour)}. ${advice}`, source: 'Calendar Forecast · Baseline prediction', personalized: true, priority: high ? 1 : 5, date};
  }
  window.WattWiseNotificationEngine = {peak, comparison, forecast};
})();
