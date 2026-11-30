/**
 * Home page search. Matching ignores case, diacritics and the ʻokina, so "hale pohaku",
 * "wekiu" and "nana ao" all match.
 */
import { globalKeysEnabled, isShortcut } from './prefs.js';

export function fold(text) {
  return text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[ʻ‘’']/g, '').replace(/[-_]/g, ' ').toLowerCase();
}

export function initSearch() {
  const input = document.querySelector('[data-search]');
  if (!input) {
    return;
  }
  const tiles = Array.from(document.querySelectorAll('.wall .tile'));
  const sections = Array.from(document.querySelectorAll('.band, .shelf'));
  const noResults = document.querySelector('[data-no-results]');
  const haystacks = new Map(tiles.map(tile => [tile, fold(tile.dataset.search || '')]));

  function apply() {
    const query = fold(input.value.trim());
    let shown = 0;
    tiles.forEach(tile => {
      const match = !query || haystacks.get(tile).includes(query);
      tile.hidden = !match;
      shown += match ? 1 : 0;
    });
    sections.forEach(section => {
      section.hidden = !section.querySelector('.tile:not([hidden])');
    });
    noResults.hidden = shown > 0;
  }

  input.hidden = false;
  input.addEventListener('input', apply);
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      input.value = '';
      apply();
      input.blur();
    }
  });
  document.addEventListener('keydown', event => {
    if (event.key === '/' && isShortcut(event) && globalKeysEnabled()) {
      event.preventDefault();
      input.focus();
    }
  });
}
