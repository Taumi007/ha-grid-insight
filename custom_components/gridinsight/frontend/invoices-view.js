// Reiter "Rechnungen": eigene Rechnungen erfassen und mit der Berechnung vergleichen
import { MDI, dateLabel, eur, h, icon, kwh, num } from "./util.js";

const GROUPS = [["energie", "Energie"], ["netz", "Netz"], ["abgaben", "Abgaben"], ["zuschuss", "Zuschuss"]];
const KIND_NAME = { bezug: "Strombezug", einspeisung: "Einspeisung", messentgelt: "Zählergebühr" };
const BADGE = { einspeisung: "Gutschrift", messentgelt: "Einspeisezähler" };
const EMPTY = { art: "bezug", bezeichnung: "", von: "", bis: "", kwh: "", tagnacht: false, kwh_tag: "", kwh_nacht: "", brutto: "", netto: "", gruppen: {} };

const fmtIn = (v) => (v === null || v === undefined ? "" : String(v).replace(".", ","));
const monthEnd = (iso) => {
  const d = new Date(`${iso}T12:00:00`);
  const end = new Date(d.getFullYear(), d.getMonth() + 1, 0);
  return `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, "0")}-${String(end.getDate()).padStart(2, "0")}`;
};
// Abweichung Rechnung − berechnet: auffällig ab 1 € und 2 %
const notable = (diff, base) => Math.abs(diff) >= 1 && Math.abs(diff) >= Math.abs(base) * 0.02;
const signed = (v) => (Math.abs(v) < 0.005 ? "±0,00" : `${v > 0 ? "+" : "−"}${num(Math.abs(v))}`);

export class InvoicesView {
  constructor(panel) {
    this.p = panel;
    this.data = null;
    this.form = null; // offenes Formular (Entwurf)
    this.error = null;
    this.busy = false;
    this.open = new Set(); // aufgeklappte Rechnungen
    this.filterArt = "alle"; // alle | bezug | einspeisung | messentgelt
    this.filterTarif = ""; // "" = alle Tarife
  }

  filtered(list) {
    return list.filter((r) => (this.filterArt === "alle" || r.art === this.filterArt)
      && (!this.filterTarif || (r.tarife ?? []).includes(this.filterTarif)));
  }

  filterBar(list) {
    const arts = [["alle", "Alle"], ["bezug", "Bezug"], ["einspeisung", "Einspeisung"]];
    if (list.some((r) => r.art === "messentgelt")) arts.push(["messentgelt", "Zählergebühr"]);
    const pool = list.filter((r) => this.filterArt === "alle" || r.art === this.filterArt);
    const tarife = [...new Set(pool.flatMap((r) => r.tarife ?? []))];
    if (this.filterTarif && !tarife.includes(this.filterTarif)) this.filterTarif = "";
    const count = (art) => list.filter((r) => art === "alle" || r.art === art).length;
    return h("div", { class: "row wrap inv-filter" },
      h("div", { class: "toggle", role: "group", "aria-label": "Art" }, arts.map(([k, label]) => h("button", {
        class: this.filterArt === k ? "on" : "", "aria-pressed": String(this.filterArt === k),
        onclick: () => { this.filterArt = k; this.p.renderView(); },
      }, `${label} ${count(k)}`))),
      tarife.length > 1 ? h("select", { "aria-label": "Tarif", onchange: (e) => { this.filterTarif = e.target.value; this.p.renderView(); } },
        h("option", { value: "", selected: !this.filterTarif }, "Alle Tarife"),
        tarife.map((t) => h("option", { value: t, selected: t === this.filterTarif }, `${t} (${pool.filter((r) => (r.tarife ?? []).includes(t)).length})`))) : null);
  }

  async load() {
    this.data = null;
    this.p.renderView();
    try {
      this.data = await this.p.ws("gridinsight/invoices");
    } catch (err) {
      this.data = { error: err.message ?? String(err) };
    }
    if (this.p.tab === "invoices") this.p.renderView();
  }

  startForm(inv = null) {
    this.error = null;
    this.form = inv
      ? { ...EMPTY, ...inv, kwh: fmtIn(inv.kwh), kwh_tag: fmtIn(inv.kwh_tag), kwh_nacht: fmtIn(inv.kwh_nacht), brutto: fmtIn(inv.brutto),
          netto: fmtIn(inv.netto), tagnacht: inv.kwh_tag !== null && inv.kwh_tag !== undefined,
          gruppen: Object.fromEntries(Object.entries(inv.gruppen ?? {}).map(([k, v]) => [k, fmtIn(v)])) }
      : { ...EMPTY, gruppen: {} };
    delete this.form.vergleich;
    this.p.renderView();
    this.p.main.querySelector?.("#gi-inv-form")?.scrollIntoView?.({ block: "nearest" });
  }

  async save() {
    const f = this.form;
    const payload = {
      id: f.id, art: f.art, bezeichnung: f.bezeichnung, von: f.von, bis: f.bis, brutto: f.brutto,
      kwh: f.art === "messentgelt" ? null : f.kwh || null,
      kwh_tag: f.art === "bezug" && f.tagnacht ? f.kwh_tag : null,
      kwh_nacht: f.art === "bezug" && f.tagnacht ? f.kwh_nacht : null,
      netto: f.art === "bezug" ? f.netto || null : null,
      gruppen: f.art === "bezug" ? Object.fromEntries(Object.entries(f.gruppen).filter(([, v]) => v !== "")) : {},
    };
    this.busy = true;
    this.p.renderView();
    try {
      await this.p.ws("gridinsight/invoice/save", { rechnung: payload });
      this.form = null;
      this.error = null;
      this.busy = false;
      await this.load();
    } catch (err) {
      this.busy = false;
      this.error = err.message ?? String(err);
      this.p.renderView();
    }
  }

  async remove(inv) {
    const name = inv.bezeichnung || `${dateLabel(inv.von)} – ${dateLabel(inv.bis)}`;
    if (!window.confirm(`Rechnung „${name}“ löschen?`)) return;
    try {
      await this.p.ws("gridinsight/invoice/delete", { rechnung_id: inv.id });
    } catch (err) {
      window.alert(`Löschen fehlgeschlagen: ${err.message ?? err}`);
    }
    if (this.form?.id === inv.id) this.form = null;
    await this.load();
  }

  // ── Ansicht ──────────────────────────────────────────────────────────────
  view() {
    const wrap = h("div");
    const d = this.data;
    if (!d) {
      wrap.append(h("div", { class: "panel" }, h("div", { class: "loading" }, "Rechne Rechnungen nach …")));
      return wrap;
    }
    if (d.error) {
      wrap.append(h("div", { class: "panel" }, h("p", { class: "muted" }, `Fehler: ${d.error}`)));
      return wrap;
    }
    const all = d.rechnungen;
    const list = this.filtered(all);
    if (all.length) wrap.append(this.tiles(list));
    if (this.form) wrap.append(h("div", { class: "grid" }, this.formPanel()));
    wrap.append(h("div", { class: "grid" }, this.listPanel(list, all)));
    if (d.notes?.length) wrap.append(this.p.notes(d.notes));
    return wrap;
  }

  tiles(list) {
    const bills = list.filter((r) => r.art === "bezug");
    const withQty = bills.filter((r) => r.vergleich.mengen);
    const withMeter = bills.filter((r) => r.vergleich.zaehler && r.kwh);
    const sumBill = withQty.reduce((s, r) => s + r.brutto, 0);
    const sumCalc = withQty.reduce((s, r) => s + r.vergleich.mengen.brutto, 0);
    const kwhBill = withMeter.reduce((s, r) => s + r.kwh, 0);
    const kwhMeter = withMeter.reduce((s, r) => s + r.vergleich.gemessen_kwh, 0);
    const meterPct = kwhBill ? ((kwhMeter - kwhBill) / kwhBill) * 100 : null;
    return h("div", { class: "grid tiles" },
      this.p.tile({ label: "Rechnungen erfasst", icon: MDI.receipt, value: String(list.length),
        foot: [`${bills.length} Bezug`, `${list.filter((r) => r.art === "einspeisung").length} Einspeisung`,
          ...(list.some((r) => r.art === "messentgelt") ? [`${list.filter((r) => r.art === "messentgelt").length} Zähler`] : [])].join(" · ") }),
      this.p.tile({ label: "Bezug laut Rechnungen", icon: MDI.bolt, value: withQty.length ? num(sumBill, 0) : "–", unit: "€",
        foot: withQty.length ? `${withQty.length} Rechnungen mit Mengenangabe, brutto` : "keine Rechnung mit Mengenangabe" }),
      this.p.tile({ label: "Abweichung Tarife", icon: MDI.calculator, value: withQty.length ? signed(sumBill - sumCalc) : "–", unit: "€",
        foot: withQty.length ? `Rechnung − berechnet (${num(sumCalc, 0)} €)` : "–" }),
      this.p.tile({ label: "Abweichung Zähler", icon: MDI.meter, value: meterPct === null ? "–" : `${meterPct >= 0 ? "+" : "−"}${num(Math.abs(meterPct), 1)}`, unit: meterPct === null ? "" : "%",
        foot: meterPct === null ? "keine Rechnung mit Zählerdaten" : `HA ${kwh(kwhMeter)} · Rechnung ${kwh(kwhBill)}` }),
    );
  }

  listPanel(list, all = list) {
    const box = h("div", { class: "panel span-all" });
    box.append(h("div", { class: "panel-head" },
      h("div", {},
        h("h2", {}, "Rechnungen"),
        h("div", { class: "sub" }, "Abweichung = Rechnung − berechnet, brutto. „Mit Rechnungsmengen“ prüft die Tarife, „aus dem Zähler“ zusätzlich die gemessene Menge.")),
      this.form ? null : h("button", { class: "chip active", onclick: () => this.startForm() }, icon(MDI.plus, 16), "Rechnung erfassen")));
    if (all.length) box.append(this.filterBar(all));
    if (all.length && !list.length) {
      box.append(h("p", { class: "muted" }, "Keine Rechnung passt zum Filter."));
      return box;
    }
    if (!list.length) {
      box.append(h("p", { class: "muted" }, "Noch keine Rechnungen erfasst. Tragen Sie Zeitraum, Menge und Betrag einer Strom- oder Einspeiserechnung ein – GridInsight rechnet sie mit den hinterlegten Tarifen nach."));
      return box;
    }
    if (this.p.hasAttribute("narrow") || this.p.clientWidth < 760) {
      box.append(h("div", { class: "inv-cards" }, list.map((r) => this.card(r))));
      return box;
    }
    const head = h("tr", {},
      h("th", {}, "Zeitraum"), h("th", { class: "left" }, "Rechnung"),
      h("th", {}, "kWh Rechnung"), h("th", {}, "kWh Zähler"), h("th", {}, "Betrag €"),
      h("th", { title: "mit den Mengen von der Rechnung nachgerechnet" }, "Mit Rechnungsmengen"),
      h("th", { title: "mit den Zählerdaten aus Home Assistant nachgerechnet" }, "Aus dem Zähler"),
      h("th", {}, ""));
    const body = h("tbody");
    for (const r of list) {
      const v = r.vergleich;
      const isOpen = this.open.has(r.id);
      const toggle = () => {
        if (isOpen) this.open.delete(r.id);
        else this.open.add(r.id);
        this.p.renderView();
      };
      body.append(h("tr", { class: `inv-row${isOpen ? " open" : ""}`, onclick: toggle },
        h("td", {}, h("span", { class: "chev" }, isOpen ? "▾" : "▸"), `${dateLabel(r.von)} – ${dateLabel(r.bis)}`),
        h("td", { class: "left" }, h("div", { class: "inv-name" },
          h("span", {}, r.bezeichnung || KIND_NAME[r.art]),
          BADGE[r.art] ? h("span", { class: "badge" }, BADGE[r.art]) : null,
          v.hinweise.length ? h("span", { title: v.hinweise.join("\n") }, icon(MDI.alert, 13)) : null),
          r.tarife?.length ? h("div", { class: "muted small" }, r.tarife.join(" → ")) : null),
        h("td", {}, r.kwh === null ? "–" : num(r.kwh, 0)),
        h("td", {}, v.gemessen_kwh ? num(v.gemessen_kwh, 0) : "–"),
        h("td", {}, h("b", {}, num(r.brutto))),
        this.diffCell(v.mengen, r.brutto),
        this.diffCell(v.zaehler, r.brutto),
        h("td", { class: "actions" },
          h("button", { class: "icon-btn", title: "Bearbeiten", onclick: (e) => { e.stopPropagation(); this.startForm(r); } }, icon(MDI.pencil, 18)),
          h("button", { class: "icon-btn", title: "Löschen", onclick: (e) => { e.stopPropagation(); this.remove(r); } }, icon(MDI.delete, 18))),
      ));
      if (isOpen) body.append(h("tr", { class: "inv-detail" }, h("td", { colspan: 8 }, this.detail(r))));
    }
    box.append(h("div", { class: "table-wrap" }, h("table", { class: "inv" }, h("thead", {}, head), body)));
    return box;
  }

  // schmale Ansicht: eine Karte je Rechnung
  card(r) {
    const v = r.vergleich;
    const isOpen = this.open.has(r.id);
    const diff = (label, calc) => h("div", { class: "kv" }, h("span", { class: "muted small" }, label),
      calc ? h("span", { class: "diff" }, notable(calc.abweichung, r.brutto) ? icon(MDI.alert, 13) : null, `${signed(calc.abweichung)} €`) : h("span", { class: "muted" }, "–"),
      calc ? h("span", { class: "muted small" }, `${num(calc.brutto)} berechnet`) : null);
    return h("div", { class: `inv-card${isOpen ? " open" : ""}` },
      h("div", { class: "row" },
        h("div", { class: "grow", onclick: () => { isOpen ? this.open.delete(r.id) : this.open.add(r.id); this.p.renderView(); } },
          h("div", { class: "inv-name" }, h("b", {}, r.bezeichnung || KIND_NAME[r.art]),
            BADGE[r.art] ? h("span", { class: "badge" }, BADGE[r.art]) : null,
            v.hinweise.length ? h("span", { title: v.hinweise.join("\n") }, icon(MDI.alert, 13)) : null),
          h("div", { class: "muted small" }, r.art === "messentgelt" ? `${dateLabel(r.von)} – ${dateLabel(r.bis)}` : `${dateLabel(r.von)} – ${dateLabel(r.bis)} · ${r.kwh === null ? "–" : kwh(r.kwh)} · Zähler ${v.gemessen_kwh ? kwh(v.gemessen_kwh) : "–"}`)),
        h("button", { class: "icon-btn", title: "Bearbeiten", onclick: () => this.startForm(r) }, icon(MDI.pencil, 18)),
        h("button", { class: "icon-btn", title: "Löschen", onclick: () => this.remove(r) }, icon(MDI.delete, 18))),
      h("div", { class: "inv-card-vals", onclick: () => { isOpen ? this.open.delete(r.id) : this.open.add(r.id); this.p.renderView(); } },
        h("div", { class: "kv" }, h("span", { class: "muted small" }, "Betrag"), h("b", {}, eur(r.brutto)), h("span", { class: "muted small" }, isOpen ? "▾ weniger" : "▸ Details")),
        diff(r.art === "messentgelt" ? "Messpreis Netz" : "Rechnungsmengen", v.mengen),
        diff("Zähler", v.zaehler)),
      isOpen ? this.detail(r) : null);
  }

  diffCell(calc, billed) {
    if (!calc) return h("td", { class: "muted" }, "–");
    const diff = calc.abweichung;
    return h("td", { title: `berechnet ${eur(calc.brutto)}` },
      h("div", { class: "diff" },
        notable(diff, billed) ? icon(MDI.alert, 13) : null,
        h("span", { class: "d" }, `${signed(diff)} €`)),
      h("div", { class: "muted small" }, `${num(calc.brutto)} berechnet`));
  }

  detail(r) {
    const v = r.vergleich;
    const box = h("div", { class: "inv-more" });
    if (r.art === "bezug" && (v.mengen || v.zaehler)) {
      const rows = GROUPS.filter(([k]) => r.gruppen?.[k] !== undefined || v.mengen?.gruppen?.[k] || v.zaehler?.gruppen?.[k]);
      const cell = (val) => h("td", {}, val === undefined || val === null ? "–" : num(val));
      const tbl = h("table", { class: "mini-table" },
        h("thead", {}, h("tr", {}, h("th", {}, "netto €"), h("th", {}, "Rechnung"), h("th", {}, "Rechnungsmengen"), h("th", {}, "Zähler"))),
        h("tbody", {}, rows.map(([k, label]) => h("tr", {}, h("td", {}, label), cell(r.gruppen?.[k]), cell(v.mengen?.gruppen?.[k]), cell(v.zaehler?.gruppen?.[k]))),
          h("tr", { class: "sum" }, h("td", {}, "Summe netto"), cell(r.netto), cell(v.mengen?.netto), cell(v.zaehler?.netto)),
          h("tr", { class: "sum" }, h("td", {}, "Summe brutto"), cell(r.brutto), cell(v.mengen?.brutto), cell(v.zaehler?.brutto))));
      box.append(h("div", { class: "inv-block" }, h("h3", {}, "Gruppen"), h("div", { class: "table-wrap" }, tbl),
        Object.keys(r.gruppen ?? {}).length ? null : h("div", { class: "muted small" }, "Tipp: Netto-Summen der Gruppen von der Rechnung eintragen, dann sieht man, wo eine Abweichung entsteht.")));
    }
    const calc = v.mengen ?? v.zaehler;
    if (calc?.positionen?.length) {
      const pos = h("table", { class: "mini-table" },
        h("thead", {}, h("tr", {}, h("th", {}, "Position"), h("th", {}, "Menge"), h("th", {}, "Preis"), h("th", {}, "netto €"))),
        h("tbody", {}, calc.positionen.map((p) => h("tr", {},
          h("td", {}, p.position ?? p.label),
          h("td", {}, p.einheit === "Tage" ? `${num(p.menge, 0)} Tage` : `${num(p.menge, 0)} kWh`),
          h("td", {}, p.einheit === "Tage" ? `${num(p.preis, 2)} €/Jahr` : `${num(p.preis, 4)} ct`),
          h("td", {}, num(p.netto_eur))))));
      box.append(h("div", { class: "inv-block" }, h("h3", {}, r.art === "messentgelt" ? "Berechnet (Messpreis Netzbetreiber)" : v.mengen ? "Berechnete Positionen (Rechnungsmengen)" : "Berechnete Positionen (Zähler)"), h("div", { class: "table-wrap" }, pos)));
    }
    if (v.hinweise.length) box.append(this.p.notes(v.hinweise));
    return box;
  }

  // ── Formular ─────────────────────────────────────────────────────────────
  formPanel() {
    const f = this.form;
    const set = (key, rerender = false) => (e) => {
      f[key] = e.target.type === "checkbox" ? e.target.checked : e.target.value;
      if (key === "von" && f.von && (!f.bis || f.bis < f.von)) {
        f.bis = monthEnd(f.von);
        rerender = true;
      }
      if (rerender) this.p.renderView();
    };
    const field = (label, input, hint = null) => h("label", { class: "field" }, h("span", { class: "l" }, label), input, hint ? h("span", { class: "muted small" }, hint) : null);
    const numIn = (key, ph = "") => h("input", { type: "text", inputmode: "decimal", value: f[key] ?? "", placeholder: ph, oninput: set(key) });
    const bezug = f.art === "bezug";
    const fee = f.art === "messentgelt";
    const kind = (k, label) => h("button", { type: "button", class: f.art === k ? "on" : "", onclick: () => { f.art = k; this.p.renderView(); } }, label);
    const box = h("div", { class: "panel span-all", id: "gi-inv-form" });
    box.append(h("h2", {}, f.id ? "Rechnung bearbeiten" : "Rechnung erfassen"),
      h("div", { class: "sub" }, "Werte von der Rechnung übernehmen. Dezimalzahlen mit Komma oder Punkt. Die Rechnung bleibt nur in Ihrem Home Assistant gespeichert."));
    const form = h("form", { class: "inv-form", onsubmit: (e) => { e.preventDefault(); this.save(); } });
    form.append(...[
      h("div", { class: "toggle wrap" }, kind("bezug", "Strombezug"), kind("einspeisung", "Gutschrift"), kind("messentgelt", "Zählergebühr")),
      fee ? h("div", { class: "muted small" }, "Eigene Rechnung für das Messentgelt des Einspeisezählers. Verglichen wird mit dem Messpreis des Netzbetreibers für die Tage mit Einspeisevertrag.") : null,
      h("div", { class: "form-grid" },
        field("Bezeichnung", h("input", { type: "text", maxlength: 80, value: f.bezeichnung, placeholder: bezug ? "z. B. vkw Jänner" : fee ? "z. B. Zähler Einspeisung März" : "z. B. PV-Gutschrift März", oninput: set("bezeichnung") })),
        field("Von", h("input", { type: "date", required: true, value: f.von, onchange: set("von") })),
        field("Bis (inklusive)", h("input", { type: "date", required: true, value: f.bis, onchange: set("bis") })),
        field(bezug || fee ? "Betrag brutto €" : "Gutschrift €", numIn("brutto", "0,00")),
      ),
      fee ? null : h("div", { class: "form-grid" },
        field(bezug ? "Verbrauch kWh" : "Einspeisung kWh", numIn("kwh"), bezug && f.tagnacht ? "leer lassen = Tag + Nacht" : null),
        bezug ? h("label", { class: "field check" }, h("input", { type: "checkbox", checked: f.tagnacht, onchange: set("tagnacht", true) }), h("span", {}, "Tag- und Nachtstrom getrennt")) : null,
        bezug && f.tagnacht ? field("Tagstrom kWh", numIn("kwh_tag")) : null,
        bezug && f.tagnacht ? field("Nachtstrom kWh", numIn("kwh_nacht")) : null,
      ),
    ].filter(Boolean));
    if (bezug) {
      const details = h("details", { class: "inv-details", open: !!(f.netto || Object.values(f.gruppen).some((x) => x)) },
        h("summary", {}, "Netto-Summen von der Rechnung (optional)"),
        h("div", { class: "form-grid" },
          field("Summe netto €", numIn("netto")),
          GROUPS.map(([k, label]) => field(`${label} netto €`, h("input", {
            type: "text", inputmode: "decimal", value: f.gruppen[k] ?? "", placeholder: k === "zuschuss" ? "z. B. −43,59" : "",
            oninput: (e) => { f.gruppen[k] = e.target.value; },
          }))),
        ));
      form.append(details);
    }
    form.append(h("div", { class: "row wrap form-actions" },
      h("button", { type: "submit", class: "chip active", disabled: this.busy }, this.busy ? "Speichere …" : "Speichern"),
      h("button", { type: "button", class: "chip", onclick: () => { this.form = null; this.error = null; this.p.renderView(); } }, "Abbrechen"),
      this.error ? h("span", { class: "form-error", role: "alert" }, icon(MDI.alert, 14), this.error) : null));
    box.append(form);
    return box;
  }
}
