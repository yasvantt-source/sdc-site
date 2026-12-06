(function () {
  'use strict';
  if (window.WattWiseEnergyTipToast) return;
  let opened = false, holder = null, shadow = null, count = 0, status = 'idle';
  const defaults = { title: 'Plan around peak hours', message: 'Try running flexible, high-power appliances at different times to avoid overlapping electricity demand.', source: 'General guidance · No personalized results yet', personalized: false };
  function markup() {
    return `<style>
      :host { all: initial; position: fixed; right: max(22px, env(safe-area-inset-right)); bottom: max(22px, env(safe-area-inset-bottom)); z-index: 2147483647; display: block; width: min(364px, calc(100vw - 32px)); pointer-events: none; color-scheme: light; }
      *, *::before, *::after { box-sizing: border-box; }
      .card { pointer-events: auto; background: #f4f4f4; border: 1px solid #d4d4d4; color: #292929; border-radius: 14px; padding: 16px 17px 17px; box-shadow: 0 18px 44px rgba(25,25,25,.14), 0 3px 10px rgba(25,25,25,.06); font-family: Inter, ui-sans-serif, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; line-height: 1.45; animation: wwtip-enter 240ms cubic-bezier(.21,.72,.25,1) both; }
      .head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
      .identity { display: flex; align-items: center; gap: 9px; min-width: 0; }
      .symbol { flex: 0 0 auto; display: grid; place-items: center; width: 30px; height: 30px; border: 1px solid #d0d0d0; border-radius: 9px; background: #e7e7e7; }
      .symbol svg { height: 17px; width: 17px; fill: none; stroke: #666; stroke-width: 1.65; stroke-linecap: round; stroke-linejoin: round; }
      .eyebrow { font-size: 10px; letter-spacing: .10em; font-weight: 730; line-height: 1.3; color: #727272; }
      .close { flex: 0 0 auto; display: grid; place-items: center; width: 29px; height: 29px; cursor: pointer; color: #666; background: transparent; border: 0; border-radius: 8px; font-size: 21px; line-height: 1; padding: 0; }
      .close:hover, .close:focus-visible { color: #222; background: #e3e3e3; outline-offset: 2px; }
      .title { margin: 0 0 6px; font-size: 15px; font-weight: 680; line-height: 1.35; letter-spacing: -.015em; color: #303030; }
      .description { margin: 0; font-size: 13px; font-weight: 400; color: #616161; line-height: 1.55; overflow-wrap: anywhere; }
      .line { height: 1px; background: #dedede; margin: 13px 0 11px; }
      .footer { display: flex; align-items: center; gap: 7px; font-size: 10px; font-weight: 550; color: #8a8a8a; letter-spacing: .01em; }
      .dot { width: 5px; height: 5px; border-radius: 50%; background: #888; }
      @keyframes wwtip-enter { from { opacity: 0; transform: translateY(12px) scale(.99); } to { opacity: 1; transform: translateY(0) scale(1); } }
      @media (max-width: 440px) { :host { right: 12px; bottom: max(12px, env(safe-area-inset-bottom)); width: calc(100vw - 24px); } .card { padding: 14px; } }
      @media (prefers-reduced-motion: reduce) { .card { animation: none; } }
    </style>
    <article class="card" role="status" aria-live="polite" aria-atomic="true" aria-label="WattWise energy tip">
      <div class="head">
        <div class="identity">
          <div class="symbol" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M9 18h6M10 21h4M8 15c-1.45-1.19-2.5-2.7-2.5-5a6.5 6.5 0 1 1 13 0c0 2.3-1.05 3.81-2.5 5-.66.54-1 1.17-1 2H9c0-.83-.34-1.46-1-2Z"/></svg></div>
          <span class="eyebrow"></span>
        </div>
        <button type="button" class="close" aria-label="Dismiss energy tip">&times;</button>
      </div>
      <h3 class="title"></h3>
      <p class="description"></p>
      <div class="line"></div>
      <div class="footer"><span class="dot" aria-hidden="true"></span><span class="source">Household energy guidance</span></div>
    </article>`;
  }


  function update(tip = defaults) {
    if (!shadow) return false;
    shadow.querySelector('.eyebrow').textContent = tip.personalized ? 'WATTWISE  ·  PERSONALIZED TIP' : 'WATTWISE  ·  ENERGY TIP';
    shadow.querySelector('.title').textContent = tip.title;
    shadow.querySelector('.description').textContent = tip.message;
    shadow.querySelector('.source').textContent = tip.source;
    shadow.querySelector('.card').setAttribute('data-personalized', String(!!tip.personalized));
    status = tip.personalized ? 'personalized' : 'general';
    return true;
  }
  function dismiss() {
    if (holder) holder.remove();
    holder = null; shadow = null; status = 'dismissed';
  }
  function openDashboard(tip) {
    if (opened) return false;
    opened = true;
    holder = document.createElement('div');
    holder.setAttribute('data-wattwise-energy-tip', '');
    shadow = holder.attachShadow({mode: 'open'});
    shadow.innerHTML = markup();
    shadow.querySelector('.close').addEventListener('click', dismiss);
    document.body.appendChild(holder);
    count++; update(tip); return true;
  }
  window.WattWiseEnergyTipToast = { version: '3.0.0', openDashboard, update, dismiss,
    getState: () => ({opened, displayedCount: count, visible: !!holder, adviceStatus: status}) };
})();
