// Styles: HA-Theme-Variablen wie im Power-Tree-Panel, dadurch automatisch Hell/Dunkel.
// Diagrammfarben: validierte kategoriale Palette (Slots 1–4 + Grün für Einspeisung),
// je Modus eigene Stufen (siehe dataviz-Validator: hell + dunkel bestanden).
export const STYLE = `
:host {
  --gi-bg: var(--primary-background-color);
  --gi-card: var(--card-background-color, var(--ha-card-background));
  --gi-text: var(--primary-text-color);
  /* Sekundärtext näher an der Haupttextfarbe: im dunklen Design heller, besser lesbar */
  --gi-sub: color-mix(in srgb, var(--secondary-text-color) 65%, var(--primary-text-color) 35%);
  --gi-div: var(--divider-color);
  --gi-accent: var(--primary-color);
  --gi-raised: color-mix(in srgb, var(--gi-card) 88%, var(--gi-text) 12%);
  --gi-hover: color-mix(in srgb, var(--gi-card) 80%, var(--gi-text) 20%);
  --gi-sel: color-mix(in srgb, var(--gi-card) 75%, var(--gi-accent) 25%);
  --gi-grid: color-mix(in srgb, var(--gi-text) 10%, transparent);
  --gi-axis: color-mix(in srgb, var(--gi-text) 28%, transparent);
  --gi-c1: #257de0; --gi-c2: #f47230; --gi-c3: #00b894; --gi-c4: #f2a600;
  --gi-feed: #008a17; --gi-neutral: #a3a3a3; --gi-warn: #fbb315;
  display: flex; flex-direction: column; height: 100vh; height: 100dvh; overflow: hidden; background: var(--gi-bg); color: var(--gi-text);
  font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif); font-size: 14px;
}
:host([dark]) {
  --gi-c1: #338ced; --gi-c2: #e76624; --gi-c3: #00a888; --gi-c4: #d28e05;
  --gi-feed: #0aac23; --gi-neutral: #6b6b6b;
}
* { box-sizing: border-box; }
button { font: inherit; color: inherit; cursor: pointer; }
select, input { font: inherit; color: var(--gi-text); background: var(--gi-raised); border: 1px solid var(--gi-div); border-radius: 8px; padding: 6px 10px; }
.ico { flex: none; }
.muted { color: var(--gi-sub); }
.small { font-size: 12px; }
.row { display: flex; align-items: center; gap: 8px; }
.row.wrap { flex-wrap: wrap; }
.grow { flex: 1; min-width: 0; }
.empty { padding: 32px; color: var(--gi-sub); }
.num { font-variant-numeric: tabular-nums; }

header { display: flex; align-items: center; gap: 12px; height: var(--header-height, 56px); padding: 0 12px 0 8px; background: var(--app-header-background-color, var(--gi-card)); color: var(--app-header-text-color, var(--gi-text)); border-bottom: 1px solid var(--gi-div); flex: none; }
.icon-btn { display: inline-flex; align-items: center; justify-content: center; width: 36px; height: 36px; border-radius: 50%; border: 0; background: transparent; }
.icon-btn:hover { background: var(--gi-hover); }
.icon-btn.menu-btn { display: none; }
:host([narrow]) .icon-btn.menu-btn, :host([sidebar-hidden]) .icon-btn.menu-btn { display: inline-flex; }
.brand { display: flex; align-items: center; gap: 8px; font-size: 20px; font-weight: 400; padding-left: 8px; white-space: nowrap; }
.brand .ico { color: var(--gi-accent); }
.tabs { display: flex; align-self: stretch; margin-left: 12px; }
.tab { background: none; border: 0; border-bottom: 2px solid transparent; padding: 0 14px; color: var(--gi-sub); font-weight: 500; }
.tab.active { color: var(--gi-text); border-bottom-color: var(--gi-accent); }
.spacer { flex: 1; }
.stamp { color: var(--gi-sub); font-size: 12px; white-space: nowrap; }
:host([narrow]) .stamp, :host([narrow]) .brand span { display: none; }
:host([narrow]) .tabs { margin-left: 0; }
:host([narrow]) .tab { padding: 0 10px; }

.chip { display: inline-flex; align-items: center; gap: 6px; height: 32px; padding: 0 12px; border-radius: 16px; border: 1px solid var(--gi-div); background: var(--gi-card); font-size: 13px; font-weight: 500; white-space: nowrap; }
.chip:hover { background: var(--gi-hover); }
.chip.active { background: var(--gi-sel); border-color: var(--gi-accent); }
.badge { display: inline-flex; align-items: center; gap: 4px; height: 22px; padding: 0 8px; border-radius: 11px; background: var(--gi-raised); color: var(--gi-sub); font-size: 12px; font-weight: 500; white-space: nowrap; }
.badge.accent { background: var(--gi-sel); color: var(--gi-text); }
.badge.warn { color: var(--gi-text); }
.badge.warn .ico { color: var(--gi-warn); }

main { flex: 1; min-height: 0; overflow: auto; padding: 16px 24px 24px; overscroll-behavior: contain; }
:host([narrow]) main { padding: 12px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr)); gap: 16px; margin-bottom: 16px; }
.grid.tiles { grid-template-columns: repeat(auto-fill, minmax(min(100%, 180px), 1fr)); }
.span2 { grid-column: span 2; }
.span-all { grid-column: 1 / -1; }
@media (max-width: 760px) { .span2 { grid-column: 1 / -1; } }

.panel { background: var(--gi-card); border: 1px solid var(--gi-div); border-radius: 14px; padding: 16px; min-width: 0; position: relative; }
.panel > h2 { margin: 0 0 4px; font-size: 16px; font-weight: 500; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.panel > .sub { color: var(--gi-sub); font-size: 12px; margin-bottom: 12px; }
.panel-head { display: flex; align-items: flex-start; gap: 12px; justify-content: space-between; flex-wrap: wrap; margin-bottom: 12px; }
.panel-head h2 { margin: 0; font-size: 16px; font-weight: 500; }
.panel-head .sub { color: var(--gi-sub); font-size: 12px; margin-top: 2px; }

/* Kennzahlen */
.tile { background: var(--gi-card); border: 1px solid var(--gi-div); border-radius: 14px; padding: 14px 16px; display: flex; flex-direction: column; gap: 4px; min-width: 0; cursor: default; }
.tile.link { cursor: pointer; }
.tile.link:hover { border-color: var(--gi-sub); }
.tile .label { color: var(--gi-sub); font-size: 13px; display: flex; align-items: center; gap: 6px; }
.tile .label .ico { color: var(--gi-sub); }
.tile .value { font-size: 26px; font-weight: 600; line-height: 1.15; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tile .value .unit { font-size: 15px; font-weight: 500; color: var(--gi-sub); margin-left: 4px; }
.tile .foot { color: var(--gi-sub); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tile.hero .value { font-size: 32px; }

/* Balkenliste (wie Bilanz im Power-Tree-Panel) */
.bars { display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(60px, 1fr) auto; gap: 10px 14px; align-items: center; }
.bars.wide { grid-template-columns: minmax(0, 1fr) 56px auto; }
.bars.two { grid-template-columns: minmax(0, 1fr) auto; }
.bars .name { display: flex; align-items: center; gap: 8px; min-width: 0; }
.bars .name span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bars .track { height: 6px; border-radius: 3px; background: var(--gi-raised); overflow: hidden; }
.bars .fill { height: 100%; border-radius: 0 3px 3px 0; }
.bars .val { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.bars .total { font-weight: 600; }
.bars .sep { grid-column: 1 / -1; height: 1px; background: var(--gi-div); }
.key { width: 10px; height: 10px; border-radius: 3px; flex: none; }
.key.line { width: 14px; height: 2px; border-radius: 1px; }

/* Gestapelter Balken (100 %) */
.stack { display: flex; gap: 2px; height: 28px; margin: 6px 0 14px; }
.stack .seg { height: 100%; min-width: 2px; position: relative; display: flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 600; color: #fff; overflow: visible; }
.stack .seg:last-child { border-radius: 0 4px 4px 0; }
.stack .seg.dark-ink { color: #0b0b0b; }

.legend { display: flex; flex-wrap: wrap; gap: 6px 16px; color: var(--gi-sub); font-size: 12px; margin-top: 8px; }
.legend .item { display: inline-flex; align-items: center; gap: 6px; }
.legend button.toggle-item { font: inherit; color: var(--gi-text); background: none; border: 1px solid transparent; border-radius: 12px; padding: 2px 8px 2px 6px; cursor: pointer; }
.legend button.toggle-item:hover { background: var(--gi-hover); }
.legend button.toggle-item.off { color: var(--gi-sub); text-decoration: line-through; }
.legend button.toggle-item.off .key { background: transparent !important; outline: 1.5px solid var(--gi-sub); outline-offset: -1.5px; }
.inv-filter { gap: 8px; margin-bottom: 12px; }
.inv-filter select { height: 32px; border-radius: 16px; }

/* SVG-Diagramme */
.chart { position: relative; width: 100%; }
.chart svg { display: block; width: 100%; overflow: visible; }
.chart text { fill: var(--gi-sub); font-size: 11px; font-family: inherit; }
.chart text.val { fill: var(--gi-text); font-weight: 600; }
.chart .gridline { stroke: var(--gi-grid); stroke-width: 1; }
.chart .baseline { stroke: var(--gi-axis); stroke-width: 1; }
.chart .ref { stroke: var(--gi-sub); stroke-width: 1.5; stroke-dasharray: 6 4; }
.chart .band { fill: color-mix(in srgb, var(--gi-c4) 14%, transparent); }
.chart .hit { fill: transparent; cursor: default; }
.chart .hover-col { fill: var(--gi-hover); opacity: .5; }
.chart .cross { stroke: var(--gi-sub); stroke-width: 1; }
.tip { position: absolute; z-index: 3; pointer-events: none; background: var(--gi-card); border: 1px solid var(--gi-div); border-radius: 10px; padding: 8px 10px; box-shadow: 0 6px 20px rgba(0,0,0,.25); font-size: 12px; min-width: 150px; display: none; }
.tip.show { display: block; }
.tip .t { font-weight: 600; margin-bottom: 4px; }
.tip .r { display: flex; align-items: center; gap: 6px; justify-content: space-between; }
.tip .r .l { display: flex; align-items: center; gap: 6px; color: var(--gi-sub); }
.tip .r .v { font-variant-numeric: tabular-nums; }
.tip .r.sum { border-top: 1px solid var(--gi-div); margin-top: 4px; padding-top: 4px; font-weight: 600; }

/* Staffel-Fortschritt */
.meter { position: relative; height: 10px; border-radius: 5px; background: var(--gi-raised); margin: 28px 0 8px; }
.meter .fill { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 5px 0 0 5px; background: var(--gi-feed); }
.meter .mark { position: absolute; top: -6px; bottom: -6px; width: 2px; background: var(--gi-text); border-radius: 1px; }
.meter .mark span { position: absolute; bottom: 100%; transform: translateX(-50%); margin-bottom: 4px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.meter .limit { position: absolute; top: -4px; bottom: -4px; border-left: 1.5px dashed var(--gi-sub); }
.meter-scale { display: flex; justify-content: space-between; color: var(--gi-sub); font-size: 12px; }

/* Tabelle */
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { padding: 7px 10px; text-align: right; white-space: nowrap; border-bottom: 1px solid var(--gi-div); font-variant-numeric: tabular-nums; }
th { color: var(--gi-sub); font-weight: 500; font-size: 12px; }
th:first-child, td:first-child { text-align: left; }
tr.partial td { color: var(--gi-sub); }
tfoot td { font-weight: 600; border-bottom: 0; }

/* Vertragsverlauf */
.timeline { position: relative; padding-top: 16px; }
.lane { display: grid; grid-template-columns: 96px 1fr; align-items: center; gap: 12px; margin-bottom: 10px; }
.lane .lname { color: var(--gi-sub); font-size: 13px; }
.lane .ltrack { position: relative; height: 40px; }
.lane .seg { position: absolute; top: 0; bottom: 0; border-radius: 8px; border: 1px solid var(--gi-div); background: var(--gi-raised); padding: 4px 10px; overflow: hidden; display: flex; flex-direction: column; justify-content: center; min-width: 6px; }
.lane .seg.current { background: var(--gi-sel); border-color: var(--gi-accent); }
.lane .seg .t { font-size: 12.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.lane .seg .s { font-size: 11px; color: var(--gi-sub); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.lane .seg.open { border-right-style: dashed; border-top-right-radius: 0; border-bottom-right-radius: 0; }
.tl-axis { position: relative; height: 18px; margin-left: 108px; color: var(--gi-sub); font-size: 11px; }
.tl-axis span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
.tl-today { position: absolute; top: 14px; bottom: 18px; border-left: 1.5px dashed var(--gi-sub); pointer-events: none; }
.tl-today span { position: absolute; top: -14px; transform: translateX(-50%); line-height: 12px; font-size: 11px; color: var(--gi-sub); }

/* Tarifvergleich */
.cmp { display: grid; grid-template-columns: minmax(150px, 220px) 1fr auto; gap: 10px 14px; align-items: center; }
.cmp .name { min-width: 0; }
.cmp .name .t { font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cmp .name .s { font-size: 12px; color: var(--gi-sub); display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.cmp .bar { display: flex; gap: 2px; height: 18px; }
.cmp .bar .seg { height: 100%; }
.cmp .bar .seg:last-child { border-radius: 0 4px 4px 0; }
.cmp .bar.estimated .seg:last-child { background-image: repeating-linear-gradient(135deg, transparent 0 4px, rgba(0,0,0,.28) 4px 6px); }
.cmp .val { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.cmp .val .d { font-size: 12px; color: var(--gi-sub); }
.cmp .row-current .t { font-weight: 700; }

/* Tarifmodelle */
.models { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 240px), 1fr)); gap: 12px; }
.model { border: 1px solid var(--gi-div); border-radius: 12px; padding: 12px 14px; background: var(--gi-card); display: flex; flex-direction: column; gap: 6px; }
.model.current { border-color: var(--gi-accent); background: var(--gi-sel); }
.model .t { font-weight: 600; }
.model .big { font-size: 22px; font-weight: 600; }
.model .big .unit { font-size: 13px; color: var(--gi-sub); font-weight: 500; margin-left: 3px; }
.mini { display: block; width: 100%; height: 36px; }
.mini path.l { fill: none; stroke: var(--gi-accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.mini path.a { fill: color-mix(in srgb, var(--gi-accent) 10%, transparent); stroke: none; }

.notes { margin-top: 10px; display: flex; flex-direction: column; gap: 4px; color: var(--gi-sub); font-size: 12px; }
.notes div { display: flex; gap: 6px; align-items: flex-start; }
.notes .ico { color: var(--gi-warn); margin-top: 1px; }
.loading { color: var(--gi-sub); padding: 24px 0; text-align: center; }
.toggle { display: inline-flex; border: 1px solid var(--gi-div); border-radius: 16px; overflow: hidden; }
.toggle button { border: 0; background: transparent; padding: 0 12px; height: 30px; font-size: 13px; font-weight: 500; color: var(--gi-sub); }
.toggle button.on { background: var(--gi-sel); color: var(--gi-text); }

/* Rechnungen */
table.inv td, table.inv th { vertical-align: top; }
table.inv .left { text-align: left; }
tr.inv-row { cursor: pointer; }
tr.inv-row:hover td { background: var(--gi-hover); }
tr.inv-row.open td { border-bottom-color: transparent; }
tr.inv-row .chev { display: inline-block; width: 14px; color: var(--gi-sub); }
.inv-name { display: flex; align-items: center; gap: 6px; }
.inv-name .ico { color: var(--gi-warn); }
.diff { display: inline-flex; align-items: center; gap: 4px; font-weight: 600; }
.diff .ico { color: var(--gi-warn); }
td.actions { padding: 0 2px; }
td.actions .icon-btn { width: 32px; height: 32px; color: var(--gi-sub); }
td.actions .icon-btn:hover { color: var(--gi-text); }
tr.inv-detail > td { white-space: normal; text-align: left; background: color-mix(in srgb, var(--gi-raised) 50%, transparent); }
.inv-more { display: flex; flex-wrap: wrap; gap: 16px 32px; padding: 4px 0 8px 14px; }
.inv-more h3 { margin: 4px 0 6px; font-size: 13px; font-weight: 500; }
.inv-more .notes { flex-basis: 100%; }
table.mini-table { width: auto; font-size: 12px; }
table.mini-table th, table.mini-table td { padding: 4px 10px; }
table.mini-table tr.sum td { font-weight: 600; }
.inv-block { min-width: 0; max-width: 100%; }
.inv-cards { display: flex; flex-direction: column; gap: 10px; }
.inv-card { border: 1px solid var(--gi-div); border-radius: 12px; padding: 10px 6px 10px 12px; }
.inv-card .grow { min-width: 0; cursor: pointer; }
.inv-card .inv-name b { font-weight: 600; }
.inv-card-vals { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-top: 8px; cursor: pointer; }
.inv-card .kv { display: flex; flex-direction: column; gap: 2px; min-width: 0; font-variant-numeric: tabular-nums; }
.inv-card .inv-more { padding: 10px 6px 0 0; }
.inv-form { display: flex; flex-direction: column; gap: 14px; align-items: flex-start; }
.form-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 180px), 1fr)); gap: 12px 16px; width: 100%; align-items: start; }
.field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.field .l { font-size: 12px; color: var(--gi-sub); }
.field input { width: 100%; box-sizing: border-box; height: 36px; }
.field.check { flex-direction: row; align-items: center; gap: 8px; min-height: 36px; margin-top: 18px; }
.field.check input { width: 18px; height: 18px; }
.inv-details { width: 100%; }
.inv-details summary { cursor: pointer; color: var(--gi-sub); font-size: 13px; margin-bottom: 10px; }
.form-actions button[disabled] { opacity: .6; cursor: default; }
.form-error { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; }
.form-error .ico { color: var(--gi-warn); }
`;
