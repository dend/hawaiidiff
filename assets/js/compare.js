/**
 * Camera page: compare two snapshots. A is the frame being looked at (newest by default);
 * B is picked automatically as the frame with the same sun on another day, so what differs
 * is the weather, the domes and the sky rather than the light. Modes: View, Wipe, Blink and
 * Diff (pixel difference). The pair and mode live in the URL so a comparison can be shared.
 */
import { sun } from './sky.js';
import { timeAgo } from './time.js';

const BLINK_MS = 500;
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

// Sky colour by sun altitude, the same ramp as the CSS tokens
const RAMP = [
  [-18, [5, 6, 10]],
  [-12, [16, 20, 42]],
  [-6, [38, 46, 86]],
  [0, [150, 84, 70]],
  [6, [214, 160, 96]],
  [20, [110, 150, 190]]
];

export function skyColor(alt) {
  if (alt <= RAMP[0][0]) {
    return RAMP[0][1];
  }
  for (let i = 1; i < RAMP.length; i++) {
    const [a1, c1] = RAMP[i];
    if (alt <= a1) {
      const [a0, c0] = RAMP[i - 1];
      const t = (alt - a0) / (a1 - a0);
      return c0.map((v, k) => Math.round(v + (c1[k] - v) * t));
    }
  }
  return RAMP[RAMP.length - 1][1];
}

/** The frame most like frames[i] in sunlight: same rising or setting side, closest altitude */
export function sameSun(frames, i) {
  const a = frames[i];
  let best = -1;
  let bestScore = Infinity;
  frames.forEach((f, j) => {
    if (j === i || f.md5 === a.md5) {
      return;
    }
    let score;
    if (typeof a.sun === 'number' && typeof f.sun === 'number') {
      if (a.phase === 'night' && f.phase === 'night') {
        score = Math.abs((a.moon ?? 0) - (f.moon ?? 0)) / 5;
      } else {
        score = Math.abs(a.sun - f.sun) + ((a.sunAz < 180) === (f.sunAz < 180) ? 0 : 40);
      }
    } else {
      score = Math.abs(a.unix - f.unix) / 3600;
    }
    score += Math.abs(a.unix - f.unix) / 86400 / 10; // Prefer nearer days on ties
    if (score < bestScore) {
      bestScore = score;
      best = j;
    }
  });
  return best === -1 ? (i > 0 ? i - 1 : Math.min(1, frames.length - 1)) : best;
}

function pairReason(a, b) {
  const days = Math.round((a.unix - b.unix) / 86400);
  const when = days === 0 ? 'the same day' : `${Math.abs(days)} day${Math.abs(days) === 1 ? '' : 's'} ${days > 0 ? 'earlier' : 'later'}`;
  if (a.phase === 'night' && b.phase === 'night') {
    return `B is another dark frame, ${when}.`;
  }
  return typeof b.sun === 'number' ? `B has the sun at the same height, ${when}.` : `B is ${when}.`;
}

export function initCompare(data) {
  const stage = document.querySelector('[data-stage]');
  const frames = data?.frames;
  if (!stage || !Array.isArray(frames) || frames.length === 0) {
    return;
  }

  const box = stage.querySelector('.stage-frame');
  const imageA = stage.querySelector('.frame-a');
  const imageB = stage.querySelector('.frame-b');
  const gain = stage.querySelector('[data-gain]');
  const gainField = gain?.closest('.gain');
  const brighten = stage.querySelector('[data-brighten]');
  const modeButtons = Array.from(stage.querySelectorAll('[data-mode]'));
  const caption = { a: stage.querySelector('[data-cap="a"]'), b: stage.querySelector('[data-cap="b"]') };
  const timeline = stage.querySelector('[data-timeline]');
  const canMove = data.camera?.kind === 'ptz';

  const params = new URLSearchParams(window.location.search);
  const byStem = stem => frames.findIndex(frame => frame.stem === stem);
  const state = {
    a: byStem(params.get('a')),
    b: byStem(params.get('b')),
    mode: params.get('mode') || 'view',
    showingB: false,
    timer: 0
  };
  if (state.a < 0) {
    state.a = frames.length - 1;
  }
  if (state.b < 0 || state.b === state.a) {
    state.b = sameSun(frames, state.a);
  }
  if (!['view', 'wipe', 'blink', 'diff'].includes(state.mode) || (state.mode === 'diff' && canMove)) {
    state.mode = 'view';
  }

  function writeURL() {
    const url = new URL(window.location.href);
    url.searchParams.set('a', frames[state.a].stem);
    if (state.mode === 'view') {
      url.searchParams.delete('b');
      url.searchParams.delete('mode');
    } else {
      url.searchParams.set('b', frames[state.b].stem);
      url.searchParams.set('mode', state.mode);
    }
    if (state.a === frames.length - 1 && state.mode === 'view') {
      url.searchParams.delete('a');
    }
    history.replaceState(null, '', url);
  }

  function fillCaption(element, frame, reason) {
    if (!element) {
      return;
    }
    element.querySelector('.cap-time').textContent = frame.full;
    element.querySelector('.cap-time').dateTime = frame.iso;
    const ago = element.querySelector('.cap-ago');
    ago.dateTime = frame.iso;
    ago.textContent = timeAgo(new Date(frame.iso));
    const why = element.querySelector('.cap-reason');
    if (why) {
      why.textContent = reason || '';
    }
  }

  function update() {
    const a = frames[state.a];
    const b = frames[state.b];
    imageA.src = a.display;
    imageA.alt = `${data.camera.name}, ${a.full}`;
    imageB.src = b.display;
    imageB.alt = `${data.camera.name}, ${b.full}`;
    const ar = (a.w / a.h).toFixed(4);
    stage.style.setProperty('--ar', ar);
    stage.classList.toggle('is-tall', a.w / a.h < 1.1);
    box.style.setProperty('--ar', ar);
    fillCaption(caption.a, a);
    fillCaption(caption.b, b, pairReason(a, b));
    caption.b.hidden = state.mode === 'view';
    timeline?.querySelectorAll('.tick').forEach((tick, i) => {
      tick.classList.toggle('is-a', i === state.a);
      tick.classList.toggle('is-b', i === state.b && state.mode !== 'view');
      tick.setAttribute('aria-pressed', String(i === state.a));
    });
    spreadLetters();
    writeURL();
  }

  // When A and B are a few pixels apart on the timeline, the B letter steps aside
  function spreadLetters() {
    const tickA = timeline?.querySelector('.tick.is-a');
    const tickB = timeline?.querySelector('.tick.is-b');
    const near = Boolean(tickA && tickB) && Math.abs(tickA.offsetLeft - tickB.offsetLeft) < 16;
    timeline?.classList.toggle('ab-near', near);
    timeline?.classList.toggle('b-after', near && tickB.offsetLeft > tickA.offsetLeft);
  }

  function setMode(mode) {
    if (mode === 'diff' && canMove) {
      return;
    }
    state.mode = mode;
    clearInterval(state.timer);
    state.showingB = false;
    box.dataset.mode = mode;
    box.classList.remove('show-b');
    modeButtons.forEach(button => button.setAttribute('aria-checked', String(button.dataset.mode === mode)));
    if (gainField) {
      gainField.hidden = mode !== 'diff';
    }
    if (brighten) {
      brighten.disabled = mode === 'diff';  // Diff has its own gain
    }
    if (mode === 'blink' && !reducedMotion.matches) {
      state.timer = setInterval(flip, BLINK_MS);
    }
    update();
  }

  function flip() {
    state.showingB = !state.showingB;
    box.classList.toggle('show-b', state.showingB);
  }

  function stepA(delta) {
    state.a = Math.min(frames.length - 1, Math.max(0, state.a + delta));
    if (state.b === state.a) {
      state.b = sameSun(frames, state.a);
    }
    update();
  }

  // Toolbar
  modeButtons.forEach(button => {
    if (button.dataset.mode === 'diff' && canMove) {
      button.disabled = true;
      button.title = 'This camera pans and zooms, so its frames cannot be subtracted';
    }
    button.addEventListener('click', () => setMode(button.dataset.mode));
  });
  gain?.addEventListener('input', () => box.style.setProperty('--gain', gain.value));
  brighten?.addEventListener('click', () => {
    const on = brighten.getAttribute('aria-pressed') !== 'true';
    brighten.setAttribute('aria-pressed', String(on));
    box.classList.toggle('is-bright', on);
  });

  // Wipe seam follows the pointer 1:1 across the photo (the frame may letterbox it)
  box.addEventListener('pointermove', event => {
    if (state.mode !== 'wipe') {
      return;
    }
    const rect = box.querySelector('.stage-images').getBoundingClientRect();
    const x = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    box.style.setProperty('--seam', `${(x * 100).toFixed(2)}%`);
  });
  box.addEventListener('click', () => {
    if (state.mode === 'blink' && reducedMotion.matches) {
      flip();
    }
  });

  // Keys work only while the stage has focus (WCAG 2.1.4)
  box.addEventListener('keydown', event => {
    if (event.altKey || event.ctrlKey || event.metaKey) {
      return;
    }
    const keys = {
      ArrowLeft: () => (event.shiftKey ? setB(state.b - 1) : stepA(-1)),
      ArrowRight: () => (event.shiftKey ? setB(state.b + 1) : stepA(1)),
      ',': () => stepA(-1),
      '.': () => stepA(1),
      v: () => setMode('view'),
      w: () => setMode('wipe'),
      b: () => setMode('blink'),
      d: () => setMode('diff'),
      ' ': () => (state.mode === 'blink' ? flip() : null)
    };
    const action = keys[event.key] || keys[event.key.toLowerCase()];
    if (action) {
      event.preventDefault();
      event.stopPropagation();
      action();
    }
  });

  function setB(i) {
    if (i < 0 || i >= frames.length || i === state.a) {
      return;
    }
    state.b = i;
    if (state.mode === 'view') {
      setMode('wipe');
    } else {
      update();
    }
  }

  // Timeline: the sky painted by sun altitude, one tick per snapshot
  if (timeline) {
    const canvas = timeline.querySelector('.timeline-sky');
    const ticks = timeline.querySelector('.timeline-ticks');
    // The strip runs from the first snapshot to the last, so the end labels sit under them
    const t0 = frames[0].unix;
    const t1 = Math.max(frames[frames.length - 1].unix, t0 + 3600);
    const xOf = unix => (unix - t0) / (t1 - t0) * 100;

    const paint = () => {
      const width = Math.max(1, Math.round(canvas.clientWidth));
      canvas.width = width;
      canvas.height = 1;
      const context = canvas.getContext('2d');
      const row = context.createImageData(width, 1);
      for (let x = 0; x < width; x++) {
        const [r, g, b] = skyColor(sun(new Date((t0 + (x + 0.5) / width * (t1 - t0)) * 1000)).alt);
        row.data.set([r, g, b, 255], x * 4);
      }
      context.putImageData(row, 0, 0);
    };

    const frozen = frames.filter(frame => frame.frozen);
    if (frozen.length > 1) {
      const span = document.createElement('div');
      span.className = 'timeline-frozen';
      span.style.left = `${xOf(frozen[0].unix)}%`;
      span.style.width = `${xOf(frozen[frozen.length - 1].unix) - xOf(frozen[0].unix)}%`;
      span.title = 'These snapshots are identical';
      ticks.append(span);
    }
    frames.forEach((frame, i) => {
      const tick = document.createElement('button');
      tick.type = 'button';
      tick.className = 'tick' + (frame.frozen ? ' is-frozen' : '');
      tick.style.left = `${xOf(frame.unix)}%`;
      tick.setAttribute('aria-label', frame.full);
      tick.title = frame.short;
      tick.addEventListener('click', event => {
        if (event.shiftKey || (state.mode !== 'view' && event.altKey)) {
          setB(i);
        } else {
          state.a = i;
          if (state.b === i) {
            state.b = sameSun(frames, i);
          }
          update();
        }
      });
      ticks.append(tick);
    });
    paint();
    window.addEventListener('resize', () => {
      paint();
      spreadLetters();
    });
  }

  box.style.setProperty('--gain', gain?.value || '3');
  setMode(state.mode);
}
