// Kleine SVG-Diagramme ohne Bibliothek.  Regeln (dataviz): dünne Marken, Säulen <= 24 px
// mit 4 px gerundetem Ende, 2 px Abstand zwischen Stapelteilen, Linien 2 px, Fläche 10 %,
// Hilfslinien 1 px, Referenzlinien gestrichelt, Tooltip bei Hover, Werte in Textfarbe.
import { dayLabel, h, hourOf, niceTicks, num, svg, timeLabel } from "./util.js";

// Container, der bei Größenänderung neu zeichnet
function responsive(draw, height) {
  const box = h("div", { class: "chart", style: { height: `${height}px` } });
  let last = 0;
  const ro = new ResizeObserver(() => {
    const w = Math.floor(box.clientWidth);
    if (w && w !== last) {
      last = w;
      draw(box, w);
    }
  });
  ro.observe(box);
  return box;
}

export function tooltip(box) {
  let tip = box.querySelector(".tip");
  if (!tip) {
    tip = h("div", { class: "tip" });
    box.append(tip);
  }
  return {
    show(x, y, title, rows, sum) {
      tip.replaceChildren(
        h("div", { class: "t" }, title),
        ...rows.map((r) => h("div", { class: "r" },
          h("span", { class: "l" }, r.color ? h("span", { class: `key${r.line ? " line" : ""}`, style: { background: r.color } }) : null, r.label),
          h("span", { class: "v" }, r.value))),
        sum ? h("div", { class: "r sum" }, h("span", { class: "l" }, sum.label), h("span", { class: "v" }, sum.value)) : null,
      );
      tip.classList.add("show");
      const bw = box.clientWidth;
      const tw = tip.offsetWidth;
      const th = tip.offsetHeight;
      let left = x + 14;
      if (left + tw > bw) left = x - tw - 14;
      tip.style.left = `${Math.max(0, left)}px`;
      tip.style.top = `${Math.max(0, Math.min(y - th / 2, box.clientHeight - th))}px`;
    },
    hide() {
      tip.classList.remove("show");
    },
  };
}

// Pfad einer Säule mit 4 px Rundung oben (Datenende), eckig an der Basis
function colPath(x, y, w, hgt, round) {
  if (hgt <= 0) return "";
  const r = Math.min(round ? 4 : 0, w / 2, hgt);
  return `M${x},${y + hgt}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + hgt}Z`;
}

/**
 * Gestapelte Säulen.
 * items: [{ label, title, values: {key: number}, total, faded, flag }]
 *        flag: Summe mit "*" markieren (z. B. unvollständig)
 * cats:  [{ key, label, color }]
 */
export function columnChart({ items, cats, height = 260, unit = "€", digits = 2, valueLabels = true, sumLabel = "Summe" }) {
  return responsive((box, width) => {
    const pad = { l: 44, r: 8, t: 18, b: 26 };
    const ih = height - pad.t - pad.b;
    const iw = width - pad.l - pad.r;
    const totals = items.map((it) => it.total ?? cats.reduce((s, c) => s + Math.max(0, it.values[c.key] || 0), 0));
    const ticks = niceTicks(Math.max(...totals, 0.01), 4);
    const max = ticks[ticks.length - 1];
    const y = (v) => pad.t + ih - (v / max) * ih;
    const band = iw / Math.max(items.length, 1);
    const bw = Math.min(24, band * 0.62);
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, height, role: "img" });
    for (const t of ticks) {
      root.append(svg("line", { class: t === 0 ? "baseline" : "gridline", x1: pad.l, x2: width - pad.r, y1: y(t), y2: y(t) }));
      root.append(svg("text", { x: pad.l - 6, y: y(t) + 4, "text-anchor": "end" }, num(t, t >= 10 || t === 0 ? 0 : 1)));
    }
    const hover = svg("rect", { class: "hover-col", y: pad.t, height: ih, width: band, visibility: "hidden" });
    root.append(hover);
    const tip = tooltip(box);
    const every = Math.ceil(items.length / Math.max(1, Math.floor(iw / 44)));
    items.forEach((it, i) => {
      const cx = pad.l + band * i + band / 2;
      const x = cx - bw / 2;
      let acc = 0;
      const segs = cats.filter((c) => (it.values[c.key] || 0) > 0);
      segs.forEach((c, j) => {
        const v = it.values[c.key];
        const top = y(acc + v);
        const bottom = y(acc);
        // 2 px Abstand zwischen Stapelteilen (nicht an der Basis)
        const gap = acc > 0 ? 2 : 0;
        const hgt = bottom - top - gap;
        if (hgt > 0.5) root.append(svg("path", { d: colPath(x, top, bw, hgt, j === segs.length - 1), fill: c.color, opacity: it.faded ? 0.55 : 1 }));
        acc += v;
      });
      if (valueLabels && totals[i] > 0) {
        root.append(svg("text", { class: "val", x: cx, y: y(totals[i]) - 5, "text-anchor": "middle" }, num(totals[i], 0) + (it.flag ? "*" : "")));
      }
      if (i % every === 0) root.append(svg("text", { x: cx, y: height - 8, "text-anchor": "middle" }, it.label));
      const hit = svg("rect", { class: "hit", x: pad.l + band * i, y: pad.t, width: band, height: ih });
      hit.addEventListener("pointermove", (e) => {
        hover.setAttribute("x", pad.l + band * i);
        hover.setAttribute("visibility", "visible");
        const rows = cats.filter((c) => it.values[c.key]).map((c) => ({ label: c.label, color: c.color, value: `${num(it.values[c.key], digits)} ${unit}` }));
        const r = box.getBoundingClientRect();
        tip.show(e.clientX - r.left, e.clientY - r.top, it.title ?? it.label, rows.concat(it.extra ?? []),
          { label: sumLabel, value: `${num(totals[i], digits)} ${unit}` });
      });
      hit.addEventListener("pointerleave", () => {
        hover.setAttribute("visibility", "hidden");
        tip.hide();
      });
      root.append(hit);
    });
    box.querySelector("svg")?.remove();
    box.prepend(root);
  }, height);
}

/**
 * Säulen mit Vorzeichen um eine Nulllinie (z. B. Bilanz Bezug − Einspeisung).
 * items: [{ label, title, value, faded, extra }]
 */
export function signedChart({ items, height = 220, unit = "€", digits = 2, posColor, negColor, posLabel = "", negLabel = "", sumLabel = "Saldo" }) {
  return responsive((box, width) => {
    const pad = { l: 44, r: 8, t: 18, b: 26 };
    const ih = height - pad.t - pad.b;
    const iw = width - pad.l - pad.r;
    const vals = items.map((it) => it.value || 0);
    const hi = Math.max(0, ...vals);
    const lo = Math.min(0, ...vals);
    const span = niceTicks(Math.max(hi - lo, 0.01), 4);
    const step = span[1] - span[0] || 1;
    const top = Math.ceil(hi / step) * step;
    const bot = Math.floor(lo / step) * step;
    const ticks = [];
    for (let t = bot; t <= top + step / 2; t += step) ticks.push(Math.round(t * 1e6) / 1e6);
    const y = (v) => pad.t + ((top - v) / Math.max(top - bot, 0.01)) * ih;
    const band = iw / Math.max(items.length, 1);
    const bw = Math.min(24, band * 0.62);
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, height, role: "img" });
    for (const t of ticks) {
      root.append(svg("line", { class: t === 0 ? "baseline" : "gridline", x1: pad.l, x2: width - pad.r, y1: y(t), y2: y(t) }));
      root.append(svg("text", { x: pad.l - 6, y: y(t) + 4, "text-anchor": "end" }, num(t, Math.abs(step) >= 10 || t === 0 ? 0 : 1)));
    }
    const hover = svg("rect", { class: "hover-col", y: pad.t, height: ih, width: band, visibility: "hidden" });
    root.append(hover);
    const tip = tooltip(box);
    const every = Math.ceil(items.length / Math.max(1, Math.floor(iw / 44)));
    items.forEach((it, i) => {
      const cx = pad.l + band * i + band / 2;
      const v = it.value || 0;
      const y0 = y(0);
      const y1 = y(v);
      const hgt = Math.abs(y1 - y0);
      if (hgt > 0.5) {
        // gerundetes Ende zeigt vom Nullpunkt weg
        const d = v >= 0 ? colPath(cx - bw / 2, y1, bw, hgt, true)
          : `M${cx - bw / 2},${y0}V${y0 + hgt - Math.min(4, hgt)}Q${cx - bw / 2},${y0 + hgt} ${cx - bw / 2 + Math.min(4, bw / 2)},${y0 + hgt}H${cx + bw / 2 - Math.min(4, bw / 2)}Q${cx + bw / 2},${y0 + hgt} ${cx + bw / 2},${y0 + hgt - Math.min(4, hgt)}V${y0}Z`;
        root.append(svg("path", { d, fill: v >= 0 ? posColor : negColor, opacity: it.faded ? 0.55 : 1 }));
      }
      if (Math.abs(v) >= 0.5) root.append(svg("text", { class: "val", x: cx, y: v >= 0 ? y1 - 5 : y1 + 13, "text-anchor": "middle" }, num(v, 0)));
      if (i % every === 0) root.append(svg("text", { x: cx, y: height - 8, "text-anchor": "middle" }, it.label));
      const hit = svg("rect", { class: "hit", x: pad.l + band * i, y: pad.t, width: band, height: ih });
      hit.addEventListener("pointermove", (e) => {
        hover.setAttribute("x", pad.l + band * i);
        hover.setAttribute("visibility", "visible");
        const r = box.getBoundingClientRect();
        tip.show(e.clientX - r.left, e.clientY - r.top, it.title ?? it.label, it.extra ?? [],
          { label: v >= 0 ? (posLabel || sumLabel) : (negLabel || sumLabel), value: `${num(v, digits)} ${unit}` });
      });
      hit.addEventListener("pointerleave", () => {
        hover.setAttribute("visibility", "hidden");
        tip.hide();
      });
      root.append(hit);
    });
    box.querySelector("svg")?.remove();
    box.prepend(root);
  }, height);
}

/**
 * Gruppierte Säulen (z. B. je Monat eine Säule pro Jahr).
 * groups: [{ label, title, values: [number|null, ...] }]
 * series: [{ label, color }]  – gleiche Reihenfolge wie values
 */
export function groupedChart({ groups, series, height = 260, unit = "kWh", digits = 0 }) {
  return responsive((box, width) => {
    const pad = { l: 48, r: 8, t: 14, b: 26 };
    const ih = height - pad.t - pad.b;
    const iw = width - pad.l - pad.r;
    const all = groups.flatMap((g) => g.values).filter((v) => v !== null && v !== undefined);
    const ticks = niceTicks(Math.max(...all, 0.01), 4);
    const max = ticks[ticks.length - 1];
    const y = (v) => pad.t + ih - (v / max) * ih;
    const band = iw / Math.max(groups.length, 1);
    const n = Math.max(series.length, 1);
    const bw = Math.max(2, Math.min(16, (band * 0.8 - (n - 1) * 2) / n));
    const groupW = n * bw + (n - 1) * 2;
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, height, role: "img" });
    for (const t of ticks) {
      root.append(svg("line", { class: t === 0 ? "baseline" : "gridline", x1: pad.l, x2: width - pad.r, y1: y(t), y2: y(t) }));
      root.append(svg("text", { x: pad.l - 6, y: y(t) + 4, "text-anchor": "end" }, num(t, 0)));
    }
    const hover = svg("rect", { class: "hover-col", y: pad.t, height: ih, width: band, visibility: "hidden" });
    root.append(hover);
    const tip = tooltip(box);
    groups.forEach((g, i) => {
      const cx = pad.l + band * i + band / 2;
      const x0 = cx - groupW / 2;
      g.values.forEach((v, j) => {
        if (v === null || v === undefined || v <= 0) return;
        const top = y(v);
        const hgt = y(0) - top;
        if (hgt > 0.5) root.append(svg("path", { d: colPath(x0 + j * (bw + 2), top, bw, hgt, true), fill: series[j].color, opacity: series[j].faded?.[i] ? 0.55 : 1 }));
      });
      root.append(svg("text", { x: cx, y: height - 8, "text-anchor": "middle" }, g.label));
      const hit = svg("rect", { class: "hit", x: pad.l + band * i, y: pad.t, width: band, height: ih });
      hit.addEventListener("pointermove", (e) => {
        hover.setAttribute("x", pad.l + band * i);
        hover.setAttribute("visibility", "visible");
        const rows = series.map((s, j) => ({ label: s.label, color: s.color, value: g.values[j] === null || g.values[j] === undefined ? "keine Daten" : `${num(g.values[j], digits)} ${unit}${s.faded?.[i] ? " (laufend)" : ""}` }));
        const r = box.getBoundingClientRect();
        tip.show(e.clientX - r.left, e.clientY - r.top, g.title ?? g.label, rows.concat(g.extra ?? []));
      });
      hit.addEventListener("pointerleave", () => {
        hover.setAttribute("visibility", "hidden");
        tip.hide();
      });
      root.append(hit);
    });
    box.querySelector("svg")?.remove();
    box.prepend(root);
  }, height);
}

/**
 * Zeitreihe (Treppenlinie für Preise).
 * series: [{ key, label, color, points: [[Date, value|null], ...], step, area }]
 * bands:  [{ from: Date, to: Date, label }]  (z. B. Sommer-Niedertarif)
 */
export function lineChart({ series, bands = [], now = null, height = 240, unit = "ct", digits = 2, start, end, refs = [] }) {
  return responsive((box, width) => {
    const pad = { l: 40, r: 12, t: 16, b: 26 };
    const ih = height - pad.t - pad.b;
    const iw = width - pad.l - pad.r;
    const t0 = start.getTime();
    const t1 = end.getTime();
    const x = (d) => pad.l + ((d.getTime() - t0) / (t1 - t0)) * iw;
    const all = series.flatMap((s) => s.points.map((p) => p[1])).filter((v) => v !== null && v !== undefined);
    const minV = Math.min(0, ...all);
    const ticks = niceTicks(Math.max(...all, 1), 4);
    const max = ticks[ticks.length - 1];
    const y = (v) => pad.t + ih - ((v - minV) / (max - minV)) * ih;
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, height, role: "img" });
    for (const b of bands) {
      const bx0 = Math.max(pad.l, x(b.from));
      const bx1 = Math.min(width - pad.r, x(b.to));
      if (bx1 > bx0) {
        root.append(svg("rect", { class: "band", x: bx0, y: pad.t, width: bx1 - bx0, height: ih }));
        if (b.label && bx1 - bx0 > 50) root.append(svg("text", { x: (bx0 + bx1) / 2, y: pad.t + 11, "text-anchor": "middle" }, b.label));
      }
    }
    for (const t of ticks) {
      root.append(svg("line", { class: t === 0 ? "baseline" : "gridline", x1: pad.l, x2: width - pad.r, y1: y(t), y2: y(t) }));
      root.append(svg("text", { x: pad.l - 6, y: y(t) + 4, "text-anchor": "end" }, num(t, 0)));
    }
    // Stunden-Achse
    const hours = (t1 - t0) / 3600000;
    const stepH = hours > 30 ? (iw < 500 ? 12 : 6) : (iw < 400 ? 6 : 3);
    for (let d = new Date(t0); d.getTime() <= t1; d = new Date(d.getTime() + stepH * 3600000)) {
      const hh = hourOf(d);
      const label = hh === 0 ? dayLabel(d) : `${hh}:00`;
      root.append(svg("text", { x: x(d), y: height - 8, "text-anchor": d.getTime() === t0 ? "start" : "middle" }, label));
      if (hh === 0 && d.getTime() !== t0) root.append(svg("line", { class: "gridline", x1: x(d), x2: x(d), y1: pad.t, y2: pad.t + ih }));
    }
    for (const r of refs) {
      root.append(svg("line", { class: "ref", x1: pad.l, x2: width - pad.r, y1: y(r.value), y2: y(r.value) }));
      root.append(svg("text", { x: width - pad.r, y: y(r.value) - 4, "text-anchor": "end" }, `${r.label} ${num(r.value, digits)} ${unit}`));
    }
    for (const s of series) {
      let d = "";
      let area = "";
      let open = false;
      let segStart = null;
      s.points.forEach(([t, v], i) => {
        const next = s.points[i + 1]?.[0] ?? new Date(t.getTime() + 15 * 60000);
        if (v === null || v === undefined) {
          if (open && s.area) area += `L${x(t)},${y(minV)}L${segStart},${y(minV)}Z`;
          open = false;
          return;
        }
        const px = x(t);
        const py = y(v);
        if (!open) {
          d += `M${px},${py}`;
          if (s.area) area += `M${px},${y(minV)}L${px},${py}`;
          segStart = px;
          open = true;
        } else {
          d += `V${py}`;
          if (s.area) area += `V${py}`;
        }
        if (s.step) {
          d += `H${x(next)}`;
          if (s.area) area += `H${x(next)}`;
        } else {
          d += `L${x(next)},${py}`;
        }
        if (open && i === s.points.length - 1 && s.area) area += `V${y(minV)}H${segStart}Z`;
      });
      if (s.area && area) root.append(svg("path", { d: area, fill: s.color, opacity: 0.1 }));
      root.append(svg("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    }
    if (now && now >= start && now <= end) {
      root.append(svg("line", { class: "ref", x1: x(now), x2: x(now), y1: pad.t, y2: pad.t + ih }));
      root.append(svg("text", { x: x(now) + 4, y: pad.t + ih - 4 }, "jetzt"));
    }
    // Hover: Fadenkreuz + Werte aller Reihen
    const cross = svg("line", { class: "cross", y1: pad.t, y2: pad.t + ih, visibility: "hidden" });
    const dots = series.map((s) => svg("circle", { r: 4, fill: s.color, stroke: "var(--gi-card)", "stroke-width": 2, visibility: "hidden" }));
    root.append(cross, ...dots);
    const tip = tooltip(box);
    const hit = svg("rect", { class: "hit", x: pad.l, y: pad.t, width: iw, height: ih });
    const valueAt = (s, t) => {
      let found = null;
      for (const [pt, v] of s.points) {
        if (pt.getTime() <= t) found = v;
        else break;
      }
      return found;
    };
    hit.addEventListener("pointermove", (e) => {
      const r = box.getBoundingClientRect();
      const px = e.clientX - r.left;
      const t = t0 + ((px - pad.l) / iw) * (t1 - t0);
      const step = 15 * 60000;
      const ts = Math.floor(t / step) * step;
      cross.setAttribute("x1", px);
      cross.setAttribute("x2", px);
      cross.setAttribute("visibility", "visible");
      const rows = [];
      series.forEach((s, i) => {
        const v = valueAt(s, ts);
        if (v === null || v === undefined) {
          dots[i].setAttribute("visibility", "hidden");
          return;
        }
        dots[i].setAttribute("cx", px);
        dots[i].setAttribute("cy", y(v));
        dots[i].setAttribute("visibility", "visible");
        rows.push({ label: s.label, color: s.color, line: true, value: `${num(v, digits)} ${unit}` });
      });
      const d = new Date(ts);
      const title = `${dayLabel(d)} ${timeLabel(d)}`;
      tip.show(px, e.clientY - r.top, title, rows.length ? rows : [{ label: "keine Daten", value: "" }]);
    });
    hit.addEventListener("pointerleave", () => {
      cross.setAttribute("visibility", "hidden");
      dots.forEach((d) => d.setAttribute("visibility", "hidden"));
      tip.hide();
    });
    root.append(hit);
    box.querySelector("svg")?.remove();
    box.prepend(root);
  }, height);
}

/** Horizontaler 100-%-Stapel mit Werten im Segment, wenn sie hineinpassen */
export function stackBar(parts, { unit = "ct", digits = 2, darkInk = [] } = {}) {
  const total = parts.reduce((s, p) => s + Math.max(0, p.value), 0) || 1;
  const box = h("div", { class: "stack" });
  for (const p of parts) {
    if (!(p.value > 0)) continue;
    const share = p.value / total;
    const label = `${num(p.value, digits)}`;
    const seg = h("div", { class: `seg${darkInk.includes(p.key) ? " dark-ink" : ""}`, style: { flex: `${share} 1 0`, background: p.color }, title: `${p.label}: ${label} ${unit}` });
    box.append(seg);
    // Beschriftung nur, wenn sie mit Abstand hineinpasst (sonst Legende/Liste)
    requestAnimationFrame(() => {
      if (seg.clientWidth > label.length * 7 + 14) seg.textContent = label;
    });
  }
  return box;
}

/** Mini-Verlauf (z. B. Tagesprofil eines Tarifs) */
export function sparkline(values, { height = 36 } = {}) {
  const vals = values.filter((v) => v !== null && v !== undefined);
  const el = svg("svg", { class: "mini", viewBox: `0 0 100 ${height}`, preserveAspectRatio: "none" });
  if (!vals.length) return el;
  const lo = Math.min(...vals) * 0.9;
  const hi = Math.max(...vals) * 1.05 || 1;
  const n = values.length;
  const x = (i) => (i / n) * 100;
  const y = (v) => height - 2 - ((v - lo) / (hi - lo || 1)) * (height - 6);
  let d = "";
  values.forEach((v, i) => {
    if (v === null || v === undefined) return;
    d += `${d ? "L" : "M"}${x(i)},${y(v)}H${x(i + 1)}`;
  });
  el.append(svg("path", { class: "a", d: `${d}V${height}H0Z` }), svg("path", { class: "l", d, "vector-effect": "non-scaling-stroke" }));
  return el;
}
