// Hilfsfunktionen ohne Abhängigkeiten (Aufbau wie im Power-Tree-Panel)

export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "style" && typeof v === "object") {
      for (const [sk, sv] of Object.entries(v)) {
        if (sk.startsWith("--")) el.style.setProperty(sk, sv);
        else el.style[sk] = sv;
      }
    } else if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "value") el.value = v;
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

export function svg(tag, attrs = {}, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null && v !== false) el.setAttribute(k, v);
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

export function icon(path, size = 18) {
  return svg("svg", { width: size, height: size, viewBox: "0 0 24 24", "aria-hidden": "true", class: "ico" },
    svg("path", { d: path, fill: "currentColor" }));
}

// MDI-Pfade (Apache 2.0)
export const MDI = {
  brand: "M16,11.78L20.24,4.45L21.97,5.45L16.74,14.5L10.23,10.75L5.46,19H22V21H2V3H4V17.54L9.5,8L16,11.78Z",
  menu: "M3,6H21V8H3V6M3,11H21V13H3V11M3,16H21V18H3V16Z",
  refresh: "M17.65,6.35C16.2,4.9 14.21,4 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20C15.73,20 18.84,17.45 19.73,14H17.65C16.83,16.33 14.61,18 12,18A6,6 0 0,1 6,12A6,6 0 0,1 12,6C13.66,6 15.14,6.69 16.22,7.78L13,11H20V4L17.65,6.35Z",
  bolt: "M11,15H6L13,1V9H18L11,23V15Z",
  solar: "M3.33,16H11V13H4L3.33,16M13,16H20.67L20,13H13V16M21.11,18H13V22H22L21.11,18M2,22H11V18H2.89L2,22M11,8H13V11H11V8M15.76,7.21L17.18,5.79L19.3,7.91L17.89,9.33L15.76,7.21M4.71,7.91L6.83,5.79L8.24,7.21L6.12,9.33L4.71,7.91M3,2H6V4H3V2M18,2H21V4H18V2M12,1A5,5 0 0,1 17,6H7A5,5 0 0,1 12,1Z",
  clock: "M12,20A8,8 0 0,0 20,12A8,8 0 0,0 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20M12,2A10,10 0 0,1 22,12A10,10 0 0,1 12,22C6.47,22 2,17.5 2,12A10,10 0 0,1 12,2M12.5,7V12.25L17,14.92L16.25,16.15L11,13V7H12.5Z",
  calendar: "M19,19H5V8H19M16,1V3H8V1H6V3H5C3.89,3 3,3.89 3,5V19A2,2 0 0,0 5,21H19A2,2 0 0,0 21,19V5C21,3.89 20.1,3 19,3H18V1",
  info: "M13,9H11V7H13M13,17H11V11H13M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2Z",
  alert: "M13,14H11V10H13M13,18H11V16H13M1,21H23L12,2L1,21Z",
  plus: "M19,13H13V19H11V13H5V11H11V5H13V11H19V13Z",
  pencil: "M20.71,7.04C21.1,6.65 21.1,6 20.71,5.63L18.37,3.29C18,2.9 17.35,2.9 16.96,3.29L15.12,5.12L18.87,8.87M3,17.25V21H6.75L17.81,9.93L14.06,6.18L3,17.25Z",
  delete: "M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19Z",
  receipt: "M6,2A2,2 0 0,0 4,4V20A2,2 0 0,0 6,22H18A2,2 0 0,0 20,20V8L14,2H6M6,4H13V9H18V20H6V4M8,12V14H16V12H8M8,16V18H13V16H8Z",
  calculator: "M7,2H17A2,2 0 0,1 19,4V20A2,2 0 0,1 17,22H7A2,2 0 0,1 5,20V4A2,2 0 0,1 7,2M7,4V8H17V4H7M7,10V12H9V10H7M11,10V12H13V10H11M15,10V12H17V10H15M7,14V16H9V14H7M11,14V16H13V14H11M15,14V16H17V14H15M7,18V20H9V18H7M11,18V20H13V18H11M15,18V20H17V18H15Z",
  meter: "M12,16A3,3 0 0,1 9,13C9,11.88 9.61,10.9 10.5,10.39L20.21,4.77L14.68,14.35C14.18,15.33 13.17,16 12,16M12,3C13.81,3 15.5,3.5 16.97,4.32L14.87,5.53C14,5.19 13,5 12,5A8,8 0 0,0 4,13C4,15.21 4.89,17.21 6.34,18.65H6.35C6.74,19.04 6.74,19.67 6.35,20.06C5.96,20.45 5.32,20.45 4.93,20.07V20.07C3.12,18.26 2,15.76 2,13A10,10 0 0,1 12,3M22,13C22,15.76 20.88,18.26 19.07,20.07V20.07C18.68,20.45 18.05,20.45 17.66,20.06C17.27,19.67 17.27,19.04 17.66,18.65V18.65C19.11,17.2 20,15.21 20,13C20,12 19.81,11 19.46,10.1L20.67,8C21.5,9.5 22,11.18 22,13Z",
  leaf: "M17,8C8,10 5.9,16.17 3.82,21.34L5.71,22L6.66,19.7C7.14,19.87 7.64,20 8,20C19,20 22,3 22,3C21,5 14,5.25 9,6.25C4,7.25 2,11.5 2,13.5C2,15.5 3.75,17.25 3.75,17.25C7,8 17,8 17,8Z",
};

const NF = new Map();
function nf(digits) {
  if (!NF.has(digits)) NF.set(digits, new Intl.NumberFormat("de-AT", { minimumFractionDigits: digits, maximumFractionDigits: digits }));
  return NF.get(digits);
}
export const num = (v, digits = 2) => (v === null || v === undefined || Number.isNaN(v) ? "–" : nf(digits).format(v));
export const eur = (v, digits = 2) => `${num(v, digits)} €`;
export const ct = (v, digits = 2) => `${num(v, digits)} ct`;
export const kwh = (v, digits = 0) => `${num(v, digits)} kWh`;

const MONTHS = ["Jän", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
const MONTHS_LONG = ["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
export function monthLabel(key, long = false) {
  const [y, m] = key.split("-").map(Number);
  return long ? `${MONTHS_LONG[m - 1]} ${y}` : `${MONTHS[m - 1]} ${String(y).slice(2)}`;
}
// Zeiten in der Zeitzone von Home Assistant (Benutzerprofil "Server") anzeigen,
// außer der Benutzer hat "lokal" gewählt
export const zone = { tz: undefined };
export function setTimeZone(hass) {
  zone.tz = hass?.locale?.time_zone === "local" ? undefined : hass?.config?.time_zone || undefined;
}
const DTF = new Map();
export function fmt(d, opts) {
  const key = JSON.stringify(opts) + zone.tz;
  if (!DTF.has(key)) DTF.set(key, new Intl.DateTimeFormat("de-AT", { ...opts, timeZone: zone.tz }));
  return DTF.get(key).format(d instanceof Date ? d : new Date(d));
}
let HOURS;
export function hourOf(d) {
  if (!HOURS || HOURS.tz !== zone.tz) HOURS = { tz: zone.tz, f: new Intl.DateTimeFormat("en-GB", { hour: "numeric", hourCycle: "h23", timeZone: zone.tz }) };
  return Number(HOURS.f.formatToParts(d instanceof Date ? d : new Date(d)).find((p) => p.type === "hour").value);
}
export function dateLabel(iso) {
  // reines Datum ("2026-04-01") nicht über UTC verschieben
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (m) return `${m[3]}.${m[2]}.${m[1]}`;
  return fmt(iso, { day: "2-digit", month: "2-digit", year: "numeric" });
}
export function timeLabel(iso) {
  return fmt(iso, { hour: "2-digit", minute: "2-digit" });
}
export function dayLabel(d) {
  return fmt(d, { weekday: "short", day: "numeric", month: "numeric" });
}

// "Schöne" Achsenschritte
export function niceTicks(max, count = 4) {
  if (!(max > 0)) return [0, 1];
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((f) => f * mag).find((s) => s >= raw);
  const ticks = [];
  for (let v = 0; v <= max + step * 0.001; v += step) ticks.push(+v.toFixed(10));
  if (ticks[ticks.length - 1] < max) ticks.push(+(ticks[ticks.length - 1] + step).toFixed(10));
  return ticks;
}

export function debounce(fn, ms) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

export function fireMoreInfo(node, entityId) {
  node.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }));
}

// Kategorien der Rechnung: feste Reihenfolge und Farbe (validierte Palette, siehe style.js)
export const CATS = [
  { key: "energie", label: "Energie", color: "var(--gi-c1)" },
  { key: "netz", label: "Netz", color: "var(--gi-c2)" },
  { key: "abgaben", label: "Abgaben", color: "var(--gi-c3)" },
  { key: "grundpreise", label: "Grundpreise", color: "var(--gi-c4)" },
];
export const UST = { key: "ust", label: "USt", color: "var(--gi-neutral)" };

export const TYPE_LABEL = {
  fixed: "Fixpreis",
  time_window: "Fixpreis mit Zeitfenster",
  monthly_index: "Monatspreis (Börsenindex)",
  spot: "¼-stündlich (EPEX Spot)",
};
