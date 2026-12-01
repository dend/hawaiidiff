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
  let syncTimeline = null;   // set up with the timeline below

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
    syncTimeline?.();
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

  // Share: the link to this view (the snapshot, and what it is compared with). Phones get their
  // share sheet; elsewhere the link is copied. Links to a snapshot preview that snapshot
  // (functions/cameras/_middleware.js).
  const share = stage.querySelector('[data-share]');
  const shareStatus = stage.querySelector('[data-share-status]');
  let shareTimer = 0;
  const said = text => {
    share.textContent = text;
    shareStatus.textContent = text;
    clearTimeout(shareTimer);
    shareTimer = setTimeout(() => {
      share.textContent = 'Share';
      shareStatus.textContent = '';
    }, 2000);
  };
  share?.addEventListener('click', async () => {
    writeURL();
    const url = window.location.href;
    if (navigator.share && window.matchMedia('(pointer: coarse)').matches) {
      try {
        await navigator.share({ title: document.title, url });
      } catch (error) {
        // dismissed
      }
      return;
    }
    try {
      await navigator.clipboard.writeText(url);
      said('Link copied');
    } catch (error) {
      window.prompt('Copy this link:', url);
    }
  });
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
      // Pointers pick by position on the whole strip (below); this click is the keyboard's
      tick.addEventListener('click', event => {
        if (event.detail === 0) {
          pick(i, event.shiftKey || (state.mode !== 'view' && event.altKey));
        }
      });
      ticks.append(tick);
    });

    function pick(i, asB) {
      if (asB) {
        if (i !== state.b) {
          setB(i);
        }
      } else if (i !== state.a) {
        state.a = i;
        if (state.b === i) {
          state.b = sameSun(frames, i);
        }
        update();
      }
    }

    // The whole strip is the target: press anywhere for the nearest snapshot, drag to scrub
    // (shift or alt picks B), and a readout follows the pointer with the time it would pick
    const track = timeline.querySelector('.timeline-track');
    const tickEls = Array.from(ticks.querySelectorAll('.tick'));
    const hideReadout = () => {
      readout.hidden = true;
      tickEls.forEach(tick => tick.classList.remove('is-peek'));
    };
    const readout = document.createElement('div');
    readout.className = 'timeline-readout';
    readout.hidden = true;
    readout.setAttribute('aria-hidden', 'true');
    const peek = document.createElement('img');
    peek.alt = '';
    peek.decoding = 'async';
    const peekTime = document.createElement('span');
    readout.append(peek, peekTime);
    track.append(readout);

    // The playhead: a handle on the snapshot in view, to grab and drag
    const handle = document.createElement('span');
    handle.className = 'timeline-handle';
    handle.setAttribute('aria-hidden', 'true');
    ticks.append(handle);
    const steps = timeline.querySelectorAll('[data-step]');
    steps.forEach(button => button.addEventListener('click', event => {
      const delta = Number(button.dataset.step);
      if (event.shiftKey) {
        setB(state.b + delta);
      } else {
        stepA(delta);
      }
    }));
    syncTimeline = () => {
      handle.style.left = `${xOf(frames[state.a].unix)}%`;
      steps[0].disabled = state.a === 0;
      steps[1].disabled = state.a === frames.length - 1;
    };
    const nearest = clientX => {
      const box = ticks.getBoundingClientRect();
      const x = (clientX - box.left) / box.width * 100;
      let best = 0;
      frames.forEach((frame, i) => {
        if (Math.abs(xOf(frame.unix) - x) < Math.abs(xOf(frames[best].unix) - x)) {
          best = i;
        }
      });
      return best;
    };
    const showReadout = i => {
      const frame = frames[i];
      if (peek.dataset.stem !== frame.stem) {
        peek.dataset.stem = frame.stem;
        peek.src = frame.thumb || frame.display;
      }
      peekTime.textContent = frame.short;
      readout.hidden = false;
      tickEls.forEach((tick, k) => tick.classList.toggle('is-peek', k === i));
      // centred on the snapshot, but kept inside the strip's width
      const width = track.clientWidth;
      const half = readout.offsetWidth / 2;
      const x = ticks.offsetLeft + xOf(frame.unix) / 100 * ticks.clientWidth;
      readout.style.left = `${Math.min(width - half, Math.max(half, x))}px`;
    };
    let dragAsB = null;
    ticks.addEventListener('pointerdown', event => {
      if (event.button !== 0) {
        return;
      }
      event.preventDefault();
      dragAsB = event.shiftKey || (state.mode !== 'view' && event.altKey);
      ticks.setPointerCapture(event.pointerId);
      timeline.classList.add('is-scrubbing');
      const i = nearest(event.clientX);
      pick(i, dragAsB);
      showReadout(i);
      box.focus({ preventScroll: true });
    });
    ticks.addEventListener('pointermove', event => {
      const i = nearest(event.clientX);
      if (dragAsB !== null) {
        pick(i, dragAsB);
      }
      if (event.pointerType === 'mouse' || dragAsB !== null) {
        showReadout(i);
      }
    });
    const endDrag = () => {
      dragAsB = null;
      timeline.classList.remove('is-scrubbing');
    };
    ticks.addEventListener('pointerup', endDrag);
    ticks.addEventListener('pointercancel', endDrag);
    ticks.addEventListener('pointerleave', () => {
      if (dragAsB === null) {
        hideReadout();
      }
    });
    ticks.addEventListener('lostpointercapture', event => {
      endDrag();
      if (event.pointerType !== 'mouse') {
        hideReadout();
      }
    });
    paint();
    syncTimeline();
    window.addEventListener('resize', () => {
      paint();
      spreadLetters();
    });
  }

  box.style.setProperty('--gain', gain?.value || '3');
  setMode(state.mode);
}
