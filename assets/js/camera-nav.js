/**
 * Camera page: arrow keys or p/n turn to the previous or next camera by bearing, and Home
 * goes back to the wall. Keys pressed inside the stage, timeline or a form control belong
 * to those controls instead.
 */
import { globalKeysEnabled, isShortcut } from './prefs.js';

export function initCameraNav() {
  const prev = document.querySelector('[data-nav="prev"]');
  const next = document.querySelector('[data-nav="next"]');
  if (!prev || !next) {
    return;
  }
  document.addEventListener('keydown', event => {
    if (!isShortcut(event) || event.target.closest('[data-stage], [data-timeline], dialog')) {
      return;
    }
    const arrows = event.key === 'ArrowLeft' || event.key === 'ArrowRight';
    if (!arrows && !globalKeysEnabled()) {
      return;
    }
    if (event.key === 'ArrowLeft' || event.key === 'p') {
      window.location.href = prev.href;
    } else if (event.key === 'ArrowRight' || event.key === 'n') {
      window.location.href = next.href;
    } else if (event.key === 'Home' && !event.target.closest('input')) {
      window.location.href = '/';
    }
  });
}
