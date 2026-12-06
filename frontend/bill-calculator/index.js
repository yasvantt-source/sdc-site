// Floating Bill Calculator Modal (€ tab)
// Injects its dialog HTML into the page and estimates the user's December 2026
// electricity bill using the shared monthly usage helper.

import { completedDays, subscribe, refresh, usage, euros } from '/shared/monthly.js';

// Load and attach the floating button + modal HTML
const response = await fetch(new URL('./panel.html', import.meta.url));
if (!response.ok) {
  throw new Error('Could not load the bill calculator.');
}
document.body.insertAdjacentHTML('beforeend', await response.text());

const get = id => document.getElementById('bill-' + id);
const dialog = get('window');
const estimateBtn = get('estimate');
let waiting = false;


function resetModal() {
  waiting = false;
  estimateBtn.disabled = false;
  get('result').hidden = true;
  get('detail').textContent = '';
  get('price').textContent = '';
  get('used').textContent = '';
}


// Open the calculator modal and explain how many days are recorded vs forecast
get('tab').onclick = () => {
  resetModal();
  const days = completedDays();

  if (days === 31) {
    get('description').textContent = 'Based on total electricity usage for December 2026.';
  } else if (days === 0) {
    get('description').textContent = 'Based on forecast electricity usage for December 2026.';
  } else {
    get('description').textContent =
      'Based on electricity usage so far this month and predicted usage for the remaining days.';
  }

  dialog.showModal();
};

dialog.addEventListener('close', resetModal);


// Request fresh December totals when the user clicks "Estimate bill"
estimateBtn.onclick = () => {
  resetModal();
  waiting = true;
  estimateBtn.disabled = true;
  get('detail').textContent = 'Estimating your bill…';
  refresh();
};


// Display the estimated bill when the monthly data arrives
subscribe(value => {
  if (!waiting || !dialog.open) return;
  waiting = false;
  estimateBtn.disabled = false;
  get('detail').textContent = value.error || '';

  if (value.error) return;

  get('price').textContent = euros(value.price);
  get('used').textContent = usage(value.total) + ' for December 2026';
  get('result').hidden = false;
});


// Close the modal if the user clicks on the dark backdrop outside the box
dialog.onclick = event => {
  const box = dialog.getBoundingClientRect();
  const clickedOutside =
    event.clientX < box.left || event.clientX > box.right ||
    event.clientY < box.top || event.clientY > box.bottom;

  if (event.target === dialog && clickedOutside) {
    dialog.close();
  }
};
