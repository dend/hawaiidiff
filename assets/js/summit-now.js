/**
 * The masthead's readouts, kept current to the minute: the time at the summit ("2:52 PM HST")
 * and the last update, which says "Today" or "Yesterday" once those words are true for the
 * reader ("Yesterday, 5:45 PM", where the build writes "November 28, 5:45 PM"). It also retires the
 * glow of the newest run's dawn or dusk from the masthead's sky once that has passed (head.html
 * sets the same class before first paint).
 */
import { hstClock } from './time.js';

const SUN_GONE_MS = 75 * 60 * 1000;
const hstDay = new Intl.DateTimeFormat('en-US', { timeZone: 'Pacific/Honolulu', year: 'numeric', month: 'numeric', day: 'numeric' });
const hstMonthDay = new Intl.DateTimeFormat('en-US', { timeZone: 'Pacific/Honolulu', month: 'long', day: 'numeric' });

/** "Today, 5:45 PM", "Yesterday, 5:45 PM" or "November 26, 5:45 PM", in HST */
function updatedText(run, now) {
  const day = hstDay.format(run);
  let words = hstMonthDay.format(run);
  if (day === hstDay.format(now)) {
    words = 'Today';
  } else if (day === hstDay.format(new Date(now.getTime() - 86400 * 1000))) {
    words = 'Yesterday';
  }
  return `${words}, ${hstClock(run)}`;
}

export function initSummitNow() {
  const element = document.querySelector('[data-summit-now]');
  const clock = element?.querySelector('[data-summit-clock]');
  if (!clock) {
    return;
  }
  const updated = document.querySelector('[data-updated]');
  const run = new Date(updated?.dateTime);
  const update = () => {
    const now = new Date();
    clock.textContent = `${hstClock(now)} HST`;
    if (!isNaN(run)) {
      updated.textContent = updatedText(run, now);
      document.documentElement.classList.toggle('sun-gone', now - run > SUN_GONE_MS);
    }
  };
  update();
  element.classList.remove('is-pending');
  setInterval(update, 60 * 1000);
}
