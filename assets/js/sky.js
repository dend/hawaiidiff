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
