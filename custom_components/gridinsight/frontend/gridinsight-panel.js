// GridInsight-Panel: Übersicht, Monate, Tarife (Aufbau und Optik wie das Power-Tree-Panel)
import { STYLE } from "./style.js";
import { CATS, MDI, TYPE_LABEL, UST, ct, dateLabel, eur, h, icon, kwh, monthLabel, num, setTimeZone, timeLabel } from "./util.js";
import { columnChart, lineChart, signedChart, sparkline, stackBar } from "./charts.js";
import { ConsumptionView } from "./consumption-view.js";
import { PricesView } from "./prices-view.js";
import { OwnTariffsView } from "./own-tariffs-view.js";
import { InvoicesView } from "./invoices-view.js";

const TABS = [["overview", "Übersicht"], ["months", "Monate"], ["usage", "Verbrauch"], ["tariffs", "Tarife"], ["invoices", "Rechnungen"]];
const REFRESH_MS = 30000;
const PRICE_PARTS = [
  { key: "energie", label: "Energie", color: "var(--gi-c1)" },
  { key: "netz", label: "Netz", color: "var(--gi-c2)" },
  { key: "abgaben", label: "Abgaben", color: "var(--gi-c3)" },
  UST,
];
const FIXED_LABEL = {
  grundpreis_energie: "Grundpreis Energie",
  netznutzung_grundpreis: "Netz-Grundpreis",
  erneuerbaren_foerderbeitrag_lp: "EAG-Förderbeitrag",
  erneuerbaren_foerderpauschale: "EAG-Förderpauschale",
  messentgelt: "Messentgelt",
  messentgelt_einspeisung: "Messentgelt Einspeisung",
};
const FIXED_TITLE = {
  erneuerbaren_foerderbeitrag_lp: "Erneuerbaren-Förderbeitrag, Leistungsanteil",
  erneuerbaren_foerderpauschale: "Erneuerbaren-Förderpauschale",
};
const BAND_LABEL = {
  sommertarif: "Reduzierter Sommertarif",
  sommer_niedertarif: "Sommer-Niedertarif (Netz)",
  tag: "Tagtarif",
  nacht: "Nachttarif",
};

class GridInsightPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.tab = "overview";
    this.entryId = null;
    this.ov = null;
    this.curve = null;
    this.monthsData = null;
    this.monthCount = 12;
    this.cmp = null;
    this.cmpRange = null;
    this.invoices = new InvoicesView(this);
    this.usage = new ConsumptionView(this);
    this.prices = new PricesView(this);
    this.own = new OwnTariffsView(this);
    this.hiddenCats = new Set();
    this.perKwh = false;
  }

  connectedCallback() {
    this._fit = () => {
      const vh = window.visualViewport?.height ?? window.innerHeight;
      const top = Math.max(0, this.getBoundingClientRect().top);
      this.style.height = `${Math.max(240, Math.floor(vh - top))}px`;
    };
    this._fit();
    requestAnimationFrame(this._fit);
    window.addEventListener("resize", this._fit);
    this._timer = setInterval(() => this.refresh(), REFRESH_MS);
  }

  disconnectedCallback() {
    window.removeEventListener("resize", this._fit);
    clearInterval(this._timer);
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this.toggleAttribute("sidebar-hidden", hass?.dockedSidebar === "always_hidden");
    this.toggleAttribute("dark", !!hass?.themes?.darkMode);
    setTimeZone(hass);
    if (first) this.load();
  }

  get hass() {
    return this._hass;
  }

  set narrow(v) {
    this.toggleAttribute("narrow", !!v);
  }

  set panel(v) {
    this._panel = v;
  }

  ws(type, extra = {}) {
    return this.hass.callWS({ type, ...(this.entryId ? { entry_id: this.entryId } : {}), ...extra });
  }

  // ── Daten ────────────────────────────────────────────────────────────────
  async load() {
    this.renderShell();
    try {
      const { entries } = await this.hass.callWS({ type: "gridinsight/entries" });
      this.entries = entries;
      if (!entries.length) {
        this.main.replaceChildren(h("p", { class: "empty" }, "GridInsight ist noch nicht eingerichtet (Einstellungen → Geräte & Dienste)."));
        return;
      }
      this.entryId = entries[0].entry_id;
      this.renderEntrySelect();
      await this.refresh(true);
    } catch (err) {
      this.main.replaceChildren(h("p", { class: "empty" }, `GridInsight konnte nicht geladen werden: ${err.message ?? err}`));
    }
  }

  async refresh(force = false) {
    if (!this.hass || !this.entryId || document.hidden) return;
    try {
      this.ov = await this.ws("gridinsight/overview");
      const curveAge = this._curveAt ? Date.now() - this._curveAt : Infinity;
      if (force || !this.curve || curveAge > 10 * 60000 || new Date(this.curve.end) < new Date()) {
        this.curve = await this.ws("gridinsight/price_curve");
        this._curveAt = Date.now();
      }
      this.stamp.textContent = `Stand ${timeLabel(new Date())}`;
      if (this.tab === "overview" || force) this.renderView();
    } catch (err) {
      console.error("GridInsight", err);
      this.stamp.textContent = "Aktualisierung fehlgeschlagen";
    }
  }

  async loadMonths() {
    this.monthsData = null;
    this.renderView();
    try {
      this.monthsData = await this.ws("gridinsight/months", { count: this.monthCount });
    } catch (err) {
      this.monthsData = { error: err.message ?? String(err) };
    }
    if (this.tab === "months") this.renderView();
  }

  async loadCompare(range = null) {
    this.cmp = null;
    this.cmpRange = range;
    this.renderView();
    try {
      this.cmp = await this.ws("gridinsight/compare", range ?? {});
    } catch (err) {
      this.cmp = { error: err.message ?? String(err) };
    }
    if (this.tab === "tariffs") this.renderView();
  }

  // ── Gerüst ───────────────────────────────────────────────────────────────
  renderShell() {
    const root = this.shadowRoot;
    root.replaceChildren();
    root.append(h("style", {}, STYLE));
    this.tabBtns = TABS.map(([key, label]) => h("button", { class: `tab${key === this.tab ? " active" : ""}`, onclick: () => this.setTab(key) }, label));
    this.stamp = h("span", { class: "stamp" });
    this.entrySlot = h("span");
    root.append(
      h("header", {},
        h("button", { class: "icon-btn menu-btn", title: "Menü", onclick: () => this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true })) }, icon(MDI.menu, 22)),
        h("div", { class: "brand" }, icon(MDI.brand, 22), h("span", {}, "GridInsight")),
        h("nav", { class: "tabs" }, this.tabBtns),
        h("div", { class: "spacer" }),
        this.entrySlot,
        this.stamp,
        h("button", { class: "icon-btn", title: "Aktualisieren", onclick: () => this.reloadTab() }, icon(MDI.refresh, 20)),
      ),
    );
    this.main = h("main", {}, h("div", { class: "loading" }, "Lade …"));
    root.append(this.main);
  }

  renderEntrySelect() {
    if (this.entries.length < 2) {
      this.entrySlot.replaceChildren();
      return;
    }
    const sel = h("select", {
      onchange: (e) => {
        this.entryId = e.target.value;
        this.monthsData = null;
        this.cmp = null;
        this.curve = null;
        this.invoices = new InvoicesView(this);
        this.usage = new ConsumptionView(this);
        this.prices = new PricesView(this);
        this.own = new OwnTariffsView(this);
        if (this.tab === "invoices") this.invoices.load();
        if (this.tab === "usage") this.usage.load();
        this.refresh(true);
      },
    }, this.entries.map((e) => h("option", { value: e.entry_id, selected: e.entry_id === this.entryId }, e.title)));
    this.entrySlot.replaceChildren(sel);
  }

  setTab(key) {
    this.tab = key;
    this.tabBtns.forEach((b, i) => b.classList.toggle("active", TABS[i][0] === key));
    if (key === "months" && !this.monthsData) this.loadMonths();
    else if (key === "tariffs" && !this.cmp) {
      this.loadCompare();
      if (!this.prices.data) this.prices.load();
    } else if (key === "usage" && !this.usage.data) this.usage.load();
    else if (key === "invoices" && !this.invoices.data) this.invoices.load();
    else this.renderView();
  }

  reloadTab() {
    if (this.tab === "months") this.loadMonths();
    else if (this.tab === "invoices") this.invoices.load();
    else if (this.tab === "usage") this.usage.load();
    else if (this.tab === "tariffs") {
      this.refresh(true);
      this.prices.load();
      this.loadCompare(this.cmpRange);
    } else this.refresh(true);
  }

  renderView() {
    if (!this.ov) return;
    const scroll = this.main.scrollTop;
    const view = {
      overview: () => this.viewOverview(), months: () => this.viewMonths(), tariffs: () => this.viewTariffs(), invoices: () => this.invoices.view(),
      usage: () => this.usage.view(),
    }[this.tab]();
    this.main.replaceChildren(view);
    this.main.scrollTop = scroll;
  }

  // ── Übersicht ────────────────────────────────────────────────────────────
  viewOverview() {
    const o = this.ov;
    const wrap = h("div");
    const p = o.price;
    const per = o.periods;
    const feedYear = o.feed_in_periods?.year;
    const power = o.power_kw;
    const tiles = h("div", { class: "grid tiles" },
      this.tile({
        hero: true, label: "Strompreis jetzt", icon: MDI.bolt,
        value: p ? num(p.total, 2) : "–", unit: "ct/kWh",
        foot: p ? `davon Energie ${ct(p.energy)} · brutto` : (o.price_error ?? "kein Preis"),
      }),
      this.tile({
        label: "Kosten pro Stunde", icon: MDI.clock,
        value: o.cost_per_hour !== undefined ? num(o.cost_per_hour, 2) : "–", unit: "€/h",
        foot: power === null || power === undefined ? "keine Leistungsmessung" : power >= 0 ? `bei ${num(power, 2)} kW Bezug` : `Einspeisung ${num(-power, 2)} kW`,
      }),
      this.tile({ label: "Heute", value: num(per.day.total, 2), unit: "€", foot: `${kwh(per.day.kwh, 1)} · inkl. Grundpreise` }),
      this.tile({ label: "Dieser Monat", value: num(per.month.total, 2), unit: "€", foot: `${kwh(per.month.kwh)} · ${eur(per.month.fixed)} Grundpreise` }),
      this.tile({ label: `Jahr ${new Date(o.now).getFullYear()}`, value: num(per.year.total, 0), unit: "€", foot: `${kwh(per.year.kwh)} · Ø ${per.year.kwh >= 1 ? ct(per.year.total / per.year.kwh * 100, 1) : "–"}/kWh` }),
      feedYear ? this.tile({ label: "Einspeisung Jahr", icon: MDI.solar, value: num(feedYear.revenue, 0), unit: "€", foot: `${kwh(feedYear.kwh)} · ${o.feed_in ? ct(o.feed_in.price) + "/kWh jetzt" : "kein Tarif"}` }) : null,
    );
    wrap.append(tiles);

    const row = h("div", { class: "grid" });
    row.append(this.panelPriceParts(), this.panelFixed());
    if (o.feed_in) row.append(this.panelFeedIn());
    wrap.append(row);
    wrap.append(h("div", { class: "grid" }, this.panelCurve()));
    return wrap;
  }

  tile({ label, value, unit, foot, icon: ic, hero }) {
    return h("div", { class: `tile${hero ? " hero" : ""}` },
      h("div", { class: "label" }, ic ? icon(ic, 16) : null, label),
      h("div", { class: "value" }, value, unit ? h("span", { class: "unit" }, unit) : null),
      foot ? h("div", { class: "foot", title: foot }, foot) : null,
    );
  }

  panelPriceParts() {
    const o = this.ov;
    const p = o.price;
    const box = h("div", { class: "panel span2" });
    const c = o.contract;
    box.append(h("div", { class: "panel-head" },
      h("div", {}, h("h2", {}, "Woraus sich der Preis zusammensetzt"),
        h("div", { class: "sub" }, c ? `${c.name}${c.oeko_plus ? " · Öko+" : ""} · ct/kWh brutto, ohne Grundpreise` : "kein Liefervertrag")),
      h("div", { class: "row wrap" },
        p && p.energy_band !== "normal" ? h("span", { class: "badge accent" }, BAND_LABEL[p.energy_band] ?? p.energy_band) : null,
        p && p.grid_band !== "normal" ? h("span", { class: "badge accent" }, BAND_LABEL[p.grid_band] ?? p.grid_band) : null,
        p?.estimated ? h("span", { class: "badge warn" }, icon(MDI.alert, 14), "geschätzt") : null)));
    if (!p) {
      box.append(h("p", { class: "muted" }, o.price_error ?? "Kein Preis verfügbar."));
      return box;
    }
    // Gruppen netto ausweisen, USt als eigenes Segment – so ergibt die Summe genau den Bruttopreis
    const parts = PRICE_PARTS.map((part) => ({ ...part, value: p.parts[part.key] ?? 0 }));
    box.append(stackBar(parts));
    const net = p.net;
    const rows = [
      ["Energie", net.energie, "var(--gi-c1)"],
      ["Öko+ Aufpreis", net.oeko_plus, "var(--gi-c1)"],
      ["Netznutzung", net.netznutzung, "var(--gi-c2)"],
      ["Netzverlust", net.netzverlust, "var(--gi-c2)"],
      ["Erneuerbaren-Förderbeitrag", net.erneuerbaren_foerderbeitrag, "var(--gi-c3)"],
      ["Elektrizitätsabgabe", net.elektrizitaetsabgabe, "var(--gi-c3)"],
      [`USt ${num(p.vat_rate * 100, 0)} %`, p.parts.ust, "var(--gi-neutral)"],
    ].filter((r) => r[1]);
    const max = Math.max(...rows.map((r) => r[1]));
    const bars = h("div", { class: "bars" });
    for (const [label, value, color] of rows) {
      bars.append(
        h("div", { class: "name" }, h("span", { class: "key", style: { background: color } }), h("span", {}, label)),
        h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${(value / max) * 100}%`, background: color } })),
        h("div", { class: "val" }, ct(value, 3)),
      );
    }
    bars.append(h("div", { class: "sep" }), h("div", { class: "name total" }, "Summe brutto"), h("div"), h("div", { class: "val total" }, ct(p.total, 2)));
    box.append(bars);
    box.append(h("div", { class: "legend" }, "Einzelwerte netto; der Balken oben zeigt Energie, Netz und Abgaben netto plus USt.", p.spot !== null ? ` Börsenpreis jetzt ${ct(p.spot)}.` : ""));
    return box;
  }

  panelFixed() {
    const f = this.ov.fixed;
    const box = h("div", { class: "panel" });
    box.append(h("h2", {}, "Fixkosten pro Jahr"), h("div", { class: "sub" }, "brutto, tageweise anteilig in den Kosten enthalten"));
    const items = Object.entries(f.components).sort((a, b) => b[1] - a[1]);
    const max = Math.max(...items.map((i) => i[1]), 1);
    const bars = h("div", { class: "bars wide" });
    for (const [key, value] of items) {
      bars.append(
        h("div", { class: "name" }, h("span", { title: FIXED_TITLE[key] ?? "" }, FIXED_LABEL[key] ?? key)),
        h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${(value / max) * 100}%`, background: "var(--gi-c4)" } })),
        h("div", { class: "val" }, eur(value)),
      );
    }
    bars.append(h("div", { class: "sep" }), h("div", { class: "name total", style: { gridColumn: "span 2" } }, h("span", {}, "Summe ", h("span", { class: "muted small", style: { fontWeight: 400 } }, `· ${eur(f.total_gross / 12)} pro Monat`))), h("div", { class: "val total" }, eur(f.total_gross)));
    box.append(bars);
    return box;
  }

  panelFeedIn() {
    const f = this.ov.feed_in;
    const box = h("div", { class: "panel" });
    box.append(h("h2", {}, icon(MDI.solar, 18), "Einspeisung"), h("div", { class: "sub" }, `${f.name}${f.index_month ? ` · Referenzmonat ${f.index_month}` : ""}`));
    box.append(h("div", { class: "tile", style: { border: 0, padding: 0 } },
      h("div", { class: "value" }, num(f.price, 2), h("span", { class: "unit" }, "ct/kWh")),
      h("div", { class: "foot" }, f.tier_label ?? (f.estimated ? "geschätzt" : "aktuelle Vergütung"))));
    if (f.tiers?.length) {
      const limit = f.tiers.find((t) => t.up_to)?.up_to;
      if (limit) {
        const scaleMax = Math.ceil(Math.max(limit * 1.5, f.year_kwh * 1.08) / 1000) * 1000;
        const pct = (v) => `${Math.min(100, (v / scaleMax) * 100)}%`;
        box.append(
          h("div", { class: "meter", title: `${kwh(f.year_kwh)} eingespeist dieses Jahr` },
            h("div", { class: "fill", style: { width: pct(f.year_kwh) } }),
            h("div", { class: "limit", style: { left: pct(limit) } }),
            h("div", { class: "mark", style: { left: pct(f.year_kwh) } }, h("span", {}, kwh(f.year_kwh)))),
          h("div", { class: "meter-scale" }, h("span", {}, "0"), h("span", {}, `Grenze ${kwh(limit)}`), h("span", {}, kwh(scaleMax))),
          h("div", { class: "bars two", style: { marginTop: "12px" } },
            ...f.tiers.flatMap((t, i) => [
              h("div", { class: "name" }, h("span", {}, `Stufe ${i + 1} ${t.up_to ? `bis ${kwh(t.up_to)}/Jahr` : "darüber"}`)),
              h("div", { class: `val${f.tier === i + 1 ? " total" : ""}` }, ct(t.price)),
            ])),
        );
      }
    }
    if (!f.condition_ok && f.note) box.append(h("div", { class: "notes" }, h("div", {}, icon(MDI.alert, 14), f.note)));
    return box;
  }

  panelCurve() {
    const box = h("div", { class: "panel span-all" });
    const c = this.curve;
    box.append(h("div", { class: "panel-head" },
      h("div", {}, h("h2", {}, "Preisverlauf heute und morgen"),
        h("div", { class: "sub" }, "Bezugspreis inkl. Netz, Abgaben und USt je ¼ Stunde; Einspeisevergütung zum Vergleich"))));
    if (!c) {
      box.append(h("div", { class: "loading" }, "Lade …"));
      return box;
    }
    const pts = c.points.map((p) => [new Date(p.t), p.total]);
    const series = [{ key: "bezug", label: "Bezug", color: "var(--gi-accent)", points: pts, step: true, area: true }];
    if (c.feed_in?.length && this.ov.feed_in) {
      series.push({ key: "einspeisung", label: "Einspeisung", color: "var(--gi-feed)", points: c.feed_in.map((p) => [new Date(p.t), p.price]), step: true });
    }
    // Zeitfenster mit reduziertem Preis als Band
    const bands = [];
    let open = null;
    c.points.forEach((p, i) => {
      const special = p.band && p.band !== "normal" ? p.band : p.grid_band && p.grid_band !== "normal" ? p.grid_band : null;
      if (special && !open) open = { from: new Date(p.t), label: BAND_LABEL[special] ?? special };
      if (!special && open) {
        bands.push({ ...open, to: new Date(p.t) });
        open = null;
      }
      if (open && i === c.points.length - 1) bands.push({ ...open, to: new Date(c.end) });
    });
    box.append(lineChart({ series, bands, now: new Date(c.now), start: new Date(c.start), end: new Date(c.end), height: 260 }));
    const legend = h("div", { class: "legend" }, series.map((s) => h("span", { class: "item" }, h("span", { class: "key line", style: { background: s.color } }), s.label)));
    if (bands.length) legend.append(h("span", { class: "item" }, h("span", { class: "key", style: { background: "color-mix(in srgb, var(--gi-c4) 30%, transparent)" } }), "günstigeres Zeitfenster"));
    const missing = c.points.filter((p) => p.total === null).length;
    if (missing) legend.append(h("span", { class: "item" }, icon(MDI.info, 14), "Preise für morgen noch nicht veröffentlicht (Börse ab ca. 13 Uhr)"));
    box.append(legend);
    return box;
  }

  // ── Monate ───────────────────────────────────────────────────────────────
  viewMonths() {
    const wrap = h("div");
    const chips = h("div", { class: "row wrap", style: { marginBottom: "16px" } },
      [6, 12, 24, 36, 60].map((n) => h("button", { class: `chip${this.monthCount === n ? " active" : ""}`, onclick: () => { this.monthCount = n; this.loadMonths(); } }, n % 12 === 0 && n > 12 ? `${n / 12} Jahre` : `${n} Monate`)),
      h("span", { class: "muted small" }, "aus der Langzeitstatistik der Zähler, mit den hinterlegten Tarifen nachgerechnet"));
    wrap.append(chips);
    const d = this.monthsData;
    if (!d) {
      wrap.append(h("div", { class: "panel" }, h("div", { class: "loading" }, "Rechne Monate nach …")));
      return wrap;
    }
    if (d.error) {
      wrap.append(h("div", { class: "panel" }, h("p", { class: "muted" }, `Fehler: ${d.error}`)));
      return wrap;
    }
    // Monate vor dem Beginn der Zählerdaten weglassen
    let months = d.months;
    const firstData = months.findIndex((m) => m.import_kwh > 0 || m.export_kwh > 0);
    if (firstData > 0) months = months.slice(firstData);
    const perKwh = this.perKwh;
    const visible = CATS.filter((c) => !this.hiddenCats.has(c.key));
    const share = (m, k) => (perKwh ? (m.import_kwh >= 1 ? ((m.costs[k] || 0) / m.import_kwh) * 100 : 0) : m.costs[k] || 0);
    const toggleCat = (key) => {
      if (this.hiddenCats.has(key)) this.hiddenCats.delete(key);
      else if (visible.length > 1) this.hiddenCats.add(key);
      this.renderView();
    };
    const allShown = visible.length === CATS.length;
    const costPanel = h("div", { class: "panel span-all" },
      h("div", { class: "panel-head" },
        h("div", {}, h("h2", {}, "Stromkosten je Monat"),
          h("div", { class: "sub" }, perKwh ? "brutto je bezogener kWh – zeigt, wie sich die Preise verändert haben, unabhängig von der Menge" : "brutto, Arbeitspreise nach Gruppen plus anteilige Grundpreise")),
        h("div", { class: "toggle" },
          h("button", { class: perKwh ? "" : "on", onclick: () => { this.perKwh = false; this.renderView(); } }, "€ je Monat"),
          h("button", { class: perKwh ? "on" : "", onclick: () => { this.perKwh = true; this.renderView(); } }, "ct je kWh"))),
      columnChart({
        items: months.map((m) => {
          const values = Object.fromEntries(visible.map((c) => [c.key, share(m, c.key)]));
          const sumVisible = visible.reduce((t, c) => t + values[c.key], 0);
          return {
            label: monthLabel(m.month),
            title: `${monthLabel(m.month, true)}${m.partial ? " (laufend)" : ""}`,
            values,
            total: sumVisible,
            faded: m.partial,
            flag: m.warnings.some((w) => w.includes("ohne Energiepreis")),
            extra: [
              ...(!perKwh && allShown && m.costs.zuschuss ? [{ label: "Stromkostenzuschuss", value: eur(m.costs.zuschuss) }, { label: "nach Zuschuss", value: eur(m.total) }] : []),
              { label: "Bezug", value: kwh(m.import_kwh) },
              ...(perKwh ? [{ label: "Kosten", value: eur(visible.reduce((t, c) => t + (m.costs[c.key] || 0), 0)) }] : [{ label: "Ø Preis", value: m.avg_ct ? `${num(m.avg_ct, 1)} ct/kWh` : "–" }]),
              ...(m.warnings.some((w) => w.includes("ohne Energiepreis")) ? [{ label: "Energiepreis", value: "fehlt" }] : [])],
          };
        }),
        cats: visible,
        height: 280,
        unit: perKwh ? "ct" : "€",
        sumLabel: allShown ? "Summe" : "Summe Auswahl",
      }),
      h("div", { class: "legend" },
        CATS.map((c) => h("button", {
          class: `item toggle-item${this.hiddenCats.has(c.key) ? " off" : ""}`, "aria-pressed": String(!this.hiddenCats.has(c.key)),
          title: this.hiddenCats.has(c.key) ? "einblenden" : "ausblenden", onclick: () => toggleCat(c.key),
        }, h("span", { class: "key", style: { background: c.color } }), c.label)),
        h("span", { class: "item" }, "· Klick blendet Teile ein/aus"),
        h("span", { class: "item" }, "· laufender Monat blasser"),
        !perKwh && months.some((m) => m.costs.zuschuss) ? h("span", { class: "item" }, "· Säulen vor Abzug der Stromkostenzuschüsse") : null,
        months.some((m) => m.warnings.some((w) => w.includes("ohne Energiepreis"))) ? h("span", { class: "item" }, "· * ohne Energiepreis (Liefertarif für den Zeitraum nicht hinterlegt)") : null),
    );
    const grid = h("div", { class: "grid" }, costPanel);
    if (this.ov.has_export && months.some((m) => m.export_kwh > 0)) {
      grid.append(h("div", { class: "panel span-all" },
        h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Einspeisevergütung je Monat"), h("div", { class: "sub" }, "netto = brutto (Kleinunternehmer, 0 % USt)"))),
        columnChart({
          items: months.map((m) => ({
            label: monthLabel(m.month),
            title: monthLabel(m.month, true),
            values: { erloes: m.revenue },
            total: m.revenue,
            faded: m.partial,
            extra: [{ label: "Einspeisung", value: kwh(m.export_kwh) }, { label: "Ø Vergütung", value: m.export_kwh ? `${num((m.revenue / m.export_kwh) * 100, 2)} ct/kWh` : "–" }],
          })),
          cats: [{ key: "erloes", label: "Vergütung", color: "var(--gi-feed)" }],
          height: 200,
          sumLabel: "Vergütung",
        })));
      grid.append(h("div", { class: "panel span-all" },
        h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Bilanz je Monat"), h("div", { class: "sub" }, "Stromkosten nach Zuschuss minus Einspeisevergütung – über der Linie zahlen Sie drauf, darunter verdient die PV-Anlage mehr als der Bezug kostet"))),
        signedChart({
          items: months.map((m) => ({
            label: monthLabel(m.month),
            title: `${monthLabel(m.month, true)}${m.partial ? " (laufend)" : ""}`,
            value: m.total - m.revenue,
            faded: m.partial,
            extra: [{ label: "Stromkosten", value: eur(m.total) }, { label: "Vergütung", value: eur(-m.revenue) },
              { label: "Bezug", value: kwh(m.import_kwh) }, { label: "Einspeisung", value: kwh(m.export_kwh) }],
          })),
          posColor: "var(--gi-c1)", negColor: "var(--gi-feed)", posLabel: "Nettokosten", negLabel: "Überschuss",
          height: 220,
        }),
        h("div", { class: "legend" },
          h("span", { class: "item" }, h("span", { class: "key", style: { background: "var(--gi-c1)" } }), "Nettokosten"),
          h("span", { class: "item" }, h("span", { class: "key", style: { background: "var(--gi-feed)" } }), "Überschuss"),
          h("span", { class: "item" }, `· Summe ${eur(months.reduce((t, m) => t + m.total - m.revenue, 0))}`))));
    }
    wrap.append(grid);

    // Tabelle
    const sum = (k) => months.reduce((s, m) => s + (k(m) || 0), 0);
    const hasSub = months.some((m) => m.costs.zuschuss);
    const rows = months.map((m) => h("tr", { class: m.partial ? "partial" : "" },
      h("td", {}, monthLabel(m.month, true), m.partial ? " (laufend)" : "", m.warnings.length ? h("span", { title: m.warnings.join("\n"), style: { marginLeft: "6px" } }, icon(MDI.alert, 13)) : null),
      h("td", {}, num(m.import_kwh, 0)),
      h("td", {}, num(m.costs.energie)), h("td", {}, num(m.costs.netz)), h("td", {}, num(m.costs.abgaben)), h("td", {}, num(m.costs.grundpreise)),
      hasSub ? h("td", {}, m.costs.zuschuss ? num(m.costs.zuschuss) : "–") : null,
      h("td", {}, h("b", {}, num(m.total))),
      h("td", {}, m.avg_ct ? num(m.avg_ct, 1) : "–"),
      this.ov.has_export ? h("td", {}, num(m.export_kwh, 0)) : null,
      this.ov.has_export ? h("td", {}, num(m.revenue)) : null,
      this.ov.has_export ? h("td", {}, num(m.total - m.revenue)) : null));
    const totalImport = sum((m) => m.import_kwh);
    const totalCost = sum((m) => m.total);
    const table = h("table", {},
      h("thead", {}, h("tr", {}, h("th", {}, "Monat"), h("th", {}, "Bezug kWh"), h("th", {}, "Energie €"), h("th", {}, "Netz €"), h("th", {}, "Abgaben €"), h("th", {}, "Grundpreise €"), hasSub ? h("th", { title: "Stromkostenzuschüsse Bund/Land, ohne USt" }, "Zuschuss €") : null, h("th", {}, "Summe €"), h("th", {}, "Ø ct/kWh"),
        this.ov.has_export ? [h("th", {}, "Einspeisung kWh"), h("th", {}, "Vergütung €"), h("th", {}, "Saldo €")] : null)),
      h("tbody", {}, rows),
      h("tfoot", {}, h("tr", {}, h("td", {}, "Summe"), h("td", {}, num(totalImport, 0)),
        h("td", {}, num(sum((m) => m.costs.energie))), h("td", {}, num(sum((m) => m.costs.netz))), h("td", {}, num(sum((m) => m.costs.abgaben))), h("td", {}, num(sum((m) => m.costs.grundpreise))),
        hasSub ? h("td", {}, num(sum((m) => m.costs.zuschuss))) : null,
        h("td", {}, num(totalCost)), h("td", {}, totalImport ? num((totalCost / totalImport) * 100, 1) : "–"),
        this.ov.has_export ? [h("td", {}, num(sum((m) => m.export_kwh), 0)), h("td", {}, num(sum((m) => m.revenue))), h("td", {}, num(totalCost - sum((m) => m.revenue)))] : null)));
    const tablePanel = h("div", { class: "panel" }, h("h2", {}, "Monate als Tabelle"), h("div", { class: "sub" }, "brutto in €; Warnsymbol = Teile ohne Energiepreis (Tarif für den Zeitraum nicht hinterlegt)"), h("div", { class: "table-wrap" }, table));
    wrap.append(tablePanel);
    if (d.notes?.length) wrap.append(this.notes(d.notes));
    return wrap;
  }

  notes(list) {
    return h("div", { class: "notes" }, list.map((n) => h("div", {}, icon(MDI.alert, 14), h("span", {}, n))));
  }

  // ── Tarife ───────────────────────────────────────────────────────────────
  viewTariffs() {
    const wrap = h("div");
    wrap.append(h("div", { class: "grid" }, this.panelTimeline()));
    wrap.append(h("div", { class: "grid" }, this.own.panel()));
    wrap.append(h("div", { class: "grid" }, this.prices.panel()));
    wrap.append(h("div", { class: "grid" }, this.panelCompare()));
    wrap.append(h("div", { class: "grid" }, this.panelModels()));
    return wrap;
  }

  panelTimeline() {
    const o = this.ov;
    const box = h("div", { class: "panel span-all" });
    box.append(h("h2", {}, "Vertragsverlauf"), h("div", { class: "sub" }, "Lieferung und Einspeisung mit Stichtagen; gestrichelt = läuft weiter"));
    const now = new Date(o.now);
    const all = [...o.contracts, ...o.feed_in_contracts].map((c) => new Date(c.from));
    const minStart = new Date(Math.max(Math.min(...all.map((d) => d.getTime())), new Date(now.getFullYear() - 2, 0, 1).getTime()));
    const t0 = new Date(minStart.getFullYear(), minStart.getMonth(), 1).getTime();
    const lastStart = Math.max(...all.map((d) => d.getTime()), now.getTime());
    const t1 = new Date(new Date(lastStart).getFullYear() + 1, new Date(lastStart).getMonth() + 1, 1).getTime();
    const pos = (t) => `${((Math.min(Math.max(t, t0), t1) - t0) / (t1 - t0)) * 100}%`;
    const lane = (name, contracts) => {
      const track = h("div", { class: "ltrack" });
      contracts.forEach((c, i) => {
        const s = new Date(c.from).getTime();
        const e = i + 1 < contracts.length ? new Date(contracts[i + 1].from).getTime() : t1;
        if (e <= t0) return;
        const isCurrent = s <= now.getTime() && now.getTime() < e;
        track.append(h("div", {
          class: `seg${isCurrent ? " current" : ""}${i + 1 === contracts.length ? " open" : ""}`,
          style: { left: pos(s), width: `calc(${pos(e)} - ${pos(s)} - 3px)` },
          title: `${c.name}${c.oeko_plus ? " · Öko+" : ""} ab ${dateLabel(c.from)}`,
        }, h("div", { class: "t" }, c.name.replace(/^vkw |^Strom /, "")), h("div", { class: "s" }, `ab ${dateLabel(c.from)}${c.oeko_plus ? " · Öko+" : ""}`)));
      });
      return h("div", { class: "lane" }, h("div", { class: "lname" }, name), track);
    };
    const tl = h("div", { class: "timeline" });
    tl.append(lane("Lieferung", o.contracts));
    if (o.feed_in_contracts.length) tl.append(lane("Einspeisung", o.feed_in_contracts));
    const axis = h("div", { class: "tl-axis" });
    for (let d = new Date(t0); d.getTime() <= t1; d = new Date(d.getFullYear(), d.getMonth() + 1, 1)) {
      if (d.getMonth() % (this.hasAttribute("narrow") || this.clientWidth < 760 ? 12 : 3) === 0) axis.append(h("span", { style: { left: pos(d.getTime()) } }, d.getMonth() === 0 ? String(d.getFullYear()) : monthLabel(`${d.getFullYear()}-${d.getMonth() + 1}`)));
    }
    tl.append(axis);
    const today = h("div", { class: "tl-today", style: { left: `calc(108px + (100% - 108px) * ${(now.getTime() - t0) / (t1 - t0)})` } }, h("span", {}, "heute"));
    tl.append(today);
    box.append(tl);
    return box;
  }

  panelCompare() {
    const box = h("div", { class: "panel span-all" });
    const c = this.cmp;
    const head = h("div", { class: "panel-head" },
      h("div", {}, h("h2", {}, "Tarifvergleich mit Ihrem Verbrauch"),
        h("div", { class: "sub" }, c && !c.error ? `${dateLabel(c.von)} – ${dateLabel(c.bis)} · ${kwh(c.import_kwh)} Bezug · alle Tarife ${c.results?.[0]?.oeko_plus ? "mit" : "ohne"} Öko+, brutto inkl. Netz, Abgaben und Grundpreise` : "Was hätte Ihr tatsächlicher Verbrauch mit jedem Tarif gekostet?")),
      h("div", { class: "row wrap" },
        [["Standard", null], ["3 Monate", 3], ["6 Monate", 6], ["12 Monate", 12]].map(([label, n]) => {
          const active = (this.cmpRange?.months ?? null) === n;
          return h("button", { class: `chip${active ? " active" : ""}`, onclick: () => this.loadCompare(n ? this.rangeMonths(n) : null) }, label);
        })));
    box.append(head);
    if (!c) {
      box.append(h("div", { class: "loading" }, "Rechne alle Tarife durch …"));
      return box;
    }
    if (c.error) {
      box.append(h("p", { class: "muted" }, `Fehler: ${c.error}`));
      return box;
    }
    const results = c.results.filter((r) => !r.unusable);
    const products = results.filter((r) => r.product !== "_current").sort((a, b) => a.total - b.total);
    const mine = results.find((r) => r.product === "_current");
    const max = Math.max(...results.map((r) => r.total), 1);
    const cats = CATS;
    const grid = h("div", { class: "cmp" });
    const rowFor = (r, label, sub) => {
      const bar = h("div", { class: `bar${r.estimated_eur > 0 ? " estimated" : ""}`, title: cats.map((k) => `${k.label}: ${eur(r.costs[k.key] ?? 0)}`).join("\n") + (r.costs.zuschuss ? `\nStromkostenzuschuss: ${eur(r.costs.zuschuss)}` : "") + (r.estimated_eur ? `\nSchätzung fehlender Energiepreise: ${eur(r.estimated_eur)}` : "") });
      for (const k of cats) {
        const v = r.costs[k.key] ?? 0;
        if (v > 0) bar.append(h("div", { class: "seg", style: { width: `${(v / max) * 100}%`, background: k.color } }));
      }
      if (r.estimated_eur > 0) bar.append(h("div", { class: "seg", style: { width: `${(r.estimated_eur / max) * 100}%`, background: "var(--gi-c1)", opacity: 0.55 } }));
      const diff = mine && r !== mine ? r.total - mine.total : null;
      grid.append(
        h("div", { class: `name${r.current ? " row-current" : ""}` }, h("div", { class: "t", title: label }, label), h("div", { class: "s" }, sub)),
        bar,
        h("div", { class: "val" }, h("div", {}, h("b", {}, eur(r.total, 0))),
          h("div", { class: "d" }, diff === null ? (r.avg_ct ? `Ø ${num(r.avg_ct, 1)} ct/kWh` : "") : Math.abs(diff) < 0.5 ? "±0 €" : `${diff > 0 ? "+" : "−"}${eur(Math.abs(diff), 0)}`)),
      );
    };
    if (mine) rowFor(mine, "Ihr Vertrag (tatsächlich)", [h("span", { class: "badge accent" }, "aktuell")]);
    for (const r of products) {
      const sub = [h("span", {}, TYPE_LABEL[r.type] ?? r.type)];
      if (r.current) sub.push(h("span", { class: "badge accent" }, "Ihr Tarif"));
      if (r.estimated_eur > 0) sub.push(h("span", { class: "badge warn", title: `${kwh(r.missing_kwh)} ohne hinterlegten Energiepreis – mit dem Durchschnitt hochgerechnet` }, icon(MDI.alert, 12), "teilw. geschätzt"));
      rowFor(r, r.name.replace(/^vkw /, ""), sub);
    }
    box.append(grid);
    box.append(h("div", { class: "legend" }, cats.map((k) => h("span", { class: "item" }, h("span", { class: "key", style: { background: k.color } }), k.label)),
      h("span", { class: "item" }, h("span", { class: "key", style: { background: "var(--gi-c1)", opacity: 0.55 } }), "geschätzt")));
    const unusable = c.results.filter((r) => r.unusable).map((r) => `${r.name}: für diesen Zeitraum keine Preise hinterlegt`);
    if (c.notes?.length || unusable.length) box.append(this.notes([...unusable, ...c.notes]));
    return box;
  }

  rangeMonths(n) {
    const now = new Date();
    const von = new Date(now.getFullYear(), now.getMonth() - n + 1, 1);
    const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    return { von: iso(von), bis: iso(now), months: n };
  }

  panelModels() {
    const o = this.ov;
    const box = h("div", { class: "panel span-all" });
    box.append(h("h2", {}, "Tarifmodelle"), h("div", { class: "sub" }, `Preise heute, brutto${o.contract?.oeko_plus ? ", mit Öko+" : ""}; Linie = Tagesverlauf des Gesamtpreises (Energie + Netz + Abgaben)`));
    const grid = h("div", { class: "models" });
    for (const p of o.products) {
      grid.append(h("div", { class: `model${p.current ? " current" : ""}` },
        h("div", { class: "row" }, h("div", { class: "t grow" }, p.name.replace(/^vkw /, "")), p.current ? h("span", { class: "badge accent" }, "Ihr Tarif") : null),
        h("div", { class: "muted small" }, TYPE_LABEL[p.type] ?? p.type),
        h("div", { class: "big" }, p.total !== null ? num(p.total, 2) : "–", h("span", { class: "unit" }, "ct/kWh")),
        h("div", { class: "muted small" }, p.energy !== null ? `Energie ${ct(p.energy)}` : (p.error?.startsWith("Kein Spotpreis") ? "aktueller Spotpreis noch nicht geladen" : (p.error ?? "")), p.base_fee_year !== null ? ` · Grundpreis ${eur(p.base_fee_year)}/Jahr` : ""),
        sparkline(p.profile),
        p.estimated ? h("span", { class: "badge warn" }, icon(MDI.alert, 12), "Monatspreis geschätzt") : null,
      ));
    }
    box.append(grid);
    return box;
  }
}

if (!customElements.get("gridinsight-panel")) customElements.define("gridinsight-panel", GridInsightPanel);
