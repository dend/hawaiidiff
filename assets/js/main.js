/**
 * Entry point, bundled by Hugo's js.Build (layouts/partials/scripts.html). Every page reads
 * correctly from its build-time HTML; each module enhances one part of a page when present.
 */
import { initRelativeTimes } from './time.js';
import { initPrefs } from './prefs.js';
import { initSearch } from './search.js';
import { initSummit } from './summit.js';
import { initCompare } from './compare.js';
import { initCameraNav } from './camera-nav.js';
import { initSummitNow } from './summit-now.js';

function pageData() {
  const element = document.getElementById('page-data');
  try {
    return element ? JSON.parse(element.textContent) : {};
  } catch (error) {
    return {};
  }
}

const data = pageData();
initPrefs();
initRelativeTimes();
initSummitNow();
initSearch();
initSummit();
initCompare(data);
initCameraNav();

// Thumbnails still on their way fade in over their tone when they arrive (main.css). The hero
// render is left alone, so it paints as soon as it can.
document.querySelectorAll('.tile-frame img, .panel-frame img').forEach(img => {
  if (img.complete) {
    return;
  }
  img.classList.add('is-loading');
  const done = () => img.classList.remove('is-loading');
  img.addEventListener('load', done, { once: true });
  img.addEventListener('error', done, { once: true });
});
