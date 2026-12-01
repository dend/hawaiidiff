/**
 * Inlined right after the hero render (summit-hero.html), so it runs before first paint: swap
 * the render to the lighting of the summit's sky at this moment, if the build picked another
 * (it lights the model for the newest snapshot, which may be hours old). summit.js keeps it
 * current while the page is open.
 */
import { lightingState } from './sky.js';

const img = document.currentScript?.previousElementSibling;
if (img?.dataset.states) {
  try {
    const states = JSON.parse(img.dataset.states);
    const want = lightingState(new Date());
    const s = states[want];
    if (s && want !== img.dataset.state) {
      img.srcset = `${s.src1440} 1440w, ${s.src} ${img.dataset.w}w`;
      img.src = s.src1440;
      img.dataset.state = want;
    }
  } catch (error) {
    // the build's lighting stays
  }
}
