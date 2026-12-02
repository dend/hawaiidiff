/**
 * The summit hero. Observatory labels are placed so that none overlaps another label, a
 * building or another label's leader line. Picking an observatory dims the others and opens
 * its cameras in the panel under the model; pointing at a camera there (or at its card on the
 * wall) reveals the wedge of what it sees. The render stays lit for the summit's sky at the
 * moment: when that changes (dawn, sunrise, moonrise...), the next lighting fades in. The
 * summit turns: drag it, or use the buttons on its foot; it spins through quick frames and
 * settles on the nearest of the full renders, 45 degrees apart, each with its own labels. A
 * compass lying on the ground turns with it.
 */

import { lightingState } from './sky.js';

const GAP = 6;          // px kept clear around every label
const LIFTS = [16, 36, 56, 78, 100, 124, 150];
const FADE = 48;        // px, the scroller's edge fade on phones (main.css .summit-scroll.is-scrollable)
const SPIN_MS = 45;     // per spin frame when the summit turns on its own
const DRAG_FRAMES = 20; // spin frames for a drag across the whole stage (180 degrees)
const RING = [34, 12];  // the compass's ring, tilted onto the ground (rx, ry)
const VIEW_DEG = 20;    // half the compass wedge that shows the way the hero looks
const COMPASS = ['north', 'north-northeast', 'northeast', 'east-northeast', 'east', 'east-southeast', 'southeast',
  'south-southeast', 'south', 'south-southwest', 'southwest', 'west-southwest', 'west', 'west-northwest',
  'northwest', 'north-northwest'];

function intersects(a, b, pad = 0) {
  return a.left < b.right + pad && a.right > b.left - pad && a.top < b.bottom + pad && a.bottom > b.top - pad;
}

function pair(value) {
  return value.split(',').map(Number);
}

/** Whether a leader line (x1, y1)–(x2, y2) passes through a box */
function segmentHits(s, r, pad) {
  for (let t = 0; t <= 1; t += 0.02) {
    const x = s.x1 + (s.x2 - s.x1) * t;
    const y = s.y1 + (s.y2 - s.y1) * t;
    if (x > r.left - pad && x < r.right + pad && y > r.top - pad && y < r.bottom + pad) {
      return true;
    }
  }
  return false;
}

/** Whether two leader lines cross */
function segmentsCross(a, b) {
  const side = (s, x, y) => Math.sign((s.x2 - s.x1) * (y - s.y1) - (s.y2 - s.y1) * (x - s.x1));
  return side(a, b.x1, b.y1) * side(a, b.x2, b.y2) < 0 && side(b, a.x1, a.y1) * side(b, a.x2, a.y2) < 0;
}

export function initSummit() {
  const root = document.querySelector('[data-summit]');
  if (!root) {
    return;
  }
  const stage = root.querySelector('.summit-stage');
  const scroller = root.querySelector('[data-summit-scroll]');
  const leaders = root.querySelector('.summit-leaders');
  const panel = root.querySelector('.facility-panel');
  const panelTitle = panel.querySelector('[data-panel-title]');
  const labels = Array.from(root.querySelectorAll('.facility-label'));
  const dots = new Map(Array.from(root.querySelectorAll('[data-dot]')).map(dot => [dot.dataset.dot, dot]));
  const wedges = new Map(Array.from(root.querySelectorAll('[data-wedge]')).map(wedge => [wedge.dataset.wedge, wedge]));
  let selected = null;

  // ---- Label layout --------------------------------------------------------------------

  function layout() {
    const width = stage.clientWidth;
    const height = stage.clientHeight;
    if (!width || !height) {
      return;
    }
    const items = labels.map(label => {
      const [ax, ay] = pair(label.dataset.at);
      const [tx, ty] = pair(label.dataset.top);
      const base = { x: ax / 100 * width, y: ay / 100 * height };
      const top = { x: tx / 100 * width, y: ty / 100 * height };
      // The building itself is an obstacle for every other label
      const half = Math.max(10, (base.y - top.y) * 0.9);
      const building = { left: top.x - half, right: top.x + half, top: top.y - 4, bottom: base.y + 2 };
      return { label, base, top, building, count: Number(label.dataset.count || 0) };
    });

    // Labels stay below the masthead, which overlaps the render's empty sky
    const masthead = document.querySelector('.masthead');
    const minTop = masthead ? Math.max(4, masthead.getBoundingClientRect().bottom - stage.getBoundingClientRect().top + 10) : 4;
    const placed = [];
    const pending = new Set(items);
    const segments = [];
    const lines = [];
    items
      .sort((a, b) => b.count - a.count || a.top.x - b.top.x)
      .forEach(item => {
        item.label.style.left = '0px';
        item.label.style.top = '0px';
        const w = item.label.offsetWidth;
        const h = item.label.offsetHeight;
        const leaderTo = box => ({
          x1: item.top.x,
          y1: item.top.y,
          x2: Math.min(box.right - 3, Math.max(box.left + 3, item.top.x)),
          y2: box.bottom
        });
        // The lowest slot that is clear of everything; failing that, the least bad one, where
        // covering another label is worst and a leader through a label next
        let best = null;
        let bestCost = Infinity;
        // Label tops from low to high, ending with the highest the headline allows
        const tops = LIFTS.map(lift => item.top.y - lift - h).filter(top => top >= minTop);
        if (item.top.y - LIFTS[0] - h >= minTop && !tops.includes(minTop)) {
          tops.push(minTop);
        }
        // Shifts beside the building first; further out only if none of those is clear
        const passes = [[0, -w / 2 - 4, w / 2 + 4, -w - 8, w + 8], [-1.5 * w - 12, 1.5 * w + 12]];
        for (const shifts of passes) {
          for (const top of tops) {
            for (const shift of shifts) {
              const left = Math.min(width - w - 4, Math.max(4, item.top.x - w / 2 + shift));
              const box = { left, right: left + w, top, bottom: top + h };
              const leader = leaderTo(box);
              const cost = 8 * placed.filter(other => intersects(box, other)).length
                + 4 * placed.filter(other => segmentHits(leader, other, 1)).length
                // a leader running past another observatory's dot reads as that one's
                + 4 * items.filter(other => other !== item && segmentHits(leader, { left: other.base.x - 10, right: other.base.x + 10, top: other.base.y - 10, bottom: other.base.y + 10 }, 0)).length
                + 2 * segments.filter(segment => segmentHits(segment, box, 2)).length
                + 2 * segments.filter(segment => segmentsCross(segment, leader)).length
                + placed.filter(other => intersects(box, other, GAP)).length
                + items.filter(other => other !== item && intersects(box, other.building, 2)).length
                // keep clear of the way up from buildings whose labels are still to come
                + 3 * [...pending].filter(other => other !== item && intersects(box, { left: other.top.x - 2, right: other.top.x + 2, top: minTop, bottom: other.top.y })).length;
              if (cost < bestCost) {
                best = { box, leader };
                bestCost = cost;
              }
              if (cost === 0) {
                break;
              }
            }
            if (bestCost === 0) {
              break;
            }
          }
          if (bestCost === 0) {
            break;
          }
        }
        if (!best) {
          // No slot below the headline at all: take the highest one directly above
          const left = Math.min(width - w - 4, Math.max(4, item.top.x - w / 2));
          const lift = LIFTS[LIFTS.length - 1];
          const box = { left, right: left + w, top: Math.max(minTop, item.top.y - lift - h), bottom: Math.max(minTop + h, item.top.y - lift) };
          best = { box, leader: leaderTo(box) };
        }
        placed.push(best.box);
        pending.delete(item);
        segments.push(best.leader);
        item.label.style.left = `${best.box.left}px`;
        item.label.style.top = `${best.box.top}px`;
        item.label.classList.add('is-placed');
        const { x1, y1, x2, y2 } = best.leader;
        lines.push(`<line data-for="${item.label.dataset.facility}" x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}"/>`);
      });

    leaders.setAttribute('viewBox', `0 0 ${width} ${height}`);
    leaders.innerHTML = lines.join('');
    edges();
  }

  // ---- Selection -----------------------------------------------------------------------

  function setWedge(id, on, soft = false) {
    const wedge = wedges.get(id);
    if (!wedge) {
      return;
    }
    wedge.classList.toggle('is-on', on && !soft);
    wedge.classList.toggle('is-soft', on && soft);
  }

  function facilityWedges(id) {
    return Array.from(panel.querySelectorAll(`[data-panel="${id}"] [data-wedge-for]`)).map(link => link.dataset.wedgeFor);
  }

  function select(id) {
    if (selected) {
      facilityWedges(selected).forEach(camera => setWedge(camera, false));
    }
    selected = id;
    root.classList.toggle('has-selection', Boolean(id));
    labels.forEach(label => {
      const on = label.dataset.facility === id;
      label.classList.toggle('is-selected', on);
      label.setAttribute('aria-expanded', String(on));
    });
    leaders.querySelectorAll('line').forEach(line => line.classList.toggle('is-selected', line.dataset.for === id));
    dots.forEach((dot, key) => dot.classList.toggle('is-selected', key === id));
    panel.querySelectorAll('[data-panel]').forEach(body => {
      body.hidden = body.dataset.panel !== id;
    });
    if (!id) {
      panel.hidden = true;
      return;
    }
    const body = panel.querySelector(`[data-panel="${id}"]`);
    panelTitle.textContent = body?.dataset.title || id;
    facilityWedges(id).forEach(camera => setWedge(camera, true, true));
    panel.hidden = false;
    const smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    // On a phone the model scrolls sideways: bring the chosen label to the middle
    const label = labels.find(item => item.dataset.facility === id);
    if (label && scroller.scrollWidth > scroller.clientWidth) {
      scroller.scrollTo({ left: label.offsetLeft + label.offsetWidth / 2 - scroller.clientWidth / 2, behavior: smooth ? 'smooth' : 'auto' });
    }
    // The panel always opens in the same place, under the model. Bring it on screen, but
    // never so far that its title scrolls away.
    const box = panel.getBoundingClientRect();
    if (box.bottom > window.innerHeight) {
      const by = Math.min(box.bottom - window.innerHeight + 16, box.top - 16);
      window.scrollBy({ top: by, behavior: smooth ? 'smooth' : 'auto' });
    }
  }

  // A label, its leader and its dot are one callout: pointing at the label lights all three
  labels.forEach(label => {
    const id = label.dataset.facility;
    const light = on => {
      leaders.querySelector(`line[data-for="${id}"]`)?.classList.toggle('is-hover', on);
      dots.get(id)?.classList.toggle('is-hover', on);
    };
    // a mouse or the keyboard, not a tap: a tap has no 'leave', so the callout would stay lit
    label.addEventListener('pointerenter', event => event.pointerType === 'mouse' && light(true));
    label.addEventListener('pointerleave', () => light(false));
    label.addEventListener('focus', () => label.matches(':focus-visible') && light(true));
    label.addEventListener('blur', () => light(false));
    label.addEventListener('click', event => {
      event.stopPropagation();
      select(selected === id ? null : id);
    });
  });
  panel.querySelector('.panel-close').addEventListener('click', () => select(null));
  stage.addEventListener('click', () => select(null));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && selected) {
      const label = labels.find(item => item.dataset.facility === selected);
      select(null);
      label?.focus();
    }
  });

  // Camera rows in the panel and cards on the wall both reveal a wedge
  const pointers = [
    ...Array.from(panel.querySelectorAll('[data-wedge-for]')).map(element => [element, element.dataset.wedgeFor]),
    ...Array.from(document.querySelectorAll('.tile[data-camera]')).map(element => [element, element.dataset.camera])
  ];
  pointers.forEach(([element, id]) => {
    if (!wedges.has(id)) {
      return;
    }
    const soft = () => selected && facilityWedges(selected).includes(id);
    ['mouseenter', 'focus'].forEach(type => element.addEventListener(type, () => setWedge(id, true)));
    ['mouseleave', 'blur'].forEach(type => element.addEventListener(type, () => setWedge(id, Boolean(soft()), true)));
  });

  // ---- Sizing --------------------------------------------------------------------------

  // On narrow screens the stage is wider than the screen. The scroller's edges fade where
  // there is more to see, and a label the edge or its fade would cut waits off screen until it
  // is clear of both (its dot stays). Called by layout(), which redraws the leaders.
  function edges() {
    const max = scroller.scrollWidth - scroller.clientWidth;
    scroller.classList.toggle('is-scrollable', max > 1);
    scroller.classList.toggle('at-start', scroller.scrollLeft <= 1);
    scroller.classList.toggle('at-end', scroller.scrollLeft >= max - 1);
    // the clear view ends where an edge fade begins
    const left = scroller.scrollLeft;
    const from = left + (left > 1 ? FADE : 0);
    const to = left + scroller.clientWidth - (left < max - 1 ? FADE : 0);
    labels.forEach(label => {
      const cut = max > 1 && (label.offsetLeft < from || label.offsetLeft + label.offsetWidth > to);
      label.classList.toggle('is-cut', cut);
      leaders.querySelector(`line[data-for="${label.dataset.facility}"]`)?.classList.toggle('is-cut', cut);
    });
  }

  // Start at the centre of the summit
  if (scroller.scrollWidth > scroller.clientWidth) {
    scroller.scrollLeft = (scroller.scrollWidth - scroller.clientWidth) / 2;
    const hint = root.querySelector('[data-summit-hint]');
    if (hint) {
      hint.hidden = false;
    }
  }
  scroller.addEventListener('scroll', edges, { passive: true });

  let timer = 0;
  window.addEventListener('resize', () => {
    clearTimeout(timer);
    timer = setTimeout(layout, 120);
  });
  if (document.fonts?.ready) {
    document.fonts.ready.then(layout);
  }
  layout();
  const render = stage.querySelector('.summit-render');
  keepLit(render);

  // ---- Turning -------------------------------------------------------------------------

  const turnBox = root.querySelector('[data-summit-turn]');
  if (!turnBox || !root.dataset.views || !render) {
    return;
  }
  const heading = turnBox.querySelector('[data-turn-heading]');
  const compass = makeCompass(turnBox.querySelector('[data-compass]'));
  const still = window.matchMedia('(prefers-reduced-motion: reduce)');
  let data = null;
  let loading = null;
  const load = () => {
    loading ||= fetch(root.dataset.views).then(response => response.json()).then(json => {
      data = json;
    });
    return loading;
  };
  let spin = 0;          // the spin frame on screen
  let busy = false;
  const frames = new Map();
  const overlay = document.createElement('img');
  overlay.className = 'summit-spin';
  overlay.alt = '';
  overlay.hidden = true;
  render.after(overlay);
  const mod = i => ((i % data.spin.count) + data.spin.count) % data.spin.count;
  const frameUrl = i => data.spin.src.replace('{state}', render.dataset.state).replace('{i}', mod(i));
  const fetchFrame = i => {
    const url = frameUrl(i);
    if (!frames.has(url)) {
      const img = new Image();
      img.src = url;
      frames.set(url, img.decode().then(() => img, () => null));
    }
    return frames.get(url);
  };
  const ready = new Set();
  const show = i => {
    spin = i;
    compass.turn(data.views[0].az + i * data.spin.step_deg, still.matches);
    const url = frameUrl(i);
    if (ready.has(url)) {
      overlay.src = url;
    }
    fetchFrame(i).then(img => {
      if (img) {
        ready.add(url);
        if (mod(spin) === mod(i)) {
          overlay.src = url;
        }
      }
    });
  };
  const nameOf = az => COMPASS[Math.round(az / 22.5) % 16];

  async function begin() {
    await load();
    // the frame on screen goes up over the render before the render is hidden under it
    await fetchFrame(spin);
    overlay.src = frameUrl(spin);
    overlay.hidden = false;
    root.classList.add('is-turning');
    // every frame of this lighting, nearest first
    for (let d = 0; d <= data.spin.count / 2; d++) {
      fetchFrame(spin + d);
      fetchFrame(spin - d);
    }
  }

  async function setView(index) {
    const view = data.views[index];
    const light = view.states[render.dataset.state] || Object.values(view.states)[0];
    const next = new Image();
    next.srcset = `${light.src1440} 1440w, ${light.src} ${render.dataset.w}w`;
    next.sizes = render.sizes;
    next.src = light.src1440;
    await next.decode().catch(() => {});
    render.srcset = next.srcset;
    render.src = next.src;
    render.dataset.states = JSON.stringify(view.states);
    stage.style.setProperty('--mask', `url('${view.mask}')`);
    const at = new Map(view.facilities.map(facility => [facility.id, facility]));
    labels.forEach(label => {
      const facility = at.get(label.dataset.facility);
      if (facility) {
        label.dataset.at = facility.at.join(',');
        label.dataset.top = facility.top.join(',');
      }
    });
    dots.forEach((dot, id) => {
      const facility = at.get(id);
      if (facility) {
        dot.style.left = `${facility.top[0]}%`;
        dot.style.top = `${facility.top[1]}%`;
      }
    });
    view.cameras.forEach(camera => wedges.get(camera.id)?.setAttribute('points', camera.wedge.map(p => p.join(',')).join(' ')));
    heading.textContent = `Seen from the ${nameOf(view.az)}`;
    layout();
  }

  // Spin on to the station at `target` (a spin frame index), then show its full render
  async function settle(target) {
    const step = Math.sign(target - spin);
    while (spin !== target) {
      show(spin + step);
      if (!still.matches) {
        await new Promise(resolve => setTimeout(resolve, SPIN_MS));
      }
    }
    spin = mod(spin);
    await setView(spin / data.spin.every);
    await render.decode().catch(() => {});
    overlay.hidden = true;
    root.classList.remove('is-turning');
    busy = false;
  }

  turnBox.hidden = false;
  compass.turn(Number(root.dataset.az), true);
  heading.textContent = `Seen from the ${nameOf(Number(root.dataset.az))}`;
  turnBox.querySelectorAll('[data-turn]').forEach(button => button.addEventListener('click', async () => {
    if (busy) {
      return;
    }
    busy = true;
    await begin();
    settle(spin + Number(button.dataset.turn) * data.spin.every);
  }));

  // Drag: a mouse or pen anywhere, a finger only where the summit does not scroll sideways
  let drag = null;
  let dragged = false;
  stage.classList.add('can-turn');
  stage.addEventListener('dragstart', event => event.preventDefault());   // not the browser's image drag
  stage.addEventListener('pointerdown', event => {
    if (busy || event.button !== 0 || event.target.closest('button, a')) {
      return;
    }
    if (event.pointerType === 'touch' && scroller.scrollWidth > scroller.clientWidth) {
      return;
    }
    drag = { x: event.clientX, from: spin, id: event.pointerId, started: false };
    dragged = false;
  });
  stage.addEventListener('pointermove', async event => {
    if (!drag || event.pointerId !== drag.id) {
      return;
    }
    const dx = event.clientX - drag.x;
    if (!drag.started) {
      if (Math.abs(dx) < 6) {
        return;
      }
      drag.started = true;
      busy = true;
      dragged = true;
      stage.setPointerCapture(event.pointerId);
      stage.classList.add('is-dragging');
      await begin();
    }
    if (data) {
      show(drag.from + Math.round(dx / stage.clientWidth * DRAG_FRAMES));
    }
  });
  const release = () => {
    if (!drag) {
      return;
    }
    const started = drag.started;
    drag = null;
    stage.classList.remove('is-dragging');
    if (started && data) {
      settle(Math.round(spin / data.spin.every) * data.spin.every);
    }
  };
  stage.addEventListener('pointerup', release);
  stage.addEventListener('pointercancel', release);
  // a drag is not a click: it should not drop the chosen observatory
  stage.addEventListener('click', event => {
    if (dragged) {
      event.stopPropagation();
      dragged = false;
    }
  }, true);
}

/**
 * The compass: a ring lying on the ground, seen at the hero's tilt, with the cardinal letters
 * standing on it and a fixed wedge for the way the hero looks. turn(az) eases it round to a
 * view from the bearing `az` (the camera's bearing from the summit), the shorter way.
 */
function makeCompass(svg) {
  const NS = 'http://www.w3.org/2000/svg';
  const add = (name, attrs, parent = svg) => {
    const node = document.createElementNS(NS, name);
    Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
    parent.append(node);
    return node;
  };
  const [rx, ry] = RING;
  const at = (bearing, look, scale = 1) => {
    const a = (bearing - look) * Math.PI / 180;
    return [rx * scale * Math.sin(a), -ry * scale * Math.cos(a), Math.cos(a)];
  };
  add('ellipse', { cx: 0, cy: 0, rx, ry });
  const ticks = Array.from({ length: 16 }, (_, k) => [k * 22.5, add('circle', { class: 'tick', r: k % 2 ? 0.8 : 1.3 })]);
  const s = Math.sin(VIEW_DEG * Math.PI / 180);
  const c = Math.cos(VIEW_DEG * Math.PI / 180);
  add('path', { class: 'view', d: `M0 ${ry * 0.35} L${-rx * s * 0.62} ${-ry * c * 0.62} A${rx * 0.62} ${ry * 0.62} 0 0 1 ${rx * s * 0.62} ${-ry * c * 0.62} Z` });
  const letters = ['N', 'E', 'S', 'W'].map((letter, k) => {
    const text = add('text', letter === 'N' ? { class: 'north' } : {});
    text.textContent = letter;
    return [k * 90, text];
  });
  let shown = null;
  let target = 0;
  let frame = 0;
  const draw = look => {
    ticks.forEach(([bearing, tick]) => {
      const [x, y] = at(bearing, look);
      tick.setAttribute('cx', x.toFixed(2));
      tick.setAttribute('cy', y.toFixed(2));
    });
    letters.forEach(([bearing, text]) => {
      const [x, y, back] = at(bearing, look, 1.32);
      const near = (1 - back) / 2;   // 1 nearest the viewer, 0 across the ring
      text.setAttribute('x', x.toFixed(2));
      text.setAttribute('y', y.toFixed(2));
      text.setAttribute('font-size', (8 + 3 * near).toFixed(2));
      text.setAttribute('opacity', (0.5 + 0.5 * near).toFixed(2));
    });
  };
  const step = () => {
    shown += (target - shown) * 0.3;
    if (Math.abs(target - shown) < 0.05) {
      shown = target;
    }
    draw(shown);
    frame = shown === target ? 0 : requestAnimationFrame(step);
  };
  return {
    turn(az, now) {
      const look = az + 180;   // the hero looks across the summit, away from its camera
      target = shown === null ? look : shown + ((((look - shown) % 360) + 540) % 360 - 180);
      if (now || shown === null) {
        cancelAnimationFrame(frame);
        frame = 0;
        shown = target;
        draw(shown);
      } else if (!frame) {
        frame = requestAnimationFrame(step);
      }
    },
  };
}

/** Check the sky once a minute; fade the next lighting in over the render once it has loaded */
function keepLit(render) {
  if (!render?.dataset.states) {
    return;
  }
  const still = window.matchMedia('(prefers-reduced-motion: reduce)');
  let busy = false;
  const check = async () => {
    let states;
    try {
      states = JSON.parse(render.dataset.states);   // a turn changes them (the view's own)
    } catch (error) {
      return;
    }
    const want = lightingState(new Date());
    const s = states[want];
    if (busy || !s || want === render.dataset.state) {
      return;
    }
    busy = true;
    const next = render.cloneNode(false);
    next.removeAttribute('fetchpriority');
    next.srcset = `${s.src1440} 1440w, ${s.src} ${render.dataset.w}w`;
    next.src = s.src1440;
    next.alt = '';
    next.classList.add('is-next');
    try {
      await next.decode();
    } catch (error) {
      busy = false;
      return;
    }
    render.after(next);
    const settle = () => {
      render.srcset = next.srcset;
      render.src = next.src;
      render.dataset.state = want;
      next.remove();
      busy = false;
    };
    if (still.matches) {
      settle();
      return;
    }
    requestAnimationFrame(() => requestAnimationFrame(() => next.classList.add('is-in')));
    next.addEventListener('transitionend', () => render.decode().catch(() => {}).then(settle), { once: true });
  };
  setInterval(check, 60 * 1000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      check();
    }
  });
}
