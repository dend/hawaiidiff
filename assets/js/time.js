/**
 * Times. Absolute times are rendered at build time in HST, written the North American way
 * ("November 28, 2026, 5:45 PM HST"); this module adds ages ("10 days ago") and the summit clock.
 */

const relativeFormat = new Intl.RelativeTimeFormat('en', { numeric: 'always' });
const clockFormat = new Intl.DateTimeFormat('en-US', {
  hour: 'numeric',
  minute: '2-digit',
  hour12: true,
  timeZone: 'Pacific/Honolulu'
});

const UNITS = [
  ['year', 365 * 86400],
  ['month', 30 * 86400],
  ['day', 86400],
  ['hour', 3600],
  ['minute', 60]
];

/** "14 minutes ago", "3 hours ago", "2 months ago" */
export function timeAgo(date) {
  const seconds = (date.getTime() - Date.now()) / 1000;
  if (seconds > -60) {
    return 'just now';
  }
  for (const [unit, size] of UNITS) {
    if (-seconds >= size) {
      return relativeFormat.format(Math.trunc(seconds / size), unit);
    }
  }
  return 'just now';
}

/** "4:14 PM" in HST */
export function hstClock(date) {
  return clockFormat.format(date).replace(/\s+/g, ' ');
}

export function updateRelativeTimes(root = document) {
  root.querySelectorAll('time[data-relative]').forEach(element => {
    const date = new Date(element.dateTime);
    if (!isNaN(date.getTime())) {
      element.textContent = timeAgo(date);
    }
  });
}

export function initRelativeTimes() {
  updateRelativeTimes();
  setInterval(updateRelativeTimes, 60 * 1000);
}
