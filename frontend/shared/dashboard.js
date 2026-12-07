// Dashboard Loader
// Finds every <div data-feature="..."> placeholder in index.html,
// loads its panel.html into the page, and then starts its index.js script.

async function loadPanelHtml(container) {
  const folder = '/' + container.dataset.feature;

  try {
    const response = await fetch(folder + '/panel.html', { cache: 'no-store' });
    if (!response.ok) {
      throw new Error('Could not load the panel.');
    }
    container.innerHTML = await response.text();
  } catch (error) {
    container.textContent = error.message;
  }
}

// Step 1: Load all panel HTML files in parallel
const panels = [...document.querySelectorAll('[data-feature]')];
await Promise.all(panels.map(loadPanelHtml));

// Step 2: Run each panel's JavaScript module after its HTML is on the page
for (const panel of panels) {
  if (panel.querySelector('section')) {
    await import('/' + panel.dataset.feature + '/index.js');
  }
}
