/* 圖集互動。資料由 data.js 以全域變數提供，直接開啟 index.html 也能用，不發出任何網路請求。 */
(function () {
  "use strict";
  const D = window.FE_DATA;
  const $ = (id) => document.getElementById(id);
  const SVG = "http://www.w3.org/2000/svg";
  const INK = "#1c2b36";
  const LAYERS = [
    ["streets", "只看街道"], ["dir", "主要方位"], ["h", "格內熵"],
    ["contrib", "對 I 的貢獻"], ["neff", "有效樣本量"],
  ];
  const STYLES = [["color", "顏色"], ["line", "線型"]];
  const GRIDS = [["primary", "基準"], ["grid_half_shift", "平移半格"]];
  const GRID_NAMES = { primary: "基準格線", grid_half_shift: "平移半格的格線" };
  const METRICS = [
    ["h_nats", "H"], ["h_over_ln_bins", "H 除以 ln B"], ["mi_nats", "I"], ["excess_nats", "超額差"],
  ];

  const names = Object.fromEntries(D.stations.map((s) => [s.code, s.name_zh]));
  const rowOf = new Map(D.summary.map((r) => [[r.station_code, r.side_m, r.variant_id].join("|"), r]));
  const keyOf = (code, s) => [code, s.side, s.grid].join("|");

  /* ---- 小工具 ---- */
  function el(tag, attrs, ...kids) {
    const svg = /^(svg|g|path|line|circle|rect|text|polyline|title)$/.test(tag);
    const node = svg ? document.createElementNS(SVG, tag) : document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "on") for (const [type, fn] of Object.entries(v)) node.addEventListener(type, fn);
      else if (k === "style") node.style.cssText = v;
      else node.setAttribute(k, v === true ? "" : String(v));
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined) continue;
      if (typeof kid !== "string" || tag === "option" || tag === "title") node.append(kid);
      else node.append(...symbols(kid, svg));
    }
    return node;
  }
  /* 無襯線字體裡的 I 很像 l，所以數學符號一律換成襯線斜體。 */
  function symbols(text, svg) {
    return text.split(/((?<![A-Za-z])(?:H_local|H_c|H|I)(?![A-Za-z]))/).map((part, i) => {
      if (i % 2 === 0) return part;
      const node = svg ? document.createElementNS(SVG, "tspan") : document.createElement("i");
      node.setAttribute("class", "sym");
      node.textContent = part;
      return node;
    });
  }
  const minus = (text) => text.replace(/-/g, "−");
  const f3 = (x) => (x === null || x === undefined ? "無" : minus(x.toFixed(3)));
  const full = (x) => (x === null || x === undefined ? "無" : minus(String(x)));
  const pct = (x) => (x * 100).toFixed(1) + "%";
  const count = (x) => x.toLocaleString("en-US");
  const kmText = (m) => minus(String(m / 1000)) + " km";
  const lines = (parts) => parts.join("，");

  function table(label, head, rows, extra) {
    return el("div", { class: "scroll", tabindex: 0, role: "region", "aria-label": label },
      el("table", null,
        extra && extra.caption ? el("caption", null, extra.caption) : null,
        el("thead", null, el("tr", null, head.map((h) => el("th", { scope: "col", class: /排序$/.test(h) ? "left" : null }, h)))),
        el("tbody", null, rows.map((r) => el("tr", null, r.map((c, i) => {
          const cell = c && c.text !== undefined ? c : { text: c };
          return i === 0 ? el("th", { scope: "row" }, cell.text)
            : el("td", { class: cell.cls, title: cell.title }, cell.text);
        }))))));
  }

  /* ---- 玫瑰圖：半徑代表占比，不是面積 ---- */
  const niceMax = (x) => [0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5].find((v) => v >= x) || 1;
  const peak = (shares) => Math.max(0, ...shares.filter((v) => v !== null));
  const point = (deg, r) => {
    const t = (deg * Math.PI) / 180;
    return (r * Math.sin(t)).toFixed(2) + " " + (-r * Math.cos(t)).toFixed(2);
  };
  function roseFill(k, style) {
    if (style !== "line") return { fill: D.axis_colors[k % 9] };
    const family = D.line_family[k % 9];
    if (family === "solid") return { fill: INK };
    return { fill: family === "dashed" ? "#8b9aa3" : "#ffffff", stroke: INK, "stroke-width": 1.2 };
  }
  function rose(shares, max, style, label, small) {
    const R = 100, n = D.n_bins, w = 360 / n;
    const svg = el("svg", { viewBox: "-128 -122 256 244", role: "img", "aria-label": label });
    for (const f of [0.5, 1]) {
      svg.append(el("circle", { r: R * f, fill: "none", class: "axis" }));
    }
    svg.append(el("line", { x1: 0, y1: -R, x2: 0, y2: R, class: "axis" }),
      el("line", { x1: -R, y1: 0, x2: R, y2: 0, class: "axis" }));
    for (let k = 0; k < n; k++) {
      const share = shares[k % (n / 2)];
      if (!share) continue;
      const r = (share / max) * R, a = k * w - w / 2 + 0.6, b = k * w + w / 2 - 0.6;
      svg.append(el("path", {
        d: "M0 0L" + point(a, r) + "A" + r + " " + r + " 0 0 1 " + point(b, r) + "Z",
        ...roseFill(k, style), "data-tip": k * w + "° 這一箱占 " + pct(share),
      }));
    }
    for (const [x, y, t] of [[0, -107, "北"], [114, 5, "東"], [0, 118, "南"], [-114, 5, "西"]]) {
      svg.append(el("text", { x, y, "text-anchor": "middle", "font-size": small ? 22 : 13 }, t));
    }
    for (const f of small ? [] : [0.5, 1]) {
      const at = R * f * 0.7071;
      svg.append(el("text", { x: at + 2, y: -at - 2, "font-size": 10.5, class: "soft" },
        +(max * f * 100).toFixed(1) + "%"));
    }
    return svg;
  }
  function shareTable(label, shares) {
    const w = 360 / D.n_bins;
    return el("details", { class: "numbers" }, el("summary", null, "方向分布數字表"),
      table(label, ["方位（與反向）", "兩個方向合計占比"],
        shares.map((s, k) => [k * w + "° 與 " + (k * w + 180) + "°", full(s === null ? null : 2 * s)])));
  }

  /* ---- 開場 ---- */
  function opening() {
    const box = $("opening-plates"), button = $("opening-toggle");
    const pair = D.opening.filter((s) => s.key !== "aligned");
    const max = niceMax(Math.max(...pair.map((s) => peak(s.shares))));
    const captions = { split: "左圖，每格各自整齊", mixed: "右圖，每格都混雜" };
    let on = false;
    function draw() {
      box.classList.toggle("on", on);
      button.setAttribute("aria-pressed", String(on));
      button.textContent = on ? "拿掉格線，只看整體" : "疊上四格格線";
      box.querySelectorAll("[data-axis]").forEach((n) => {
        n.setAttribute("stroke", on ? D.axis_colors[n.dataset.axis] : INK);
      });
      box.querySelectorAll("[data-local]").forEach((n) => { n.hidden = !on; });
    }
    for (const s of pair) {
      const svg = el("svg", { viewBox: "0 0 2 2", class: "streets", role: "img",
        "aria-label": "合成示意：" + s.title + "，四格各 24 段等長街道" });
      for (const [, axis, x1, y1, x2, y2] of s.segments) {
        svg.append(el("line", { x1, y1: 2 - y1, x2, y2: 2 - y2, "data-axis": axis,
          "stroke-width": 0.024, "stroke-linecap": "round" }));
      }
      svg.append(el("line", { x1: 1, y1: 0, x2: 1, y2: 2, class: "gridline" }),
        el("line", { x1: 0, y1: 1, x2: 2, y2: 1, class: "gridline" }));
      s.h_cell.forEach((h, c) => svg.append(el("text", {
        x: (c % 2) + 0.03, y: 2 - Math.floor(c / 2) - 0.03, "font-size": 0.075, class: "cell-text",
      }, "格內 H " + h.toFixed(3))));
      box.append(el("figure", { class: "plate" }, svg, el("figcaption", null,
        rose(s.shares, max, "color", s.title + "的整體方向分布，八個方向各占 12.5%", true),
        el("div", null, el("b", null, captions[s.key] + "（合成示意）"),
          "八個方向各占 12.5%", el("br"), "整體 H " + s.h.toFixed(3), el("span", { "data-local": "" }, el("br"),
            "格內平均 " + s.h_local.toFixed(3), el("br"), "互資訊 I " + s.mi.toFixed(3))))));
    }
    button.addEventListener("click", () => { on = !on; draw(); });
    draw();
  }

  /* ---- 設定與網址 ---- */
  const DEFAULT = { a: D.default_pair[0], b: D.default_pair[1], side: D.primary_side,
    grid: "primary", layer: "streets", style: "color", ca: null, cb: null };
  let state = null, token = 0, metric = "h_nats", exact = false;

  function normalize(raw) {
    const s = { ...DEFAULT, ...raw };
    const pick = (value, list, fallback) => (list.includes(value) ? value : fallback);
    const codes = D.stations.map((x) => x.code);
    s.a = pick(s.a, codes, DEFAULT.a);
    s.b = pick(s.b, codes, DEFAULT.b);
    if (s.a === s.b && codes.length > 1) s.b = codes.find((c) => c !== s.a);
    s.side = pick(Number(s.side), D.sides, DEFAULT.side);
    s.grid = pick(s.grid, GRIDS.map((g) => g[0]), "primary");
    if (!D.settings[keyOf(s.a, s)]) s.grid = "primary";
    s.layer = pick(s.layer, LAYERS.map((l) => l[0]), "streets");
    s.style = pick(s.style, STYLES.map((l) => l[0]), "color");
    const cells = D.settings[keyOf(s.a, s)].cells.length;
    for (const k of ["ca", "cb"]) {
      const v = s[k] === null || s[k] === "" ? NaN : Number(s[k]);
      s[k] = Number.isInteger(v) && v >= 0 && v < cells ? v : null;
    }
    return s;
  }
  const readHash = () => Object.fromEntries(new URLSearchParams(location.hash.slice(1)));
  function writeHash(s) {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(s)) if (v !== null) q.set(k, v);
    const hash = "#" + q;
    if (location.hash !== hash) history.replaceState(null, "", hash);
  }

  function segment(box, name, items, onPick) {
    box.replaceChildren(...items.map(([value, text]) => el("label", null,
      el("input", { type: "radio", name, value, on: { change: () => onPick(value) } }),
      el("span", null, text))));
  }
  function buildControls() {
    for (const k of ["a", "b"]) {
      $("sel-" + k).append(...D.stations.map((s) => el("option", { value: s.code }, s.name_zh)));
      $("sel-" + k).addEventListener("change", (e) => {
        const other = k === "a" ? "b" : "a", next = { ...state, [k]: e.target.value, ca: null, cb: null };
        if (next[k] === state[other]) next[other] = state[k];
        apply(next);
      });
    }
    $("swap").addEventListener("click", () =>
      apply({ ...state, a: state.b, b: state.a, ca: state.cb, cb: state.ca }));
    $("controls").addEventListener("submit", (e) => e.preventDefault());
    const reset = { ca: null, cb: null };
    segment($("seg-side"), "side", D.sides.map((s) => [String(s), kmText(s)]),
      (v) => apply({ ...state, ...reset, side: Number(v), grid: "primary" }));
    segment($("seg-grid"), "grid", GRIDS, (v) => apply({ ...state, ...reset, grid: v }));
    segment($("seg-layer"), "layer", LAYERS, (v) => apply({ ...state, layer: v }));
    segment($("seg-style"), "style", STYLES, (v) => apply({ ...state, style: v }));
    segment($("seg-metric"), "metric", METRICS, (v) => { metric = v; drawVariants(); });
  }
  function syncControls(s) {
    $("sel-a").value = s.a;
    $("sel-b").value = s.b;
    for (const k of ["side", "grid", "layer", "style"]) {
      document.querySelectorAll("input[name=" + k + "]").forEach((i) => {
        i.checked = i.value === String(s[k]);
        if (k === "grid") i.disabled = !D.settings[[s.a, s.side, i.value].join("|")];
      });
    }
  }

  /* ---- 地圖與格子 ---- */
  const LAYER = {
    dir: { get: (c) => (c.dominant_bin === null ? null : 2 * c.shares[c.dominant_bin]),
      text: (c) => [c.dominant_bin * (360 / D.n_bins) + "°", Math.round(200 * c.shares[c.dominant_bin]) + "%"],
      legend: "格內占比最高的方位，與它占該格路長的比例", fmt: (v) => Math.round(v * 100) + "%" },
    h: { get: (c) => c.h_cell, text: (c) => [f3(c.h_cell)], legend: "格內方向熵 H_c（nat）", fmt: f3 },
    contrib: { get: (c) => c.contribution, text: (c) => [f3(c.contribution)],
      legend: "各格對 I 的貢獻（nat），加總等於 I", fmt: f3 },
    neff: { get: (c) => c.n_eff, text: (c) => [c.n_eff.toFixed(1)],
      legend: "有效樣本量，低於 " + D.sparse_n_eff + " 加斜線", fmt: (v) => v.toFixed(1) },
  };
  function layerRange(s) {
    if (s.layer === "streets") return null;
    const values = [s.a, s.b].flatMap((c) => D.settings[keyOf(c, s)].cells)
      .filter((c) => c.n_edges > 0).map(LAYER[s.layer].get);
    return [Math.min(...values), Math.max(...values)];
  }
  const tint = (t) => "rgba(11, 95, 165, " + (0.06 + 0.5 * t).toFixed(3) + ")";
  const span = (a, b) => minus(String(a / 1000)) + " 到 " + minus(String(b / 1000)) + " km";
  const cellName = (c) => "東西 " + span(c.bounds[0], c.bounds[2]) + "，南北 " + span(c.bounds[1], c.bounds[3]);

  function cellLabel(c) {
    if (!c.n_edges) return cellName(c) + "，無有效路段";
    return lines([cellName(c), c.n_edges + " 段", "格內熵 " + f3(c.h_cell), "貢獻 " + f3(c.contribution),
      "有效樣本量 " + c.n_eff.toFixed(1)].concat(c.sparse ? ["路段偏少"] : []));
  }
  function drawCells(side, s, range) {
    const setting = D.settings[keyOf(s[side], s)], pick = "c" + side, n = setting.n_side;
    const half = s.side / 2, start = s[pick] === null ? 0 : s[pick];
    const box = el("div", { class: "cells", role: "group",
      "aria-label": names[s[side]] + "的格子，用方向鍵移動，按 Enter 選取" });
    setting.cells.forEach((c, i) => {
      const [x0, y0, x1, y1] = c.bounds, unit = 100 / s.side;
      const button = el("button", { type: "button", tabindex: i === start ? 0 : -1, "data-cell": i,
        "aria-pressed": String(s[pick] === i), "aria-label": cellLabel(c),
        class: (c.sparse ? "sparse" : "") + (c.n_edges ? "" : " empty"),
        style: "left:" + (x0 + half) * unit + "%;top:" + (half - y1) * unit + "%;width:" +
          (x1 - x0) * unit + "%;height:" + (y1 - y0) * unit + "%" });
      if (range) {
        if (!c.n_edges) button.append("無有效路段");
        else {
          const L = LAYER[s.layer], [main, sub] = L.text(c);
          const t = range[1] > range[0] ? (L.get(c) - range[0]) / (range[1] - range[0]) : 0.5;
          button.style.setProperty("--fill", tint(t));
          button.append(main);
          if (sub) button.append(el("small", null, sub));
          if (c.sparse) button.append(el("small", null, "路段偏少"));
        }
      }
      box.append(button);
    });
    box.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (b) selectCell(side, Number(b.dataset.cell));
    });
    box.addEventListener("keydown", (e) => {
      const step = { ArrowUp: n, ArrowDown: -n, ArrowLeft: -1, ArrowRight: 1 }[e.key];
      const at = Number(e.target.dataset.cell);
      if (!step || Number.isNaN(at)) return;
      e.preventDefault();
      const col = at % n, next = at + step;
      if (next < 0 || next >= n * n) return;
      if (Math.abs(step) === 1 && Math.floor(next / n) !== Math.floor(at / n)) return;
      if (col !== next % n && Math.abs(step) !== 1) return;
      const target = box.querySelector('[data-cell="' + next + '"]');
      e.target.tabIndex = -1;
      target.tabIndex = 0;
      target.focus();
    });
    return box;
  }
  function selectCell(side, i) {
    const k = "c" + side;
    state = { ...state, [k]: state[k] === i ? null : i };
    writeHash(state);
    const root = document.querySelector('.station[data-side="' + side + '"]');
    root.querySelectorAll("[data-cell]").forEach((b) =>
      b.setAttribute("aria-pressed", String(Number(b.dataset.cell) === state[k])));
    drawCellRoses();
  }
  function drawCellRoses() {
    const picked = ["a", "b"].map((k) =>
      state["c" + k] === null ? null : D.settings[keyOf(state[k], state)].cells[state["c" + k]]);
    const max = niceMax(Math.max(0.05, ...picked.map((c) => (c && c.n_edges ? peak(c.shares) : 0))));
    ["a", "b"].forEach((k, i) => {
      const box = document.querySelector('.station[data-side="' + k + '"] .cell-rose');
      const c = picked[i];
      if (!c) {
        box.replaceChildren(el("h4", null, "單一格子"), el("p", { class: "hint" }, "點地圖上的格子，或用方向鍵選取。"));
      } else if (!c.n_edges) {
        box.replaceChildren(el("h4", null, "選取的格子"), el("p", null, cellName(c)), el("p", null, "無有效路段，沒有熵可算。"));
      } else {
        const fact = (t, d) => [el("dt", null, t), el("dd", null, d)];
        box.replaceChildren(el("h4", null, "選取的格子"),
          rose(c.shares, max, state.style, names[state[k]] + "選取格的方向分布"),
          el("p", null, cellName(c)),
          el("dl", { class: "facts" }, fact("路段", count(c.n_edges)), fact("路長", (c.road_m / 1000).toFixed(3) + " km"),
            fact("占全區權重", pct(c.mass_share)), fact("有效樣本量", c.n_eff.toFixed(1) + (c.sparse ? "，路段偏少" : "")),
            fact("格內熵", f3(c.h_cell)), fact("貢獻", f3(c.contribution))),
          shareTable(names[state[k]] + "選取格方向分布", c.shares));
      }
    });
  }
  function warnings(code, s, row) {
    const out = [];
    if (row.status === "low_support") out.push("有效路段少於 100 段，數值支持度低。");
    if (row.sparse_cells) out.push(row.sparse_cells + " 格路段偏少（有效樣本量低於 " + D.sparse_n_eff + "）。");
    if (s.side === D.primary_side && D.boundary_sensitive.includes(code)) {
      out.push(el("span", null, "邊界敏感：放大取料範圍後 H 會改變，見", el("a", { href: "methods.html" }, "方法與限制"), "。"));
    }
    return el("ul", { class: "warnings", hidden: !out.length }, out.map((t) => el("li", null, t)));
  }
  function drawStation(side, s, image, range, max) {
    const code = s[side], row = rowOf.get(keyOf(code, s)), setting = D.settings[keyOf(code, s)];
    const map = el("div", { class: "map" + (range ? " faded" : "") + (setting.n_side > 4 ? " many" : "") }, image);
    map.append(drawCells(side, s, range));
    return el("article", { class: "station is-" + side, "data-side": side, "data-code": code },
      el("h3", null, names[code]), map,
      el("p", { class: "credit" }, D.real ? el("a", { href: "https://www.openstreetmap.org/copyright" }, "© OpenStreetMap contributors") : "合成路網",
        "，圓點是車站，上方為投影座標的北方。"),
      warnings(code, s, row),
      el("div", { class: "roses" },
        el("div", null, el("h4", null, "整個範圍"),
          rose(setting.shares, max, s.style, names[code] + "整個範圍的方向分布"),
          el("p", null, "半徑代表占路長的百分比，兩站外圈同為 " + +(max * 100).toFixed(1) + "%。"),
          shareTable(names[code] + "整體方向分布", setting.shares)),
        el("div", { class: "cell-rose" })));
  }
  function drawKey(s, range) {
    const box = $("key");
    if (range) {
      const L = LAYER[s.layer];
      box.replaceChildren(el("span", null, L.legend), el("span", null, L.fmt(range[0]),
        el("i", { style: "width:7rem;height:.8rem;background:linear-gradient(90deg," + tint(0) + "," + tint(1) + ")" }), L.fmt(range[1])));
    } else if (s.style === "color") {
      box.replaceChildren(el("span", null, "街道方位"), ...D.axis_colors.map((c, k) =>
        el("span", null, el("i", { style: "background:" + c }), k * 10 + "°/" + (k * 10 + 90) + "°")));
    } else {
      const item = (dash, text) => el("span", null, el("svg", { viewBox: "0 0 40 8", "aria-hidden": "true" },
        el("line", { x1: 0, y1: 4, x2: 40, y2: 4, stroke: INK, "stroke-width": 2.5, "stroke-dasharray": dash })), text);
      box.replaceChildren(el("span", null, "街道方位（除以 90° 的餘數）"), item(null, "−15° 到 15°"),
        item("9 4", "15° 到 45°"), item("2.5 3", "45° 到 75°"));
    }
  }
  const gap = (d) => "差 " + f3(Math.abs(d)) + " nat" + (Math.abs(d) < D.small_gap ? "，差距小" : "");
  const higher = (d, s) => names[d > 0 ? s.a : s.b];
  function compareTexts(s, A, B) {
    const dH = A.h_nats - B.h_nats, dI = A.mi_nats - B.mi_nats;
    const rest = dH * dI > 0 ? "I 也較高" : higher(dI, s) + "的 I 較高";
    return "在 " + kmText(s.side) + " 範圍，" + higher(dH, s) + "的整體方向熵 H 較高（" + gap(dH) + "），" + rest + "（" + gap(dI) + "）。";
  }
  function pairTable(s, A, B) {
    const fields = [["路段數", "n_edges"], ["整段路長（km）", "length_km"], ["整體方向熵 H", "h_nats"],
      ["格內平均熵 H_local", "local_h_nats"], ["互資訊 I", "mi_nats"], ["有路段的格數", "nonempty_cells"], ["路段偏少的格數", "sparse_cells"]];
    return el("details", { class: "numbers" }, el("summary", null, "兩站完整數字（未捨入）"),
      table("兩站完整數字", ["項目", names[s.a], names[s.b], "甲減乙"],
        fields.map(([t, k]) => [t, full(A[k]), full(B[k]), full(A[k] - B[k])]),
        { caption: "單位 nat。總長是入選路段的整段長度，可能含少量界外部分。" }));
  }

  /* ---- 重排 ---- */
  function drawNull(s, A, B, width) {
    const setting = kmText(s.side) + "、" + GRID_NAMES[s.grid];
    if (A.null_mean === null || B.null_mean === null) {
      return [el("p", { class: "verdict", "data-null": "none" }, "此設定未做重排（" + setting + "）。只有 " + kmText(D.primary_side) + " 的兩種格線有重排對照。")];
    }
    const max = Math.ceil(Math.max(A.mi_nats, B.mi_nats) * 11) / 10;
    const narrow = width < 560, left = narrow ? 16 : 84, right = 24, rowH = narrow ? 96 : 84;
    const x = (v) => left + (v / max) * (width - left - right);
    const svg = el("svg", { class: "chart", viewBox: "0 0 " + width + " " + (2 * rowH + 58), role: "img",
      "aria-label": "實際 I 與重排區間，數字見下方表格" });
    const ticks = max > 0.6 ? 0.2 : 0.1;
    for (let t = 0; t <= max + 1e-9; t += ticks) {
      svg.append(el("line", { x1: x(t), x2: x(t), y1: 8, y2: 2 * rowH + 10, class: "axis" }),
        el("text", { x: x(t), y: 2 * rowH + 28, "text-anchor": "middle", "font-size": 12, class: "soft" }, t.toFixed(1)));
    }
    svg.append(el("text", { x: width - right, y: 2 * rowH + 47, "text-anchor": "end", "font-size": 12, class: "soft" }, "I（nat）"));
    [[s.a, A, "var(--a)"], [s.b, B, "var(--b)"]].forEach(([code, r, tone], i) => {
      const y = i * rowH + (narrow ? 58 : 46);
      svg.append(
        el("text", { x: narrow ? left : 12, y: narrow ? y - 30 : y + 5, "font-size": 16, "font-weight": 700 }, names[code]),
        el("line", { x1: x(r.null_mean), x2: x(r.mi_nats), y1: y, y2: y, stroke: INK, "stroke-width": 1.5 }),
        el("rect", { x: x(r.null_q025), y: y - 9, width: Math.max(2, x(r.null_q975) - x(r.null_q025)), height: 18, fill: "#8b9aa3",
          "data-tip": "重排 2.5% 到 97.5%：" + f3(r.null_q025) + " 到 " + f3(r.null_q975) }),
        el("line", { x1: x(r.null_mean), x2: x(r.null_mean), y1: y - 13, y2: y + 13, stroke: INK, "stroke-width": 2.5 }),
        el("circle", { cx: x(r.mi_nats), cy: y, r: 7, style: "fill:" + tone, stroke: "#fff", "stroke-width": 2, "data-tip": "實際 I " + f3(r.mi_nats) }),
        el("text", { x: x(r.null_mean), y: y + 29, "text-anchor": "middle", "font-size": 12.5 }, "重排平均 " + f3(r.null_mean)),
        el("text", { x: x(r.mi_nats), y: y + 29, "text-anchor": "end", "font-size": 12.5 }, "實際 I " + f3(r.mi_nats)),
        el("text", { x: (x(r.null_mean) + x(r.mi_nats)) / 2, y: y - 8, "text-anchor": "middle", "font-size": 12.5 }, "超額差 " + f3(r.excess_nats)));
    });
    const dI = A.mi_nats - B.mi_nats, dE = A.excess_nats - B.excess_nats;
    let text = "只看 I，" + higher(dI, s) + "較高。";
    if (dI * dE < 0) {
      text += "扣掉重排平均之後，換成" + higher(dE, s) + "較高。";
      const lower = dI > 0 ? A : B, other = dI > 0 ? B : A;
      if (lower.n_edges < other.n_edges && lower.null_mean > other.null_mean) {
        text += higher(dI, s) + "的路段較少（" + count(lower.n_edges) + " 對 " + count(other.n_edges) + "），隨機配置下的 I 本來就比較大。";
      }
      text += "這說明排序和比較基準有關，沒有哪一個是唯一正確的排名。";
    } else text += "扣掉重排平均之後，仍是" + higher(dE, s) + "較高。換個設定不一定還成立，見下一節。";
    const extra = [[s.a, A], [s.b, B]].filter(([, r]) => r.sparse_cells)
      .map(([c, r]) => names[c] + "有 " + r.sparse_cells + " 格路段偏少");
    return [svg, el("p", { class: "verdict", "data-null": "shown" }, text),
      extra.length ? el("ul", { class: "warnings" }, el("li", null, extra.join("，") + "，這些格子的數值容易受少數長路段影響。")) : null,
      el("details", { class: "numbers" }, el("summary", null, "重排數字（未捨入）"),
        table("重排數字", ["項目", names[s.a], names[s.b]],
          [["實際 I", "mi_nats"], ["重排平均", "null_mean"], ["2.5% 分位", "null_q025"], ["97.5% 分位", "null_q975"], ["超額差", "excess_nats"]]
            .map(([t, k]) => [t, full(A[k]), full(B[k])]), { caption: setting + "，" + D.permutations + " 次重排，單位 nat。" }))];
  }

  /* ---- 紀錄 ---- */
  function drawScale(s, width) {
    const series = D.stations.map((st) => ({ code: st.code,
      v: D.sides.map((side) => rowOf.get([st.code, side, "primary"].join("|")).h_nats) })).filter((r) => r.v.every((v) => v !== null));
    const all = series.flatMap((r) => r.v), lo = Math.floor(Math.min(...all) * 10 - 0.5) / 10, hi = Math.ceil(Math.max(...all) * 10 + 0.5) / 10;
    const W = Math.min(width, 820), H = 400, left = 46, right = 64, top = 18, bottom = 62;
    const x = (i) => left + (i / (D.sides.length - 1)) * (W - left - right);
    const y = (v) => top + ((hi - v) / (hi - lo)) * (H - top - bottom);
    const svg = el("svg", { class: "chart", viewBox: "0 0 " + W + " " + H, style: "max-width:" + W + "px", role: "img", "aria-label": "各站 H 隨範圍邊長變化，數字見下方表格" });
    const step = hi - lo > 0.8 ? 0.2 : 0.1;
    for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) {
      svg.append(el("line", { x1: left, x2: W - right, y1: y(t), y2: y(t), class: "axis" }),
        el("text", { x: left - 8, y: y(t) + 4, "text-anchor": "end", "font-size": 12, class: "soft" }, t.toFixed(1)));
    }
    D.sides.forEach((side, i) => svg.append(el("text", { x: x(i), y: H - 38, "text-anchor": "middle", "font-size": 13 }, kmText(side))));
    svg.append(el("text", { x: left, y: H - 14, "font-size": 12, class: "soft" }, "縱軸 H（nat），不從零開始"));
    const rank = (c) => (c === s.a || c === s.b ? 1 : 0);
    series.sort((p, q) => rank(p.code) - rank(q.code));
    for (const r of series) {
      const look = r.code === s.a ? ["var(--a)", 3, null] : r.code === s.b ? ["var(--b)", 3, "9 5"] : ["#8b9aa3", 1.5, null];
      svg.append(el("polyline", { points: r.v.map((v, i) => x(i) + "," + y(v)).join(" "), fill: "none",
        style: "stroke:" + look[0], "stroke-width": look[1], "stroke-dasharray": look[2] }));
      r.v.forEach((v, i) => svg.append(el("circle", { cx: x(i), cy: y(v), r: rank(r.code) ? 5 : 3.5, style: "fill:" + look[0],
        stroke: "#fff", "stroke-width": 1.5, "data-tip": names[r.code] + " " + kmText(D.sides[i]) + "，H " + f3(v) })));
    }
    const ends = series.map((r) => ({ code: r.code, y: y(r.v[r.v.length - 1]) })).sort((p, q) => p.y - q.y);
    for (let i = 1; i < ends.length; i++) ends[i].y = Math.max(ends[i].y, ends[i - 1].y + 16);
    for (const e of ends) svg.append(el("text", { x: W - right + 10, y: e.y + 5, "font-size": 14, "font-weight": rank(e.code) ? 700 : 400 }, names[e.code]));
    return [svg, el("details", { class: "numbers" }, el("summary", null, "各範圍 H 的數字（未捨入）"),
      table("各範圍 H", ["站區", ...D.sides.map(kmText)], D.stations.map((st) =>
        [st.name_zh, ...D.sides.map((side) => full(rowOf.get([st.code, side, "primary"].join("|")).h_nats))])))];
  }
  function drawFlips(s) {
    if (!D.comparisons.length || s.a === s.b) return [el("p", null, "這一份只有一個站區，無法比較。")];
    const sign = s.a < s.b ? 1 : -1, [lo, hi] = [s.a, s.b].sort();
    const mine = D.comparisons.filter((c) => c.station_a === lo && c.station_b === hi);
    const find = (m, v) => mine.find((c) => c.metric === m && c.variant_id === v.id && c.side_m === v.side);
    const others = D.variants.filter((v) => !(v.id === "primary" && v.side === D.primary_side));
    const cell = (c) => {
      if (!c) return [{ text: "未重排" }, { text: "" }];
      const word = (c.ordering_flip ? "翻轉" : "不變") + (c.small_gap ? "，差距小" : "");
      return [{ text: f3(sign * c.delta_variant), title: full(sign * c.delta_variant) }, { text: word, cls: c.ordering_flip ? "left flip" : "left" }];
    };
    const base = ["h", "mi", "excess"].map((m) => {
      const any = mine.find((c) => c.metric === m);
      return any ? sign * any.delta_baseline : null;
    });
    const flips = (m) => others.filter((v) => { const c = find(m, v); return c && c.ordering_flip; }).length;
    const rows = [["基準，4 km".replace("4 km", kmText(D.primary_side)), ...base.flatMap((d) => [{ text: f3(d), title: full(d) }, ""])]];
    for (const v of others) rows.push([v.label, ...["h", "mi", "excess"].flatMap((m) => cell(find(m, v)))]);
    return [el("p", null, names[s.a] + "和" + names[s.b] + "在 " + others.length + " 種變化中，H 的排序翻轉 " + flips("h") + " 次，I 的排序翻轉 " + flips("mi") + " 次。"),
      table("兩站排序", ["設定", "H 差", "H 排序", "I 差", "I 排序", "超額差之差", "超額差排序"], rows,
        { caption: "差值都是" + names[s.a] + "減" + names[s.b] + "，單位 nat。" })];
  }
  function drawVariants() {
    document.querySelectorAll("input[name=metric]").forEach((i) => { i.checked = i.value === metric; });
    const show = exact ? full : f3;
    const toggle = el("label", { class: "hint" }, el("input", { type: "checkbox", checked: exact,
      on: { change: (e) => { exact = e.target.checked; drawVariants(); $("variants").querySelector("input").focus(); } } }), " 顯示未捨入的數值");
    const rows = D.variants.map((v) => [v.label, ...D.stations.map((st) => {
      const x = rowOf.get([st.code, v.side, v.id].join("|"))[metric];
      return x === null ? { text: metric === "excess_nats" ? "未重排" : "無" } : { text: show(x), title: full(x) };
    })]);
    $("variants").replaceChildren(toggle, table("各設定數值", ["設定", ...D.stations.map((x) => x.name_zh)], rows,
      { caption: "除「H 除以 ln B」沒有單位外，其餘為 nat。未標明範圍的設定都是 " + kmText(D.primary_side) + "。" }));
  }

  /* ---- 更新流程：先清空，最新設定全部備妥後一次換上 ---- */
  const ZONES = ["results", "null", "scale", "flips"];
  async function loadImage(code, s) {
    const [w, h] = D.map_px;
    const image = el("img", { src: "maps/" + code + "-" + s.side + "-" + s.style + ".png", width: w, height: h,
      alt: names[code] + "車站周邊 " + kmText(s.side) + " 的街道，依方位" + (s.style === "color" ? "上色" : "換線型") });
    await image.decode();
    return image;
  }
  async function apply(raw) {
    const s = normalize(raw), mine = ++token;
    state = s;
    syncControls(s);
    writeHash(s);
    $("status").textContent = "正在更新…";
    for (const z of ZONES) {
      const zone = $(z);
      zone.style.minHeight = zone.offsetHeight + "px";
      zone.setAttribute("aria-busy", "true");
      zone.replaceChildren();
    }
    $("key").replaceChildren();
    let images = null;
    try {
      images = await Promise.all([loadImage(s.a, s), loadImage(s.b, s)]);
    } catch (err) {
      if (mine !== token) return;
    }
    if (mine !== token) return;
    const A = rowOf.get(keyOf(s.a, s)), B = rowOf.get(keyOf(s.b, s));
    const ready = {};
    if (images) {
      const range = layerRange(s);
      const max = niceMax(Math.max(...[s.a, s.b].map((c) => peak(D.settings[keyOf(c, s)].shares))));
      ready.results = [el("div", { class: "two" }, drawStation("a", s, images[0], range, max), drawStation("b", s, images[1], range, max)),
        el("p", { class: "verdict" }, compareTexts(s, A, B)), pairTable(s, A, B)];
      drawKey(s, range);
    } else {
      ready.results = [el("p", { class: "banner" }, "底圖讀取失敗。請確認 maps 資料夾和 index.html 在同一個位置，再重新整理。")];
    }
    ready.null = drawNull(s, A, B, $("null").clientWidth);
    ready.scale = drawScale(s, $("scale").clientWidth);
    ready.flips = drawFlips(s);
    for (const z of ZONES) {
      const zone = $(z);
      zone.replaceChildren(...ready[z].filter(Boolean));
      zone.style.minHeight = "";
      zone.removeAttribute("aria-busy");
      zone.dataset.setting = [s.a, s.b, s.side, s.grid].join("|");
    }
    if (images) drawCellRoses();
    $("status").textContent = "已顯示" + names[s.a] + "與" + names[s.b] + "，" + kmText(s.side) + "，" +
      GRID_NAMES[s.grid] + "。" + (s.side === D.primary_side ? "" : "半格平移只在 " + kmText(D.primary_side) + " 計算。");
  }

  function tooltips() {
    const tip = $("tip");
    document.addEventListener("pointermove", (e) => {
      const target = e.target.closest ? e.target.closest("[data-tip]") : null;
      tip.hidden = !target;
      if (!target) return;
      tip.textContent = target.dataset.tip;
      const box = tip.getBoundingClientRect();
      tip.style.left = Math.min(e.clientX + 14, innerWidth - box.width - 8) + "px";
      tip.style.top = Math.max(8, e.clientY - box.height - 10) + "px";
    });
  }

  opening();
  buildControls();
  drawVariants();
  tooltips();
  apply(readHash());
  addEventListener("hashchange", () => apply(readHash()));
  let timer = 0, lastWidth = innerWidth;
  addEventListener("resize", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (innerWidth !== lastWidth) { lastWidth = innerWidth; apply(state); }
    }, 200);
  });
})();
