(function () {
  'use strict';
  const engine = window.WattWiseNotificationEngine;
  const storage = window.WattWiseNotificationStorage;
  const toast = window.WattWiseEnergyTipToast;
  let selectedDate, ready = false, timer;
  function render() {
    const entries = storage.latest().filter(e => e.kind === 'peak' || !e.tip.date || !selectedDate || e.tip.date === selectedDate);
    entries.sort((a,b) => a.tip.priority - b.tip.priority);
    const tip = entries[0]?.tip;
    if (!ready) return;
    if (!toast.getState().opened) toast.openDashboard(tip);
    else toast.update(tip);
  }
  function finish() { ready = true; clearTimeout(timer); render(); }
  function receive(kind, data, date) {
    try {
      if (kind === 'forecast' && selectedDate && date !== selectedDate) return false;
      const tip = engine[kind](data, date);
      storage.save(kind, tip);
      if (kind === 'forecast') finish(); else render();
      return !!tip;
    } catch (_) { if (kind === 'forecast') finish(); return false; }
  }
  window.WattWiseNotification = {
    peak: (data, date) => receive('peak', data, date),
    comparison: data => receive('comparison', data),
    forecast: (data, date) => receive('forecast', data, date),
    forecastPending(date) { selectedDate = date; storage.save('forecast', null); if (ready) render(); },
    forecastFailed(date) { if (date === selectedDate) { storage.save('forecast', null); finish(); } }
  };
  function start() { if (!ready) timer = setTimeout(finish, 15000); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, {once:true});
  else start();
})();
