// Tarife: eigene Tarife anlegen (z. B. Angebote anderer Lieferanten zum Vergleich)
import { MDI, dateLabel, h, icon, num } from "./util.js";

const fmtIn = (v) => (v === null || v === undefined ? "" : String(v).replace(".", ","));
const ART = { supply: "Bezug", feed_in: "Einspeisung" };
const TYPES = {
  supply: [["fixed", "Fixpreis"], ["tagnacht", "Tag/Nacht"], ["spot", "Dynamisch (Börse + Aufschlag)"]],
  feed_in: [["fixed", "Fixpreis"], ["spot", "Dynamisch (Börse − Abschlag)"]],
};
const TYPE_NAME = { fixed: "Fixpreis", tagnacht: "Tag/Nacht", spot: "Dynamisch" };
const ALWAYS = "2000-01-01";
const EMPTY = {
  art: "supply", typ: "fixed", name: "", from: "", energy: "", energy_night: "", markup: "", base_fee_year: "",
  rabatt: "", rabatt_night: "", rabatt_until: "", vertrag: false, vertrag_ab: "", oeko_plus: false,
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export class OwnTariffsView {
  constructor(panel) {
    this.p = panel;
    this.form = null;
    this.error = null;
    this.busy = false;
    this.info = null;
  }

  get data() {
    return this.p.prices.data;
  }

  startForm(t = null) {
    this.error = null;
    this.info = null;
    if (t) {
      this.form = { ...EMPTY, ...t, from: t.from === ALWAYS ? "" : t.from, rabatt_until: t.rabatt_until ?? "" };
      for (const k of ["energy", "energy_night", "markup", "base_fee_year", "rabatt", "rabatt_night"]) this.form[k] = fmtIn(t[k]);
    } else {
      this.form = { ...EMPTY };
    }
    this.p.renderView();
  }

  // Monate, Rechnungen und Vergleich mit den neuen Tarifdaten neu rechnen
  invalidate() {
    this.p.monthsData = null;
    this.p.invoices.data = null;
    this.p.cmp = null;
  }

  async save() {
    const f = this.form;
    const tarif = {
      id: f.id, art: f.art, typ: f.typ, name: f.name, from: f.from, energy: f.energy, energy_night: f.energy_night,
      markup: f.markup, base_fee_year: f.base_fee_year, rabatt: f.rabatt, rabatt_night: f.rabatt_night, rabatt_until: f.rabatt_until,
    };
    if (f.vertrag && !f.vertrag_ab) {
      this.error = "Vertrag ab: Datum fehlt";
      this.p.renderView();
      return;
    }
    this.busy = true;
    this.p.renderView();
    try {
      const res = await this.p.ws("gridinsight/tariff/save", {
        tarif, vertrag_ab: f.vertrag ? f.vertrag_ab : null, oeko_plus: f.art === "supply" && !!f.oeko_plus,
      });
      this.form = null;
      this.error = null;
      this.invalidate();
      if (res.reload) {
        // Vertrag geändert -> die Integration lädt neu
        this.info = `„${res.tarif.name}“ ist ab ${dateLabel(f.vertrag_ab)} Ihr Vertrag. GridInsight lädt neu …`;
        this.p.renderView();
        await sleep(4000);
        this.info = null;
        this.busy = false;
        this.p.reloadTab();
        return;
      }
      this.busy = false;
      await this.p.prices.load();
      this.p.loadCompare(this.p.cmpRange);
    } catch (err) {
      this.busy = false;
      this.error = err.message ?? String(err);
      this.p.renderView();
    }
  }

  async remove(t) {
    if (!window.confirm(`Eigenen Tarif „${t.name}“ samt seinen Preisänderungen löschen?`)) return;
    try {
      await this.p.ws("gridinsight/tariff/delete", { tarif_id: t.id });
    } catch (err) {
      window.alert(`Löschen fehlgeschlagen: ${err.message ?? err}`);
      return;
    }
    if (this.form?.id === t.id) this.form = null;
    this.invalidate();
    await this.p.prices.load();
    this.p.loadCompare(this.p.cmpRange);
  }

  // ── Ansicht ──────────────────────────────────────────────────────────────
  panel() {
    const box = h("div", { class: "panel span-all" });
    const d = this.data;
    box.append(h("div", { class: "panel-head" },
      h("div", {},
        h("h2", {}, "Eigene Tarife"),
        h("div", { class: "sub" }, "Neue Tarife anlegen, z. B. das Angebot eines anderen Lieferanten. Sie erscheinen im Tarifvergleich und lassen sich als Vertrag übernehmen. Netz und Abgaben rechnet GridInsight wie bisher dazu.")),
      d && !d.error && !this.form ? h("button", { class: "chip active", onclick: () => this.startForm() }, icon(MDI.plus, 16), "Tarif anlegen") : null));
    if (!d || d.error) return box; // lädt/Fehler: zeigt das Panel der Preisänderungen
    if (this.info) box.append(h("div", { class: "notes" }, h("div", {}, icon(MDI.alert, 14), h("span", {}, this.info))));
    if (this.form) box.append(this.formView());
    const list = d.tarife ?? [];
    if (!list.length) {
      if (!this.form) box.append(h("p", { class: "muted" }, "Noch keine eigenen Tarife."));
      return box;
    }
    const ct = (v) => (v === null || v === undefined ? null : `${num(v, 2)} ct`);
    const prices = (t) => {
      if (t.typ === "spot") return `Börse ${t.art === "supply" ? "+" : "−"} ${num(t.markup ?? 0, 2)} ct`;
      if (t.typ === "tagnacht") return `Tag ${ct(t.energy)} · Nacht ${ct(t.energy_night)}`;
      return ct(t.energy);
    };
    const rabatt = (t) => (t.rabatt === null || t.rabatt === undefined ? "–"
      : `${ct(t.rabatt)}${t.rabatt_night !== null && t.rabatt_night !== undefined ? ` / ${ct(t.rabatt_night)}` : ""}${t.rabatt_until ? ` bis ${dateLabel(t.rabatt_until)}` : ""}`);
    box.append(h("div", { class: "table-wrap" }, h("table", { class: "inv" },
      h("thead", {}, h("tr", {}, h("th", { class: "left" }, "Tarif"), h("th", {}, "Modell"), h("th", {}, "Arbeitspreis"), h("th", {}, "Grundpreis"),
        h("th", {}, "Rabatt / Bonus"), h("th", {}, "ab"), h("th", {}, ""))),
      h("tbody", {}, list.map((t) => h("tr", {},
        h("td", { class: "left" }, h("div", { class: "inv-name" }, h("span", {}, t.name), h("span", { class: "badge" }, ART[t.art]),
          t.in_use ? h("span", { class: "badge" }, "Ihr Vertrag") : null)),
        h("td", {}, TYPE_NAME[t.typ] ?? t.typ),
        h("td", {}, prices(t)),
        h("td", {}, t.art === "supply" ? `${num(t.base_fee_year ?? 0, 2)} €/Jahr` : "–"),
        h("td", {}, rabatt(t)),
        h("td", {}, t.from === ALWAYS ? "immer" : dateLabel(t.from)),
        h("td", { class: "actions" },
          h("button", { class: "icon-btn", title: "Bearbeiten", onclick: () => this.startForm(t) }, icon(MDI.pencil, 18)),
          h("button", { class: "icon-btn", title: t.in_use ? "Als Vertrag eingetragen – erst in den Einstellungen entfernen" : "Löschen",
            disabled: t.in_use, onclick: () => this.remove(t) }, icon(MDI.delete, 18)))))))));
    return box;
  }

  formView() {
    const f = this.form;
    const feed = f.art === "feed_in";
    const spot = f.typ === "spot";
    const night = f.typ === "tagnacht";
    const set = (key, rerender = false) => (e) => {
      f[key] = e.target.type === "checkbox" ? e.target.checked : e.target.value;
      if (rerender) this.p.renderView();
    };
    const field = (label, input, hint = null) => h("label", { class: "field" }, h("span", { class: "l" }, label), input, hint ? h("span", { class: "muted small" }, hint) : null);
    const numIn = (key, ph = "") => h("input", { type: "text", inputmode: "decimal", value: f[key] ?? "", placeholder: ph, oninput: set(key) });
    const art = (k, label) => h("button", {
      type: "button", class: f.art === k ? "on" : "", disabled: !!f.id && f.art !== k,
      onclick: () => {
        f.art = k;
        if (!TYPES[k].some(([t]) => t === f.typ)) f.typ = "fixed";
        this.p.renderView();
      },
    }, label);
    const form = h("form", { class: "inv-form", onsubmit: (e) => { e.preventDefault(); this.save(); } });
    form.append(...[
      h("div", { class: "toggle" }, art("supply", "Strombezug"), art("feed_in", "Einspeisung")),
      h("div", { class: "form-grid" },
        h("label", { class: "field", style: { gridColumn: "span 2" } }, h("span", { class: "l" }, "Name"),
          h("input", { type: "text", required: true, maxlength: 60, value: f.name, placeholder: feed ? "z. B. PV-Tarif Anbieter X" : "z. B. Anbieter X Fix 12 Monate", oninput: set("name") })),
        field("Preismodell", h("select", { onchange: set("typ", true) },
          TYPES[f.art].map(([k, label]) => h("option", { value: k, selected: f.typ === k }, label)))),
        field("Preise gültig ab", h("input", { type: "date", value: f.from, onchange: set("from") }), "leer = auch für alle früheren Monate"),
      ),
      h("div", { class: "form-grid" },
        spot
          ? field(feed ? "Abschlag ct/kWh netto" : "Aufschlag ct/kWh netto", numIn("markup", "0,00"), feed ? "Vergütung = Börsenpreis − Abschlag" : "Energie = Börsenpreis + Aufschlag")
          : field(feed ? "Vergütung ct/kWh netto" : night ? "Tagstrom ct/kWh netto" : "Arbeitspreis ct/kWh netto", numIn("energy")),
        night ? field("Nachtstrom ct/kWh netto", numIn("energy_night"), "nach dem Nachtstrom-Zählwerk") : null,
        feed ? null : field("Grundpreis €/Jahr netto", numIn("base_fee_year", "0,00")),
      ),
      h("div", { class: "form-grid" },
        field(feed ? "Bonus ct/kWh (optional)" : "Rabatt ct/kWh (optional, negativ)", numIn("rabatt"), feed ? "positiv = mehr Vergütung" : "z. B. −2,00"),
        night ? field("Rabatt Nacht ct/kWh", numIn("rabatt_night"), "leer = wie Tag") : null,
        field(feed ? "Bonus bis" : "Rabatt bis", h("input", { type: "date", value: f.rabatt_until ?? "", onchange: set("rabatt_until") }), "leer = unbefristet"),
      ),
      h("div", { class: "muted small" }, "Preise netto ohne USt, wie im Preisblatt. Spätere Preisänderungen tragen Sie unten unter „Eigene Preisänderungen“ ein."),
      h("div", { class: "form-grid" },
        h("label", { class: "field check" }, h("input", { type: "checkbox", checked: f.vertrag, onchange: set("vertrag", true) }),
          h("span", {}, feed ? "Als meinen Einspeisevertrag übernehmen" : "Als meinen Liefervertrag übernehmen")),
        f.vertrag ? field("Vertrag ab", h("input", { type: "date", value: f.vertrag_ab, onchange: set("vertrag_ab") })) : null,
        f.vertrag && !feed ? h("label", { class: "field check" }, h("input", { type: "checkbox", checked: f.oeko_plus, onchange: set("oeko_plus") }), h("span", {}, "mit Öko+")) : null,
      ),
      f.vertrag ? h("div", { class: "muted small" }, "Der Vertrag wird in den Einstellungen der Integration eingetragen; GridInsight lädt danach neu. Entfernen lässt er sich dort unter „Vertrag entfernen“.") : null,
      h("div", { class: "row wrap form-actions" },
        h("button", { type: "submit", class: "chip active", disabled: this.busy }, this.busy ? "Speichere …" : "Speichern"),
        h("button", { type: "button", class: "chip", onclick: () => { this.form = null; this.error = null; this.p.renderView(); } }, "Abbrechen"),
        this.error ? h("span", { class: "form-error", role: "alert" }, icon(MDI.alert, 14), this.error) : null),
    ].filter(Boolean));
    return h("div", { class: "inv-block", style: { marginBottom: "16px" } }, form);
  }
}
