// Reiter "Verbrauch": Mengen je Monat ohne Preise, Vergleich der Jahre
import { MDI, h, kwh, num } from "./util.js";
import { columnChart, groupedChart } from "./charts.js";

const MONTHS = ["Jän", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
const MONTHS_LONG = ["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
const MAX_YEARS = 4;
// eine Farbe, älteres Jahr heller (sequenziell statt Regenbogen)
const STEPS = [25, 45, 68, 100];
const shade = (base, i, n) => `color-mix(in srgb, ${base} ${STEPS[STEPS.length - n + i]}%, var(--gi-card))`;
const pct = (a, b) => (b ? ((a - b) / b) * 100 : null);
const signedPct = (v) => (v === null ? "–" : `${v >= 0 ? "+" : "−"}${num(Math.abs(v), 1)}`);

export class ConsumptionView {
  constructor(panel) {
    this.p = panel;
    this.data = null;
    this.kind = "import";
  }

  async load() {
    this.data = null;
    this.p.renderView();
    try {
      this.data = await this.p.ws("gridinsight/consumption");
    } catch (err) {
      this.data = { error: err.message ?? String(err) };
    }
    if (this.p.tab === "usage") this.p.renderView();
  }

  view() {
    const wrap = h("div");
    const d = this.data;
    if (!d) {
      wrap.append(h("div", { class: "panel" }, h("div", { class: "loading" }, "Lese Zählerdaten …")));
      return wrap;
    }
    if (d.error) {
      wrap.append(h("div", { class: "panel" }, h("p", { class: "muted" }, `Fehler: ${d.error}`)));
      return wrap;
    }
    if (!d.months.length) {
      wrap.append(h("div", { class: "panel" }, h("p", { class: "muted" }, "Noch keine Zählerdaten in der Langzeitstatistik.")));
      return wrap;
    }
    const exp = this.kind === "export";
    const field = exp ? "export_kwh" : "import_kwh";
    const byKey = Object.fromEntries(d.months.map((m) => [m.month, m]));
    const years = [...new Set(d.months.map((m) => Number(m.month.slice(0, 4))))].sort();
    const shown = years.slice(-MAX_YEARS);
    const now = new Date();
    const curYear = now.getFullYear();
    const curMonth = now.getMonth() + 1;
    // Monate mit deutlich zu wenigen Stundenwerten = Datenlücke
    const gap = (m) => {
      if (!m) return false;
      const [y, mo] = m.month.split("-").map(Number);
      const days = m.partial ? now.getDate() : new Date(y, mo, 0).getDate();
      return m.hours < days * 24 * 0.8;
    };
    const value = (y, mo) => byKey[`${y}-${String(mo).padStart(2, "0")}`]?.[field] ?? null;

    if (d.has_export) {
      wrap.append(h("div", { class: "row wrap", style: { marginBottom: "16px" } },
        h("div", { class: "toggle" },
          h("button", { class: exp ? "" : "on", onclick: () => { this.kind = "import"; this.p.renderView(); } }, "Bezug"),
          h("button", { class: exp ? "on" : "", onclick: () => { this.kind = "export"; this.p.renderView(); } }, "Einspeisung")),
        h("span", { class: "muted small" }, "Mengen aus der Langzeitstatistik des Zählers, ohne Preise")));
    }

    // Kacheln: laufendes Jahr gegen Vorjahr (gleicher Zeitraum), letzte 12 Monate gegen die 12 davor
    const sumRange = (from, to) => d.months.filter((m) => m.month >= from && m.month <= to).reduce((s, m) => s + m[field], 0);
    const key = (y, mo) => `${y}-${String(mo).padStart(2, "0")}`;
    const ytd = sumRange(key(curYear, 1), key(curYear, curMonth));
    const ytdPrev = sumRange(key(curYear - 1, 1), key(curYear - 1, curMonth));
    const back = (n) => { const dt = new Date(curYear, curMonth - 1 - n, 1); return key(dt.getFullYear(), dt.getMonth() + 1); };
    const last12 = sumRange(back(11), back(0));
    const prev12 = sumRange(back(23), back(12));
    const hasPrevYear = years.includes(curYear - 1);
    const label = exp ? "Einspeisung" : "Bezug";
    wrap.append(h("div", { class: "grid tiles" },
      this.p.tile({ label: `${label} ${curYear}`, icon: exp ? MDI.solar ?? MDI.bolt : MDI.bolt, value: num(ytd, 0), unit: "kWh", foot: `Jän–${MONTHS[curMonth - 1]} (laufend)` }),
      this.p.tile({ label: "gegenüber Vorjahr", icon: MDI.calculator, value: hasPrevYear ? signedPct(pct(ytd, ytdPrev)) : "–", unit: hasPrevYear ? "%" : "",
        foot: hasPrevYear ? `${curYear - 1}: ${kwh(ytdPrev)}` : "keine Daten vom Vorjahr" }),
      this.p.tile({ label: "letzte 12 Monate", icon: MDI.meter, value: num(last12, 0), unit: "kWh",
        foot: prev12 ? `davor ${kwh(prev12)} · ${signedPct(pct(last12, prev12))} %` : "zu wenig Daten" }),
    ));

    const base = exp ? "var(--gi-feed)" : "var(--gi-c1)";
    const series = shown.map((y, i) => ({
      label: String(y),
      color: shade(base, i, shown.length),
      faded: MONTHS.map((_, j) => y === curYear && j + 1 === curMonth),
    }));
    const groups = MONTHS.map((lbl, j) => {
      const gaps = shown.filter((y) => gap(byKey[key(y, j + 1)]));
      return {
        label: lbl,
        title: MONTHS_LONG[j],
        values: shown.map((y) => value(y, j + 1)),
        extra: gaps.length ? [{ label: "Datenlücke", value: gaps.join(", ") }] : [],
      };
    });
    wrap.append(h("div", { class: "grid" }, h("div", { class: "panel span-all" },
      h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, `${label} je Monat im Jahresvergleich`),
        h("div", { class: "sub" }, "je Monat eine Säule pro Jahr – höher = mehr kWh, unabhängig vom Preis"))),
      groupedChart({ groups, series, height: 280 }),
      h("div", { class: "legend" }, series.map((s) => h("span", { class: "item" }, h("span", { class: "key", style: { background: s.color } }), s.label)),
        h("span", { class: "item" }, "· laufender Monat blasser"),
        years.length > MAX_YEARS ? h("span", { class: "item" }, `· ältere Jahre in der Tabelle`) : null))));

    // Verlauf über alle Monate
    const all = d.months.filter((m) => m.import_kwh > 0 || m.export_kwh > 0);
    wrap.append(h("div", { class: "grid" }, h("div", { class: "panel span-all" },
      h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, `${label} – Verlauf`), h("div", { class: "sub" }, "alle Monate mit Zählerdaten"))),
      columnChart({
        items: all.map((m) => ({
          label: `${MONTHS[Number(m.month.slice(5)) - 1]} ${m.month.slice(2, 4)}`,
          title: `${MONTHS_LONG[Number(m.month.slice(5)) - 1]} ${m.month.slice(0, 4)}${m.partial ? " (laufend)" : ""}`,
          values: { v: m[field] },
          total: m[field],
          faded: m.partial,
          flag: gap(m),
          extra: gap(m) ? [{ label: "Hinweis", value: "Datenlücke im Zähler" }] : [],
        })),
        cats: [{ key: "v", label, color: base }],
        unit: "kWh", digits: 0, height: 220, sumLabel: label, valueLabels: all.length <= 24,
      }),
      all.some(gap) ? h("div", { class: "legend" }, h("span", { class: "item" },
        `Datenlücke (weniger als 80 % der Stundenwerte): ${all.filter(gap).map((m) => `${MONTHS_LONG[Number(m.month.slice(5)) - 1]} ${m.month.slice(0, 4)}`).join(", ")}`)) : null)));

    // Jahre als Tabelle
    const rows = years.slice().reverse().map((y, idx, arr) => {
      const ms = d.months.filter((m) => m.month.startsWith(`${y}-`));
      const imp = ms.reduce((s, m) => s + m.import_kwh, 0);
      const ex = ms.reduce((s, m) => s + m.export_kwh, 0);
      const complete = ms.length === 12 && !ms.some((m) => m.partial) && !ms.some(gap);
      const prev = arr[idx + 1];
      const pms = prev ? d.months.filter((m) => m.month.startsWith(`${prev}-`)) : [];
      const prevComplete = pms.length === 12 && !pms.some(gap);
      const pImp = pms.reduce((s, m) => s + m.import_kwh, 0);
      return h("tr", {},
        h("td", {}, String(y), y === curYear ? " (laufend)" : ""),
        h("td", {}, String(ms.length)),
        h("td", {}, num(imp, 0)),
        h("td", {}, complete && prevComplete ? `${signedPct(pct(imp, pImp))} %` : "–"),
        d.has_export ? h("td", {}, num(ex, 0)) : null,
        d.has_export ? h("td", {}, num(imp - ex, 0)) : null,
        h("td", { class: "muted" }, ms.some(gap) ? `Lücke: ${ms.filter(gap).map((m) => MONTHS[Number(m.month.slice(5)) - 1]).join(", ")}` : ""));
    });
    wrap.append(h("div", { class: "panel" }, h("h2", {}, "Jahre als Tabelle"),
      h("div", { class: "sub" }, "kWh; Veränderung nur zwischen vollständigen Jahren ohne Datenlücke"),
      h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", {}, "Jahr"), h("th", {}, "Monate"), h("th", {}, "Bezug kWh"), h("th", {}, "± Vorjahr"),
          d.has_export ? [h("th", {}, "Einspeisung kWh"), h("th", {}, "Bezug − Einspeisung")] : null, h("th", {}, ""))),
        h("tbody", {}, rows)))));
    if (d.notes?.length) wrap.append(this.p.notes(d.notes));
    return wrap;
  }
}
