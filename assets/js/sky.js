/**
 * The Sun at the Mauna Kea summit (low-precision NOAA algorithm), for painting the camera
 * page timeline. Checked against the values Subaru burns into its all-sky frames: altitude
 * within 0.01°. Angles are degrees; azimuth runs from north through east; altitudes are
 * geometric (no refraction).
 */

export const SITE = { lat: 19.8207, lon: -155.4681, elev: 4207 };

const D = Math.PI / 180;
const R = 180 / Math.PI;
const norm = a => ((a % 360) + 360) % 360;
const julian = date => date.getTime() / 86400000 + 2440587.5;
const centuries = j => (j - 2451545) / 36525;
const gmst = j => norm(280.46061837 + 360.98564736629 * (j - 2451545) + 0.000387933 * centuries(j) ** 2);
const obliquity = j => 23.439291 - 0.0130042 * centuries(j);

function eclipticToEquatorial(lam, beta, eps) {
  const l = lam * D, b = beta * D, e = eps * D;
  const ra = Math.atan2(Math.sin(l) * Math.cos(e) - Math.tan(b) * Math.sin(e), Math.cos(l));
  const dec = Math.asin(Math.sin(b) * Math.cos(e) + Math.cos(b) * Math.sin(e) * Math.sin(l));
  return [norm(ra * R), dec * R];
}

function horizontal(ra, dec, j, site) {
  const H = (gmst(j) + site.lon - ra) * D, d = dec * D, p = site.lat * D;
  const alt = Math.asin(Math.sin(p) * Math.sin(d) + Math.cos(p) * Math.cos(d) * Math.cos(H));
  const az = Math.atan2(-Math.sin(H) * Math.cos(d), Math.cos(p) * Math.sin(d) - Math.sin(p) * Math.cos(d) * Math.cos(H));
  return { alt: alt * R, az: norm(az * R) };
}

function sunEquatorial(j) {
  const T = centuries(j);
  const L0 = norm(280.46646 + 36000.76983 * T);
  const M = norm(357.52911 + 35999.05029 * T) * D;
  const C = (1.914602 - 0.004817 * T) * Math.sin(M) + 0.019993 * Math.sin(2 * M) + 0.000289 * Math.sin(3 * M);
  const lam = L0 + C - 0.00569 - 0.00478 * Math.sin((125.04 - 1934.136 * T) * D);
  const au = 1.000001018 * (1 - 0.016708634 ** 2) / (1 + 0.016708634 * Math.cos(M + C * D));
  const [ra, dec] = eclipticToEquatorial(lam, 0, obliquity(j));
  return { ra, dec, lam, au };
}

/**
 * Sun position: sun(new Date()) -> {alt: -31.2, az: 254.7}
 */
export function sun(date, site = SITE) {
  const j = julian(date), s = sunEquatorial(j);
  return horizontal(s.ra, s.dec, j, site);
}

/**
 * Moon position and lit fraction, low precision (about 1°, enough to tell whether it lights the
 * summit): moon(new Date()) -> {alt: 43.9, az: 140.2, illum: 0.58}. tools/sky_state.py has the
 * full series for the per-run sky state.
 */
export function moon(date, site = SITE) {
  const j = julian(date), d = j - 2451545;
  const L = norm(218.316 + 13.176396 * d);
  const M = norm(134.963 + 13.064993 * d) * D;     // the Moon's mean anomaly
  const F = norm(93.272 + 13.22935 * d) * D;       // its argument of latitude
  const E = norm(297.85 + 12.190749 * d) * D;      // its elongation
  const Ms = norm(357.529 + 0.98560028 * d) * D;   // the Sun's mean anomaly
  // the largest terms: equation of centre, evection, variation, annual equation
  const lam = L + 6.289 * Math.sin(M) + 1.274 * Math.sin(2 * E - M) + 0.658 * Math.sin(2 * E)
    - 0.186 * Math.sin(Ms) + 0.214 * Math.sin(2 * M) - 0.114 * Math.sin(2 * F);
  const beta = 5.128 * Math.sin(F) + 0.281 * Math.sin(M + F) + 0.278 * Math.sin(M - F) + 0.173 * Math.sin(2 * E - F);
  const [ra, dec] = eclipticToEquatorial(lam, beta, obliquity(j));
  const s = sunEquatorial(j);
  // elongation from the Sun, then the lit fraction from the phase angle (the Moon is ~1/390 as far)
  const cosE = Math.cos(beta * D) * Math.cos((lam - s.lam) * D);
  const elong = Math.acos(Math.max(-1, Math.min(1, cosE)));
  const phase = Math.atan2(Math.sin(elong), 1 / 390 - Math.cos(elong));
  // seen from the summit, not the Earth's centre: parallax lowers it by up to 0.95°
  const h = horizontal(ra, dec, j, site);
  return { alt: h.alt - 0.95 * Math.cos(h.alt * D), az: h.az, illum: (1 + Math.cos(phase)) / 2 };
}

/**
 * Which pre-rendered lighting of the summit model fits the sky at a moment: the state_rule in
 * data/summit-map.json, as layouts/partials/summit-state.html applies it to a snapshot's sky.
 * Returns dawn, morning, midday, afternoon, dusk, moonlit or night.
 */
export function lightingState(date, site = SITE) {
  const s = sun(date, site);
  const east = s.az < 180;
  if (s.alt >= 35) {
    return 'midday';
  }
  if (s.alt >= 10) {
    return east ? 'morning' : 'afternoon';
  }
  if (s.alt >= -6) {
    return east ? 'dawn' : 'dusk';
  }
  const m = moon(date, site);
  return m.alt > 5 && m.illum > 0.25 ? 'moonlit' : 'night';
}
