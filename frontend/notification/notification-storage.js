(function () {
  'use strict';
  // Advice is scoped to this page load; never restore old recommendations.
  const memory = new Map();
  try { localStorage.removeItem('wattwise.notification.results.v1'); } catch (_) {}
  function save(kind, tip) {
    if (tip) memory.set(kind, {kind, tip});
    else memory.delete(kind);
  }
  function latest() { return Array.from(memory.values()); }
  window.WattWiseNotificationStorage = {save, latest};
})();
