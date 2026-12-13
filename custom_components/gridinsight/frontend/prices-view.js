// Tarife: eigene Preisänderungen ab einem Stichtag erfassen
import { MDI, dateLabel, h, icon, num } from "./util.js";

const fmtIn = (v) => (v === null || v === undefined ? "" : String(v).replace(".", ","));
const ART = { supply: "Bezug", feed_in: "Einspeisung" };

export class PricesView {
  constructor(panel) {
    this.p = panel;
    this.data = null;
    this.form = null;
    this.error = null;
    this.busy = false;
  }

  async load() {
    try {
      this.data = await this.p.ws("gridinsight/prices");
    } catch (err) {
      this.data = { error: err.message ?? String(err) };
    }
    if (this.p.tab === "tariffs") this.p.renderView();
  }

  product(art, key) {
    return this.data?.produkte?.find((p) => p.art === art && p.product === key);
  }

  startForm(entry = null) {
    this.error = null;
    if (entry) {
      this.form = { ...entry };
      for (const k of ["energy", "energy_night", "base_fee_year", "rabatt", "rabatt_night"]) this.form[k] = fmtIn(entry[k]);
      this.form.rabatt_until = entry.rabatt_until ?? "";
    } else {
      const first = this.data.produkte.find((p) => p.in_use) ?? this.data.produkte[0];
      this.form = { art: first.art, product: first.product, from: "", bezeichnung: "", energy: "", energy_night: "", base_fee_year: "", rabatt: "", rabatt_night: "", rabatt_until: "" };
    }
    this.p.renderView();
  }

  async save() {
    const f = this.form;
    this.busy = true;
    this.p.renderView();
    try {
      await this.p.ws("gridinsight/price/save", { preis: f });
      this.form = null;
      this.error = null;
      this.busy = false;
      this.p.monthsData = null; // Monate mit den neuen Preisen neu rechnen
      this.p.invoices.data = null;
      this.p.cmp = null;
      await this.load();
      this.p.loadCompare(this.p.cmpRange);
    } catch (err) {
      this.busy = false;
      this.error = err.message ?? String(err);
      this.p.renderView();
    }
  }

  async remove(entry) {
    if (!window.confirm(`Preisänderung ab ${dateLabel(entry.from)} für „${entry.name}“ löschen?`)) return;
    try {
      await this.p.ws("gridinsight/price/delete", { preis_id: entry.id });
    } catch (err) {
      window.alert(`Löschen fehlgeschlagen: ${err.message ?? err}`);
    }
    if (this.form?.id === entry.id) this.form = null;
    this.p.monthsData = null;
    this.p.invoices.data = null;
    await this.load();
    this.p.loadCompare(this.p.cmpRange);
  }

  // ── Ansicht ──────────────────────────────────────────────────────────────
  panel() {
    const box = h("div", { class: "panel span-all" });
    const d = this.data;
    box.append(h("div", { class: "panel-head" },
      h("div", {},
        h("h2", {}, "Eigene Preisänderungen"),
        h("div", { class: "sub" }, "Neue Preise eines Tarifs ab einem Stichtag, z. B. aus einem Preisänderungsschreiben. Nicht eingetragene Werte bleiben wie bisher. Gespeichert nur in Ihrem Home Assistant.")),
      d && !d.error && !this.form && d.produkte?.length ? h("button", { class: "chip active", onclick: () => this.startForm() }, icon(MDI.plus, 16), "Preisänderung erfassen") : null));
    if (!d) {
      if (!this._loading) {
        this._loading = true;
        this.load().finally(() => { this._loading = false; });
      }
      box.append(h("div", { class: "loading" }, "Lade …"));
      return box;
    }
    if (d.error) {
      box.append(h("p", { class: "muted" }, `Fehler: ${d.error}`));
      return box;
    }
    if (this.form) box.append(this.formView());
    if (!d.preise.length) {
      if (!this.form) box.append(h("p", { class: "muted" }, "Noch keine eigenen Preisänderungen. Die hinterlegten Tarife stammen aus den Preisblättern und Ihren Rechnungen."));
      return box;
    }
    const val = (v, unit) => (v === null || v === undefined ? "–" : `${num(v, 2)} ${unit}`);
    box.append(h("div", { class: "table-wrap" }, h("table", { class: "inv" },
      h("thead", {}, h("tr", {}, h("th", {}, "ab"), h("th", { class: "left" }, "Tarif"), h("th", {}, "Arbeitspreis"), h("th", {}, "Nacht"), h("th", {}, "Grundpreis"), h("th", {}, "Rabatt / Bonus"), h("th", {}, ""))),
      h("tbody", {}, d.preise.map((e) => h("tr", {},
        h("td", {}, dateLabel(e.from)),
        h("td", { class: "left" }, h("div", { class: "inv-name" }, h("span", {}, e.name), h("span", { class: "badge" }, ART[e.art])), e.bezeichnung ? h("div", { class: "muted small" }, e.bezeichnung) : null),
        h("td", {}, val(e.energy, "ct")),
        h("td", {}, val(e.energy_night, "ct")),
        h("td", {}, val(e.base_fee_year, "€/Jahr")),
        h("td", {}, e.rabatt === null || e.rabatt === undefined ? "–" : `${val(e.rabatt, "ct")}${e.rabatt_night !== null && e.rabatt_night !== undefined ? ` / ${val(e.rabatt_night, "ct")}` : ""}${e.rabatt_until ? ` bis ${dateLabel(e.rabatt_until)}` : ""}`),
        h("td", { class: "actions" },
          h("button", { class: "icon-btn", title: "Bearbeiten", onclick: () => this.startForm(e) }, icon(MDI.pencil, 18)),
          h("button", { class: "icon-btn", title: "Löschen", onclick: () => this.remove(e) }, icon(MDI.delete, 18)))))))));
    return box;
  }

  formView() {
    const f = this.form;
    const prod = this.product(f.art, f.product);
    const cur = prod?.current ?? {};
    const feed = f.art === "feed_in";
    const set = (key, rerender = false) => (e) => {
      f[key] = e.target.value;
      if (rerender) this.p.renderView();
    };
    const field = (label, input, hint = null) => h("label", { class: "field" }, h("span", { class: "l" }, label), input, hint ? h("span", { class: "muted small" }, hint) : null);
    const numIn = (key, current) => h("input", { type: "text", inputmode: "decimal", value: f[key] ?? "", placeholder: current === null || current === undefined ? "" : `bisher ${fmtIn(current)}`, oninput: set(key) });
    const options = this.data.produkte.map((p) => h("option", { value: `${p.art}|${p.product}`, selected: p.art === f.art && p.product === f.product },
      `${ART[p.art]}: ${p.name}${p.in_use ? " (Ihr Vertrag)" : ""}`));
    const form = h("form", { class: "inv-form", onsubmit: (e) => { e.preventDefault(); this.save(); } });
    form.append(
      h("div", { class: "form-grid" },
        h("label", { class: "field", style: { gridColumn: "span 2" } }, h("span", { class: "l" }, "Tarif"), h("select", { disabled: !!f.id, onchange: (e) => { [f.art, f.product] = e.target.value.split("|"); this.p.renderView(); } }, options)),
        field("Gültig ab", h("input", { type: "date", required: true, value: f.from, onchange: set("from") }), cur.from ? `bisher gültig ab ${dateLabel(cur.from)}` : null),
        field("Bezeichnung (optional)", h("input", { type: "text", maxlength: 80, value: f.bezeichnung ?? "", placeholder: "z. B. Preisänderung vkw", oninput: set("bezeichnung") })),
      ),
      h("div", { class: "form-grid" },
        field(feed ? "Vergütung ct/kWh netto" : prod?.has_night ? "Tagstrom ct/kWh netto" : "Arbeitspreis ct/kWh netto", numIn("energy", cur.energy),
          feed && cur.tiers ? "ersetzt die Mengenstaffel" : null),
        !feed && prod?.has_night ? field("Nachtstrom ct/kWh netto", numIn("energy_night", cur.energy_night)) : null,
        !feed ? field("Grundpreis €/Jahr netto", numIn("base_fee_year", cur.base_fee_year)) : null,
      ),
      h("div", { class: "form-grid" },
        field(feed ? "Bonus ct/kWh" : "Rabatt ct/kWh (negativ)", numIn("rabatt", cur.rabatt), feed ? "positiv = mehr Vergütung" : "z. B. −8,00; 0 = kein Rabatt mehr"),
        !feed && prod?.has_night ? field("Rabatt Nacht ct/kWh", numIn("rabatt_night", cur.rabatt_night)) : null,
        field(feed ? "Bonus bis" : "Rabatt bis", h("input", { type: "date", value: f.rabatt_until ?? "", onchange: set("rabatt_until") }), "leer = unbefristet"),
      ),
      h("div", { class: "muted small" }, "Ohne Eingabe beim Rabatt laufen befristete Rabatte der bisherigen Preise bis zu ihrem Ende weiter."),
      h("div", { class: "row wrap form-actions" },
        h("button", { type: "submit", class: "chip active", disabled: this.busy }, this.busy ? "Speichere …" : "Speichern"),
        h("button", { type: "button", class: "chip", onclick: () => { this.form = null; this.error = null; this.p.renderView(); } }, "Abbrechen"),
        this.error ? h("span", { class: "form-error", role: "alert" }, icon(MDI.alert, 14), this.error) : null),
    );
    return h("div", { class: "inv-block", style: { marginBottom: "16px" } }, form);
  }
}
