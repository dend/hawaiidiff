/**
 * Red-light mode and keyboard preferences. Both are stored per visitor; storage can be
 * unavailable (private windows, blocked site data), so every access is guarded.
 */

function read(key) {
  try {
    return localStorage.getItem(key);
  } catch (error) {
    return null;
  }
}

function write(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (error) {
    // Preferences just won't persist
  }
}

export function isTyping(target) {
  return target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable;
}

/** Single-key shortcuts outside focused controls can be switched off (WCAG 2.1.4) */
export function globalKeysEnabled() {
  return read('hd-keys') !== '0';
}

/** True when a key press should be treated as a plain single-key shortcut */
export function isShortcut(event) {
  return !event.defaultPrevented && !event.altKey && !event.ctrlKey && !event.metaKey && !isTyping(event.target);
}

function setRed(on) {
  document.documentElement.classList.toggle('red', on);
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', on ? '#0b0101' : '#07080b');
  write('hd-red', on ? '1' : '0');
  document.querySelectorAll('[data-red-toggle]').forEach(button => button.setAttribute('aria-pressed', String(on)));
}

export function initPrefs() {
  const red = document.documentElement.classList.contains('red');
  document.querySelectorAll('[data-red-toggle]').forEach(button => {
    button.setAttribute('aria-pressed', String(red));
    button.addEventListener('click', () => setRed(!document.documentElement.classList.contains('red')));
  });

  const dialog = document.getElementById('keys-dialog');
  const globalToggle = dialog?.querySelector('[data-keys-global]');
  if (globalToggle) {
    globalToggle.checked = globalKeysEnabled();
    globalToggle.addEventListener('change', () => write('hd-keys', globalToggle.checked ? '1' : '0'));
  }
  document.querySelectorAll('[data-keys-open]').forEach(button => {
    button.addEventListener('click', () => dialog?.showModal());
  });

  document.addEventListener('keydown', event => {
    if (!isShortcut(event)) {
      return;
    }
    if (event.key === '?') {
      dialog?.showModal();
    } else if ((event.key === 'r' || event.key === 'R') && globalKeysEnabled()) {
      setRed(!document.documentElement.classList.contains('red'));
    }
  });
}
