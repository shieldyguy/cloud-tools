// pcb coupling: the page's behaviour. One state (view, path a, path b, picture frequency); every control
// sets it and draw() shows it. The maps are greyscale PNGs (log |K| per amp) tinted here.
(function () {
  const D = JSON.parse(document.getElementById('data').textContent);
  const n = D.paths.length, F = D.freqs, NL = D.layers.length;
  const A = [232, 89, 12], B = [28, 100, 200], S = [160, 30, 140];
  const FAM = [[232, 89, 12], [28, 100, 200], [22, 140, 95], [130, 60, 190], [190, 150, 20], [110, 110, 105]];      // a hue per family
  const off = new Set();
  const st = { view: 'pair', a: 0, b: 1, pf: D.pic[0], mf: 0, rf: 0, xf: F.length - 1, lf: 0, focus: '', cp: 0, meant: false };
  const $ = (id) => document.getElementById(id);
  const svgs = [...document.querySelectorAll('svg.board')];

  function eng(v, u) {
    const a = Math.abs(v);
    if (!isFinite(a) || a === 0) return '0 ' + u;
    const t = [[1e9, 'G'], [1e6, 'M'], [1e3, 'k'], [1, ''], [1e-3, 'm'], [1e-6, 'µ'], [1e-9, 'n'], [1e-12, 'p']];
    for (const [p, s] of t) if (a >= p) return (v / p).toPrecision(3) + ' ' + s + u;
    return v.toExponential(1) + ' ' + u;
  }
  const fq = (f) => eng(f, 'Hz');
  const mag = (c) => Math.hypot(c[0], c[1]);
  const z = (fi, i, j) => [(D.zr[fi][i * n + j] + D.zr[fi][j * n + i]) / 2, (D.zi[fi][i * n + j] + D.zi[fi][j * n + i]) / 2];
  // what of a pair's impedance is a supply's source impedance, not copper (zero when no source has one)
  const zs = (fi, i, j) => D.sr ? [(D.sr[fi][i * n + j] + D.sr[fi][j * n + i]) / 2, (D.si[fi][i * n + j] + D.si[fi][j * n + i]) / 2] : [0, 0];
  const zc = (fi, i, j) => { const a = z(fi, i, j), b = zs(fi, i, j); return [a[0] - b[0], a[1] - b[1]]; };
  const kindOf = (fi, i, j) => { const a = z(fi, i, j), b = zs(fi, i, j), c = zc(fi, i, j); return mag(b) > 0.5 * mag(a) ? 'source' : (Math.abs(c[0]) >= Math.abs(c[1]) ? 'resistive' : 'magnetic'); };
  const KIND = { resistive: 'through copper they share', magnetic: 'magnetically, side by side', source: 'through the supply\'s source impedance, not copper' };
  const ix = (id) => D.paths.findIndex((p) => p.id === id);
  const nearPic = (f) => D.pic.reduce((p, c) => Math.abs(Math.log(F[c] / f)) < Math.abs(Math.log(F[p] / f)) ? c : p, D.pic[0]);
  const esc = (t) => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;');
  const db = (v) => 20 * Math.log10(Math.max(v, 1e-30));

  // ---- the maps
  const cache = {};
  function gray(key, src) {
    if (cache[key]) return cache[key];
    return cache[key] = new Promise((res) => {
      const im = new Image();
      im.onload = () => {
        const c = document.createElement('canvas'); c.width = im.width; c.height = im.height;
        const x = c.getContext('2d'); x.drawImage(im, 0, 0);
        const d = x.getImageData(0, 0, c.width, c.height).data, g = new Uint8Array(c.width * c.height);
        for (let k = 0; k < g.length; k++) g[k] = d[4 * k];
        res({ w: c.width, h: c.height, g });
      };
      im.src = 'data:image/png;base64,' + src;
    });
  }
  function ramp(t, c) {            // one path: pale at the floor, its colour at the middle, near black at full
    const u = t < 0.6 ? t / 0.6 : 1, k = t < 0.6 ? 0 : (t - 0.6) / 0.4;
    return [255 + (c[0] - 255) * u, 255 + (c[1] - 255) * u, 255 + (c[2] - 255) * u].map((v) => v * (1 - 0.72 * k));
  }
  async function overlayAll(li) {
    const gs = [];
    for (let k = 0; k < D.groups.length; k++) if (!off.has(k)) gs.push([await gray('g' + st.pf + ':' + k + ':' + li, D.gimg[st.pf + ':' + k + ':' + li]), FAM[k % FAM.length]]);
    if (!gs.length) return '';
    const w = gs[0][0].w, h = gs[0][0].h, c = document.createElement('canvas'); c.width = w; c.height = h;
    const x = c.getContext('2d'), im = x.createImageData(w, h), o = im.data;
    for (let k = 0; k < w * h; k++) {
      let r = 255, g = 255, b = 255, mx = 0;
      for (const [gm, col] of gs) {
        const a = 0.8 * Math.pow(gm.g[k] / 255, 2.6);      // many circuits summed: a gentler curve than one path's, so the wash stays light
        if (a <= 0) continue;
        const p = ramp(a, col); r = r * p[0] / 255; g = g * p[1] / 255; b = b * p[2] / 255; if (a > mx) mx = a;
      }
      if (mx <= 0) continue;
      o[4 * k] = r; o[4 * k + 1] = g; o[4 * k + 2] = b; o[4 * k + 3] = 255 * Math.min(1, 6 * mx);
    }
    x.putImageData(im, 0, 0);
    return c.toDataURL();
  }
  const CAPC = [12, 140, 150];
  async function overlayCap(li) {
    const gm = await gray('c' + st.cp + ':' + li, D.cap.img[st.cp + ':' + li]);
    const c = document.createElement('canvas'); c.width = gm.w; c.height = gm.h;
    const x = c.getContext('2d'), im = x.createImageData(gm.w, gm.h), o = im.data;
    for (let k = 0; k < gm.g.length; k++) {
      const a = gm.g[k] / 255; if (a <= 0) continue;
      const p = ramp(a, CAPC); o[4 * k] = p[0]; o[4 * k + 1] = p[1]; o[4 * k + 2] = p[2]; o[4 * k + 3] = 255 * Math.min(1, 4 * a);
    }
    x.putImageData(im, 0, 0);
    return c.toDataURL();
  }
  async function overlay(li) {
    if (st.view === 'all') return overlayAll(li);
    if (st.view === 'cap') return overlayCap(li);
    let ga = null, gb = null, ca = A, cb = B;
    if (st.view === 'shared') { ga = await gray('s' + st.pf + ':' + li, D.shared[st.pf + ':' + li]); ca = S; }
    else {
      ga = await gray(st.pf + ':' + st.a + ':' + li, D.img[st.pf + ':' + st.a + ':' + li]);
      if (st.view === 'pair') gb = await gray(st.pf + ':' + st.b + ':' + li, D.img[st.pf + ':' + st.b + ':' + li]);
    }
    const c = document.createElement('canvas'); c.width = ga.w; c.height = ga.h;
    const x = c.getContext('2d'), im = x.createImageData(ga.w, ga.h), o = im.data;
    for (let k = 0; k < ga.g.length; k++) {
      const a = Math.pow(ga.g[k] / 255, 1.6), b = gb ? Math.pow(gb.g[k] / 255, 1.6) : 0;
      if (a <= 0 && b <= 0) continue;
      let r, g, bl, al;
      if (!gb) { [r, g, bl] = ramp(a, ca); al = Math.min(1, 4 * a); }
      else {
        const pa = ramp(a, ca), pb = ramp(b, cb);            // multiply the two: where both run the copper goes dark
        r = pa[0] * pb[0] / 255; g = pa[1] * pb[1] / 255; bl = pa[2] * pb[2] / 255;
        al = Math.min(1, 4 * Math.max(a, b));
      }
      o[4 * k] = r; o[4 * k + 1] = g; o[4 * k + 2] = bl; o[4 * k + 3] = 255 * al;
    }
    x.putImageData(im, 0, 0);
    return c.toDataURL();
  }

  // nothing is drawn over the picture: the caption under the boards names the paths
  function marks() { svgs.forEach((s) => { s.querySelector('.marks').innerHTML = ''; }); }

  // ---- the caption and its numbers
  function caption() {
    const f = F[st.pf], pa = D.paths[st.a], pb = D.paths[st.b];
    let h = '', t = '';
    if (st.view === 'cap') {
      const r = D.cap.pairs[st.cp];
      h = '<b>' + r.a + '</b> and <b>' + r.b + '</b> are tied by ' + r.pF.toPrecision(3) + ' pF<small>The colour is where: the charge that 1 V on one net puts on the other. ' + (r.at ? 'Most of it is on ' + r.at.layer + ' near x ' + r.at.centre_mm[0] + ', y ' + r.at.centre_mm[1] + ' mm; zoom in there. ' : '') + (r.cells_apart !== null && r.cells_apart <= 1 ? 'These two run closer than the solve\'s ' + D.cap.d + ' mm raster resolves, so the number is good to its first digit only. ' : '') + 'For scale: 1 pF passes about 6 µA per volt at 1 MHz.</small>';
    } else if (st.view === 'all') {
      h = 'Every circuit carrying its test current at once, at ' + fq(f) + '<small>Each family has its own colour; where two families run through the same copper the colours mix and darken. Tap a family in the key above to hide or show it.</small>';
    } else if (st.view === 'shared') {
      h = 'The copper that several circuits use at once, at ' + fq(f) + '<small>Every circuit on the board carrying its test current at the same time. Purple is copper where two or more of them run together: the busiest shared ground. Dark spots are the pinch points.</small>';
    } else if (st.view === 'path') {
      h = '<span class="a">' + pa.name + '</span>: where its current runs at ' + fq(f) + '<small>Out along ' + pa.net + ' from ' + D.trees[pa.tree].root + ' to ' + pa.id + ', and back through ' + D.ref + '. At low frequency the return spreads wide; at high frequency it hugs the track.</small>';
      t = '<table><tr><th>f</th><th class="num">R</th><th class="num">reactance</th><th class="num">|Z|</th><th class="num">loop area</th></tr>' + F.map((ff, fi) => {
        const c = z(fi, st.a, st.a);
        return '<tr><td>' + fq(ff) + '</td><td class="num">' + eng(c[0], 'Ω') + '</td><td class="num">' + react(c[1], ff) + '</td><td class="num">' + eng(mag(c), 'Ω') + '</td><td class="num">' + D.area[fi][st.a].toFixed(1) + ' mm²</td></tr>';
      }).join('') + '</table>';
      const nb = []; for (let j = 0; j < n; j++) if (D.paths[j].tree !== pa.tree) nb.push([mag(z(st.pf, st.a, j)), j]);
      nb.sort((p, q) => q[0] - p[0]);
      t += '<p class="note" style="margin-top:10px">Couples most, at ' + fq(f) + ', with: ' + nb.slice(0, 6).map((v) => '<a href="#" data-j="' + v[1] + '">' + D.paths[v[1]].name + '</a> ' + eng(v[0], 'Ω')).join(' · ') + '</p>';
    } else {
      const why = D.meant[Math.min(pa.tree, pb.tree) + '|' + Math.max(pa.tree, pb.tree)], sh = mag(zs(st.pf, st.a, st.b)), all = mag(z(st.pf, st.a, st.b));
      h = '<span class="a">' + pa.name + '</span> talking to <span class="b">' + pb.name + '</span> at ' + fq(f) + ': ' + eng(all, 'Ω') + '<small>Volts on blue for each amp in orange. Where orange and blue run through the same copper it goes dark. The curve shows how strongly the two couple at each frequency.' +
        (why ? ' These two are meant to run together (' + why + '), so they are kept out of the ranking.' : '') +
        (sh > 0.05 * all ? ' Of this, ' + eng(sh, 'Ω') + ' is the supply\'s source impedance, which both currents pass through; it is not copper and not magnetic coupling.' : '') + '</small>';
      t = '<table><tr><th>f</th><th class="num">|Z| per amp</th><th class="num">dB re 1 Ω</th><th class="num">shared R</th><th class="num">M (copper)</th>' + (D.sr ? '<th class="num">of which source</th>' : '') + '<th class="num">k</th><th>mostly</th></tr>' + F.map((ff, fi) => {
        const c = z(fi, st.a, st.b), cc = zc(fi, st.a, st.b), k = mag(c) / Math.sqrt(mag(z(fi, st.a, st.a)) * mag(z(fi, st.b, st.b)));
        return '<tr><td>' + fq(ff) + '</td><td class="num">' + eng(mag(c), 'Ω') + '</td><td class="num">' + db(mag(c)).toFixed(0) + '</td><td class="num">' + eng(cc[0], 'Ω') + '</td><td class="num">' + eng(cc[1] / (2 * Math.PI * ff), 'H') + '</td>' + (D.sr ? '<td class="num">' + eng(mag(zs(fi, st.a, st.b)), 'Ω') + '</td>' : '') + '<td class="num">' + k.toFixed(3) + '</td><td>' + kindOf(fi, st.a, st.b) + '</td></tr>';
      }).join('') + '</table>';
    }
    if (t) {
      const own = st.view === 'path', i = st.a, j = own ? st.a : st.b;
      const pts = F.map((ff, fi) => { const c = z(fi, i, j), cc = own ? c : zc(fi, i, j); return [ff, mag(c), Math.abs(cc[0]), Math.abs(cc[1])]; });
      t = curve(pts, own) + '<p class="note">' + (own ? 'This path\'s own impedance. Flat on the left is its copper\'s resistance; the rise on the right is its loop\'s inductance; a fall on the left is a capacitor carrying it.' : 'Volts on one per amp in the other. Flat on the left: they share copper. Rising on the right: they couple magnetically.') + '</p><details><summary>the numbers</summary>' + t + '</details>';
    }
    $('cap').innerHTML = h; $('capnum').innerHTML = t;
    $('capnum').querySelectorAll('a[data-j]').forEach((e) => { e.onclick = (ev) => { ev.preventDefault(); pick(st.a, +e.dataset.j); }; });
    const lg = (c, name) => '<span><b>' + name + '</b><i style="background:linear-gradient(90deg,#fff,rgb(' + c + ') 60%,rgb(' + c.map((v) => Math.round(v * 0.28)) + '))"></i></span>';
    const lo = (D.kfull / Math.pow(10, D.kdec)), sc = ' ' + lo.toPrecision(1) + ' to ' + D.kfull + ' A/mm per amp, log';
    if (st.view === 'cap') { $('legend').innerHTML = lg(CAPC, 'charge') + '<span>2 decades below this pair\'s densest spot</span>'; return; }
    if (st.view === 'all') {
      $('legend').innerHTML = D.groups.map((g, k) => '<button class="fam' + (off.has(k) ? ' off' : '') + '" data-k="' + k + '"><i style="background:rgb(' + FAM[k % FAM.length] + ')"></i>' + g.name + '</button>').join('');
      $('legend').querySelectorAll('button').forEach((e) => { e.onclick = () => { const k = +e.dataset.k; if (off.has(k)) off.delete(k); else off.add(k); draw(); }; });
      return;
    }
    $('legend').innerHTML = st.view === 'shared' ? lg(S, 'shared') + '<span>2 decades below the board\'s most shared copper</span>'
      : st.view === 'path' ? lg(A, 'current') + '<span>' + sc + '</span>' : lg(A, pa.id) + lg(B, pb.id) + '<span>' + sc + '</span>';
  }

  // a sweep as a curve: |Z| (black), its resistive part (grey) and its reactive part (dashed), log-log
  function curve(pts, own, unit, one) {
    unit = unit || 'Ω';
    const W = 520, H = 190, L = 58, R = 34, T = 12, B = 30;
    const lx = pts.map((p) => Math.log10(p[0])), all = pts.flatMap((p) => [p[1], p[2], p[3]]).filter((v) => v > 0);
    if (pts.length < 2 || !all.length) return '';
    let y0 = Math.floor(Math.log10(Math.min(...all))), y1 = Math.ceil(Math.log10(Math.max(...all)));
    if (y1 - y0 > 6) y0 = y1 - 6;
    const X = (v) => L + (Math.log10(v) - lx[0]) / (lx[lx.length - 1] - lx[0]) * (W - L - R), Y = (v) => T + (y1 - Math.max(Math.log10(Math.max(v, 1e-300)), y0)) / (y1 - y0) * (H - T - B);
    const line = (k, cls) => '<polyline class="' + cls + '" points="' + pts.map((p) => X(p[0]).toFixed(1) + ',' + Y(p[k]).toFixed(1)).join(' ') + '"/>';
    let g = '';
    for (let d = y0; d <= y1; d++) g += '<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(Math.pow(10, d)) + '" y2="' + Y(Math.pow(10, d)) + '"/><text class="ax" x="' + (L - 6) + '" y="' + (Y(Math.pow(10, d)) + 4) + '" text-anchor="end">' + eng(Math.pow(10, d), unit) + '</text>';
    pts.forEach((p) => { g += '<text class="ax" x="' + X(p[0]) + '" y="' + (H - 10) + '" text-anchor="middle">' + fq(p[0]) + '</text><circle class="dot" cx="' + X(p[0]) + '" cy="' + Y(p[1]) + '" r="3"/>'; });
    if (one) return '<svg class="curve" viewBox="0 0 ' + W + ' ' + H + '">' + g + line(1, 'cz') + '</svg><div class="ckey"><span><i class="kz"></i>' + one + '</span></div>';
    return '<svg class="curve" viewBox="0 0 ' + W + ' ' + H + '">' + g + line(2, 'cr') + line(3, 'cm') + line(1, 'cz') + '</svg><div class="ckey"><span><i class="kz"></i>|Z| per amp</span><span><i class="kr"></i>' + (own ? 'resistance' : 'shared copper (resistive)') + '</span><span><i class="km"></i>' + (own ? 'reactance, ωL or 1/ωC' : 'magnetic, ωM') + '</span></div>';
  }

  let tick = 0;
  async function draw() {
    const me = ++tick;
    seg('viewsel', (D.groups ? [['all', 'Everything']] : []).concat([['pair', 'Talker and listener'], ['path', 'One path'], ['shared', 'Shared copper']], D.cap ? [['cap', 'Capacitance']] : []), st.view, (v) => { st.view = v; draw(); });
    seg('fsel', D.pic.map((fi) => [fi, fq(F[fi])]), st.pf, (v) => { st.pf = +v; draw(); });
    caption(); marks(); listen(); lists(); ptab(); matrix(); pickers();
    $('fsel').hidden = st.view === 'cap';
    try { history.replaceState(null, '', '#view=' + st.view + '&f=' + st.pf + '&a=' + D.paths[st.a].id + '&b=' + D.paths[st.b].id); } catch (e) { /* a sandboxed viewer keeps its own address */ }
    const ib = st.view === 'cap' ? D.cap.ibox : D.ibox;
    for (const s of svgs) {
      const url = await overlay(+s.dataset.layer);
      if (me !== tick) return;
      const ov = s.querySelector('.ov');
      ov.setAttribute('x', ib[0]); ov.setAttribute('y', ib[1]); ov.setAttribute('width', ib[2]); ov.setAttribute('height', ib[3]);
      ov.setAttribute('href', url);
    }
  }
  // ---- choose any circuit for orange and any for blue
  function pickers() {
    const A = $('pickA'), B = $('pickB');
    if (!A.options.length) {
      const opts = D.trees.map((t, ti) => '<optgroup label="' + t.name + (t.kind === 'supply' ? ' (supply)' : '') + '">' + D.paths.map((p, i) => p.tree === ti ? '<option value="' + i + '">' + p.name + '</option>' : '').join('') + '</optgroup>').join('');
      A.innerHTML = opts; B.innerHTML = opts;
      A.onchange = () => { st.a = +A.value; if (st.view !== 'pair') st.view = 'path'; draw(); };
      B.onchange = () => { st.b = +B.value; st.view = 'pair'; draw(); };
      $('swap').onclick = () => { [st.a, st.b] = [st.b, st.a]; draw(); };
    }
    A.value = st.a; B.value = st.b;
    const one = st.view !== 'pair';
    B.style.opacity = $('pickBl').style.opacity = one ? 0.45 : 1; $('swap').hidden = one;
    document.querySelector('.pickbar').hidden = st.view === 'shared' || st.view === 'all' || st.view === 'cap';
  }
  function seg(id, items, cur, on) {
    const e = $(id); e.innerHTML = '';
    for (const [v, label] of items) {
      const b = document.createElement('button'); b.textContent = label; if (String(v) === String(cur)) b.className = 'on';
      b.onclick = () => on(v); e.appendChild(b);
    }
  }
  function pick(a, b) { st.a = a; if (b == null) st.view = 'path'; else { st.b = b; st.view = 'pair'; } draw(); document.querySelector('.view').scrollIntoView({ behavior: 'smooth', block: 'start' }); }

  // ---- the ranked lists: one row per pair of circuits (its worst pair of paths), at the chosen frequency,
  // the whole board or the pairs that touch one part
  const partOf = (p) => [p.id.split('.')[0], D.trees[p.tree].root.split('.')[0]];
  function rank(fi) {
    const best = {};
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
      const a = D.paths[i], b = D.paths[j];
      if (st.focus && !(partOf(a).includes(st.focus) || partOf(b).includes(st.focus))) continue;
      let key;
      if (a.tree !== b.tree) key = (D.meant[Math.min(a.tree, b.tree) + '|' + Math.max(a.tree, b.tree)] ? 'meant|' : 'between|') + a.tree + '|' + b.tree;
      else if (a.kind === 'supply' && a.id.split('.')[0] !== b.id.split('.')[0]) key = 'within|' + a.tree + '|' + a.id.split('.')[0] + '|' + b.id.split('.')[0];
      else continue;
      const m = mag(z(fi, i, j));
      if (!best[key] || m > best[key].ohm) best[key] = { i, j, ohm: m, part: kindOf(fi, i, j), meant: key[0] === 'm' };
    }
    const out = { between: [], within: [], meant: [] };
    for (const k in best) out[k.split('|')[0]].push(best[k]);
    out.nmeant = out.meant.length;
    if (st.meant) out.between = out.between.concat(out.meant);
    for (const k of ['between', 'within']) out[k] = out[k].sort((p, q) => q.ohm - p.ohm).slice(0, 12);
    return out;
  }
  function caplist() {
    if (!D.cap) return;
    $('caplist').hidden = false;
    const ol = $('capol'), top = D.cap.pairs.length ? D.cap.pairs[0].pF : 1; ol.innerHTML = '';
    D.cap.pairs.forEach((r, k) => {
      const li = document.createElement('li'); li.dataset.id = r.id;
      if (st.view === 'cap' && st.cp === k) li.className = 'on';
      li.innerHTML = '<span class="nm">' + r.a + ' ~ ' + r.b + '</span><span class="v">' + r.pF.toPrecision(3) + ' pF</span><span class="sub">' + (r.at ? 'on ' + r.at.layer : '') + (r.cells_apart !== null && r.cells_apart <= 1 ? ' · closer than the raster resolves' : '') + '</span><span class="barx"><i style="width:' + Math.max(2, 100 * r.pF / top) + '%"></i></span>';
      li.onclick = () => { st.cp = k; st.view = 'cap'; draw(); document.querySelector('.view').scrollIntoView({ behavior: 'smooth', block: 'start' }); };
      ol.appendChild(li);
    });
  }
  function gndlist() {
    const G = D.ground || [];
    $('gndlist').hidden = !G.length;
    if (!G.length) return;
    seg('rf3', F.map((f, fi) => [fi, fq(f)]), st.xf, (v) => { st.xf = +v; draw(); });
    const rows = G.map((r) => { const k = Object.keys(r.per_amp)[st.xf]; return { r, p: r.per_amp[k], v: r.volts ? r.volts[k] : null }; }).sort((p, q) => q.p.ohm - p.p.ohm).slice(0, 12);
    const top = rows.length ? rows[0].p.ohm : 1, ol = $('gndol'); ol.innerHTML = '';
    rows.forEach(({ r, p, v }) => {
      const li = document.createElement('li'), i = ix(p.path);
      li.innerHTML = '<span class="nm">' + r.a + ' to ' + r.b + ' <span class="x">from ' + p.path + '</span></span><span class="v">' + eng(p.ohm, 'Ω') + '</span><span class="sub">' + p.mostly + ', not judged' +
        (v ? ' · with the stated currents ' + eng(v.worst_case_V, 'V') + ' worst case, ' + eng(v.rss_V, 'V') + ' RSS' + (v.placeholder ? ' (placeholder)' : '') : '') + '</span><span class="barx"><i style="width:' + Math.max(2, 100 * (1 + Math.log10(p.ohm / top) / 2)) + '%"></i></span>';
      li.onclick = () => { st.pf = nearPic(F[st.xf]); pick(i, null); };
      ol.appendChild(li);
    });
  }
  function lists() {
    caplist(); gndlist();
    const fo = $('focus');
    if (!fo.options.length) {
      const parts = [...new Set(D.paths.flatMap((p) => p.shunt ? [partOf(p)[1]] : partOf(p)))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
      fo.innerHTML = '<option value="">the whole board</option>' + parts.map((r) => '<option value="' + r + '">pairs that touch ' + r + '</option>').join('');
      fo.onchange = () => { st.focus = fo.value; draw(); };
    }
    fo.value = st.focus || '';
    const R = rank(st.rf);
    const fs = F.map((f, fi) => [fi, fq(f)]);
    seg('rf1', fs, st.rf, (v) => { st.rf = +v; draw(); }); seg('rf2', fs, st.rf, (v) => { st.rf = +v; draw(); });
    $('meant').checked = st.meant; $('meant').onchange = () => { st.meant = $('meant').checked; draw(); };
    $('meant').parentNode.hidden = !R.nmeant;
    $('meantl').textContent = 'also show the ' + R.nmeant + ' pair' + (R.nmeant === 1 ? '' : 's') + ' meant to run together (a differential pair, two nets of one bus)';
    for (const kind of ['between', 'within']) {
      const rows = R[kind], ol = $(kind); ol.innerHTML = '';
      const top = rows.length ? rows[0].ohm : 1;
      rows.forEach((r) => {
        const li = document.createElement('li'); li.dataset.id = D.paths[r.i].id + '~' + D.paths[r.j].id;
        if (st.view === 'pair' && st.a === r.i && st.b === r.j) li.className = 'on';
        const pa = D.paths[r.i], pb = D.paths[r.j];
        li.innerHTML = '<span class="nm">' + D.trees[pa.tree].name + ' <span class="x">' + pa.id + '</span> × ' + (kind === 'within' ? '' : D.trees[pb.tree].name + ' ') + '<span class="x">' + pb.id + '</span></span><span class="v">' + eng(r.ohm, 'Ω') + '</span>' +
          '<span class="sub">' + KIND[r.part] + (r.meant ? ' · meant to run together' : '') + '</span>' +
          '<span class="barx"><i style="width:' + Math.max(2, 100 * (1 + Math.log10(r.ohm / top) / 2)) + '%"></i></span>';
        li.onclick = () => { st.pf = nearPic(F[st.rf]); pick(r.i, r.j); };
        ol.appendChild(li);
      });
      if (!rows.length) ol.innerHTML = '<li style="cursor:default"><span class="nm x">none</span></li>';
    }
  }

  // ---- the matrix
  const LO = -110, HI = 10, cell = Math.max(4, Math.min(11, Math.floor(560 / n))), M = 118;
  function heat(d) { const t = Math.max(0, Math.min(1, (d - LO) / (HI - LO))); return 'rgb(' + [255 - 235 * t, 255 - 200 * Math.pow(t, 1.4), 255 - 150 * Math.pow(t, 2.2)].map(Math.round) + ')'; }
  function matrix() {
    seg('mf', F.map((f, fi) => [fi, fq(f)]), st.mf, (v) => { st.mf = +v; draw(); });
    const c = $('matrix'), W = M + n * cell + 2, H = n * cell + 2, r = window.devicePixelRatio || 1;
    c.width = W * r; c.height = H * r; c.style.width = W + 'px'; c.style.height = H + 'px';
    const x = c.getContext('2d'); x.scale(r, r); x.clearRect(0, 0, W, H);
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) { x.fillStyle = heat(db(mag(z(st.mf, i, j)))); x.fillRect(M + j * cell, i * cell, cell, cell); }
    x.strokeStyle = '#141414'; x.lineWidth = 0.5; x.fillStyle = '#141414'; x.font = '10px Helvetica,Arial,sans-serif'; x.textAlign = 'right'; x.textBaseline = 'middle';
    let i0 = 0;
    D.trees.forEach((t, ti) => {
      const k = D.paths.filter((p) => p.tree === ti).length, y0 = i0 * cell, y1 = (i0 + k) * cell;
      x.beginPath(); x.moveTo(M, y1); x.lineTo(M + n * cell, y1); x.moveTo(M + y1, 0); x.lineTo(M + y1, n * cell); x.stroke();
      if (k * cell >= 10) x.fillText(t.name.length > 18 ? t.name.slice(0, 17) + '…' : t.name, M - 5, (y0 + y1) / 2);
      i0 += k;
    });
    if (st.view === 'pair' || st.view === 'path') { x.strokeStyle = '#c8321f'; x.lineWidth = 1.5; const b = st.view === 'pair' ? st.b : st.a; x.strokeRect(M + b * cell, st.a * cell, cell, cell); x.strokeRect(M + st.a * cell, b * cell, cell, cell); }
    c.onmousemove = (e) => {
      const q = c.getBoundingClientRect(), j = Math.floor((e.clientX - q.left - M) / cell), i = Math.floor((e.clientY - q.top) / cell), tip = $('tip');
      if (i < 0 || j < 0 || i >= n || j >= n) { tip.style.display = 'none'; return; }
      const v = z(st.mf, i, j);
      tip.innerHTML = (i === j ? '<b>' + D.paths[i].name + '</b><br>own impedance ' : '<b>' + D.paths[i].name + '</b><br>× <b>' + D.paths[j].name + '</b><br>') + eng(mag(v), 'Ω') + ' (' + db(mag(v)).toFixed(0) + ' dB) at ' + fq(F[st.mf]) + '<br>R ' + eng(v[0], 'Ω') + ', ' + (i === j ? react(v[1], F[st.mf]) : 'M ' + eng(zc(st.mf, i, j)[1] / (2 * Math.PI * F[st.mf]), 'H'));
      tip.style.display = 'block'; tip.style.left = Math.min(e.clientX - q.left + 14, W - 200) + 'px'; tip.style.top = (e.clientY - q.top + 14) + 'px';
    };
    c.onmouseleave = () => { $('tip').style.display = 'none'; };
    c.onclick = (e) => {
      const q = c.getBoundingClientRect(), j = Math.floor((e.clientX - q.left - M) / cell), i = Math.floor((e.clientY - q.top) / cell);
      if (i < 0 || j < 0 || i >= n || j >= n) return;
      if (i === j) pick(i, null); else pick(i, j);
    };
  }

  // ---- every path
  function ptab() {
    const lo = 0, hi = F.length - 1, t = $('ptab');
    let h = '<thead><tr><th>circuit</th><th>path</th><th>net at the end</th><th class="num">R at ' + fq(F[lo]) + '</th><th class="num">reactance at ' + fq(F[hi]) + '</th><th class="num">|Z| at ' + fq(F[hi]) + '</th><th class="num">loop area</th><th>strongest neighbour at ' + fq(F[lo]) + '</th><th>at ' + fq(F[hi]) + '</th></tr></thead><tbody>';
    const worst = (fi, i) => { let b = -1, v = 0; for (let j = 0; j < n; j++) if (D.paths[j].tree !== D.paths[i].tree) { const m = mag(z(fi, i, j)); if (m > v) { v = m; b = j; } } return b < 0 ? '' : D.paths[b].id + ' ' + eng(v, 'Ω'); };
    D.paths.forEach((p, i) => {
      const a = z(lo, i, i), b = z(hi, i, i);
      h += '<tr data-id="' + p.id + '" data-i="' + i + '"' + (st.view === 'path' && st.a === i ? ' class="on"' : '') + '><td>' + D.trees[p.tree].name + '</td><td>' + p.name.split(': ')[1] + (p.shunt ? ' (part to ground)' : '') + '</td><td>' + p.net + '</td><td class="num">' + eng(a[0], 'Ω') + '</td><td class="num">' + react(b[1], F[hi]) + '</td><td class="num">' + eng(mag(b), 'Ω') + '</td><td class="num">' + D.area[hi][i].toFixed(1) + ' mm²</td><td>' + worst(lo, i) + '</td><td>' + worst(hi, i) + '</td></tr>';
    });
    t.innerHTML = h + '</tbody>';
    t.querySelectorAll('tbody tr').forEach((r) => { r.onclick = () => pick(+r.dataset.i, null); });
  }

  // ---- zoom and pan, the panels together: wheel, drag, two-finger pinch, the + and - buttons
  const home = D.box.slice(); let vb = home.slice();
  const zoomed = () => vb[2] < home[2] * 0.999;
  function setvb() {
    vb[2] = Math.min(home[2], Math.max(2.5, vb[2])); vb[3] = vb[2] * home[3] / home[2];
    vb[0] = Math.min(home[0] + home[2] - vb[2], Math.max(home[0], vb[0])); vb[1] = Math.min(home[1] + home[3] - vb[3], Math.max(home[1], vb[1]));
    svgs.forEach((s) => { s.setAttribute('viewBox', vb.join(' ')); s.style.touchAction = zoomed() ? 'none' : 'pan-y'; });
  }
  const scale = (s) => { const q = s.getBoundingClientRect(); return Math.max(vb[2] / q.width, vb[3] / q.height); };   // mm per pixel
  function at(s, cx, cy) {            // a screen point in board mm
    const q = s.getBoundingClientRect(), m = scale(s);
    return [vb[0] + vb[2] / 2 + (cx - q.left - q.width / 2) * m, vb[1] + vb[3] / 2 + (cy - q.top - q.height / 2) * m];
  }
  function zoomAt(s, cx, cy, k) {     // k < 1 zooms in, about a screen point
    const [mx, my] = at(s, cx, cy), w = Math.min(home[2], Math.max(2.5, vb[2] * k)), r = w / vb[2];
    vb = [mx - (mx - vb[0]) * r, my - (my - vb[1]) * r, w, w * home[3] / home[2]]; setvb();
  }
  svgs.forEach((s) => {
    s.addEventListener('wheel', (e) => { e.preventDefault(); zoomAt(s, e.clientX, e.clientY, Math.exp(e.deltaY * 0.0015)); }, { passive: false });
    const pts = new Map(); let last = null;
    const state = () => { const v = [...pts.values()]; return v.length === 2 ? { x: (v[0][0] + v[1][0]) / 2, y: (v[0][1] + v[1][1]) / 2, d: Math.hypot(v[0][0] - v[1][0], v[0][1] - v[1][1]) } : { x: v[0][0], y: v[0][1], d: 0 }; };
    s.addEventListener('pointerdown', (e) => { pts.set(e.pointerId, [e.clientX, e.clientY]); try { s.setPointerCapture(e.pointerId); } catch (x) { /* fine */ } last = state(); s.classList.add('drag'); });
    s.addEventListener('pointermove', (e) => {
      if (!pts.has(e.pointerId)) return;
      pts.set(e.pointerId, [e.clientX, e.clientY]);
      const now = state();
      if (pts.size === 1 && e.pointerType === 'touch' && !zoomed()) { last = now; return; }      // one finger on the whole board scrolls the page
      if (last && last.d && now.d) zoomAt(s, now.x, now.y, last.d / now.d);
      const m = scale(s);
      if (last) { vb[0] -= (now.x - last.x) * m; vb[1] -= (now.y - last.y) * m; setvb(); }
      last = now;
    });
    const up = (e) => { pts.delete(e.pointerId); last = pts.size ? state() : null; if (!pts.size) s.classList.remove('drag'); };
    s.addEventListener('pointerup', up); s.addEventListener('pointercancel', up);
    s.addEventListener('dblclick', () => { vb = home.slice(); setvb(); });
  });
  const mid = (k) => { const q = svgs[0].getBoundingClientRect(); zoomAt(svgs[0], q.left + q.width / 2, q.top + q.height / 2, k); };
  $('zin').onclick = () => mid(0.6); $('zout').onclick = () => mid(1 / 0.6);
  $('reset').onclick = () => { vb = home.slice(); setvb(); };
  setvb();

  // a reactance as what it is: an inductance where the path is inductive, the capacitance it amounts to where capacitors carry it
  function react(x, f) { const w = 2 * Math.PI * f; return x >= 0 ? 'L ' + eng(x / w, 'H') : 'C ' + eng(-1 / (w * x), 'F') + ' <span class="x">(' + eng(x, 'Ω') + ')</span>'; }

  // ---- the listeners: the stated ones, judged band by band; then what reaches each listener, in ohms
  const VERD = { pass: 'pass', over: 'over', 'too close to call': 'too close to call' };
  const tag = (t, red) => ' <span class="tag' + (red ? ' red' : '') + '">' + t + '</span>';
  function listen() {
    const S = D.stated || [], I = D.into || [];
    $('listen').hidden = !S.length && !I.length;
    const judged = S.filter((r) => r.verdict);
    $('lh2').textContent = S.length ? 'The listeners, against their limits' : 'The listeners';
    $('lnote').innerHTML = S.length
      ? 'Each listener is a path with a stated limit. For each band, every stated talker\'s largest contribution inside it is added up: as a worst case (every magnitude added: the verdict is taken on this) and as a root sum of squares. Tap a talker to see the two on the board.'
      : 'No current and no limit is stated for this board, so nothing below is judged. These are the paths that read as analog; each is shown with what talks into it most.';
    $('lcards').innerHTML = S.map((r, k) => {
      const cls = r.verdict === 'pass' ? 'vp' : r.verdict === 'over' ? 'vo' : r.verdict ? 'vc' : 'vn';
      const p = D.paths[ix(r.listener)], bd = r.band_hz ? fq(r.band_hz[0]) + ' to ' + fq(r.band_hz[1]) : 'every frequency (unbanded)';
      const re = (v) => r.level_V ? '<small>' + db(v / r.level_V).toFixed(0) + ' dB re ' + r.level_V + ' V</small>' : '';
      let h = '<div class="card ' + cls + '"><div class="chead"><b>' + r.listener + '</b> <span class="x">' + esc(p ? D.trees[p.tree].name : r.net) + '</span><span class="badge">' +
        (r.verdict ? VERD[r.verdict] + (r.verdict === 'pass' ? ', ' + r.margin_dB.toFixed(0) + ' dB under' : r.verdict === 'over' ? ' by ' + (-r.margin_dB).toFixed(0) + ' dB' : '') : 'not judged') + '</span></div><div class="cband">' + bd + '</div>';
      if (!r.verdict) h += '<p class="note">' + esc(r.not_judged_because) + '. Limit ' + eng(r.limit_V, 'V') + (r.flags.includes('placeholder') ? tag('placeholder', 1) : '') + '</p>';
      if (r.sum_worst_V != null) {
        const t = Math.max(0, Math.min(1, (Math.log10(r.sum_worst_V / r.limit_V) + 3) / 4)), tr = Math.max(0, Math.min(1, (Math.log10(r.sum_rss_V / r.limit_V) + 3) / 4));
        h += '<div class="cnums"><div><span>' + (r.stated_currents_summed < r.stated_currents_in_band ? r.stated_currents_summed + ' of ' + r.stated_currents_in_band + ' stated currents' : 'all talkers') + ', worst case</span><b>' + eng(r.sum_worst_V, 'V') + '</b>' + re(r.sum_worst_V) + '</div><div><span>root sum of squares</span><b>' + eng(r.sum_rss_V, 'V') + '</b>' + re(r.sum_rss_V) + '</div><div><span>limit</span><b>' + eng(r.limit_V, 'V') + '</b>' + re(r.limit_V) + '</div></div>' +
          '<div class="meter" title="worst case and RSS against the limit, log scale: a thousandth of the limit on the left, ten times it on the right"><i class="mw" style="width:' + (100 * t) + '%"></i><i class="mr" style="left:' + (100 * tr) + '%"></i><i class="ml"></i></div>' +
          (r.verdict === 'too close to call' ? '<p class="note">The sum is within what this raster can be off by (' + eng(r.can_be_off_by_V, 'V') + ') of the limit: run it on a finer raster for a verdict.</p>' : '');
      }
      const every = (x) => r.talkers.every((t) => t.flags.includes(x));      // a flag every talker carries is said once, on the card
      h += '<ol class="talk">' + r.talkers.slice(0, 3).map((t) => '<li data-a="' + esc(t.talker) + '" data-b="' + r.listener + '" data-f="' + t.at_hz + '"' + (t.through === 'copper' ? '' : ' class="nc"') + '><b>' + esc(t.talker) + '</b> ' + eng(t.volts, 'V') + ' <span class="x">at ' + fq(t.at_hz) + ': ' +
        (t.through === 'copper' ? eng(t.amps, 'A') + ' × ' + eng(t.ohm, 'Ω') + ', ' + (t.mostly === 'resistive' ? 'shared copper' : t.mostly) + (t.shared_copper ? ' on ' + t.shared_copper.layer : '') : eng(t.swing_V, 'V') + ' through ' + t.pF + ' pF into ' + eng(t.listener_ohm, 'Ω') + ', capacitive') + '</span>' +
        t.flags.filter((x) => !every(x)).map((x) => tag(x, x === 'placeholder')).join('') + '</li>').join('') + '</ol>' +
        (r.talkers.length > 3 ? '<p class="note">and ' + (r.talkers.length - 3 + (r.more_talkers ? r.more_talkers.n : 0)) + ' more talkers, ' + eng(r.talkers.slice(3).reduce((a, t) => a + t.volts, 0) + (r.more_talkers ? r.more_talkers.volts_together : 0), 'V') + ' together</p>' : '') +
        (false ? '<p class="note">and ' + r.more_talkers.n + ' more talkers, ' + eng(r.more_talkers.volts_together, 'V') + ' together</p>' : '') +
        (r.talkers_not_judged || []).map((q) => '<p class="note"><b>' + esc(q.talker) + '</b> ' + (q.pF ? q.pF + ' pF, ' : '') + 'not judged: ' + esc(q.why) + '</p>').join('') +
        '<div class="cflags">' + r.flags.filter((x) => x !== 'judged').map((x) => tag(x === 'assumed-default' ? 'rests on an assumed source' : x, x !== 'unbanded')).join('') + '</div></div>';
      return h;
    }).join('');
    $('intowrap').hidden = !I.length;
    if (!S.length && !listen.once) $('intowrap').open = true;
    listen.once = true;
    if (I.length) {
      seg('lf', D.pic.map((fi, k) => [k, fq(F[fi])]), st.lf, (v) => { st.lf = +v; draw(); });
      $('icards').innerHTML = I.map((r) => {
        const rows = Object.values(r.in_ohms_not_judged)[st.lf] || [], top = rows.length ? rows[0].ohm : 1;
        return '<div class="card vn"><div class="chead"><b>' + r.listener + '</b> <span class="x">' + esc(r.circuit) + '</span></div><div class="cband">' + esc(r.listed_because) + '</div><ol class="talk">' +
          rows.map((t) => '<li data-a="' + esc(t.talker) + '" data-b="' + r.listener + '" data-f="' + F[D.pic[st.lf]] + '"><b>' + esc(t.talker) + '</b> ' + eng(t.ohm, 'Ω') + ' <span class="x">' + esc(t.circuit) + ', ' + (t.mostly === 'resistive' ? 'shared copper' : t.mostly) + (t.shared_copper ? ' on ' + t.shared_copper.layer : '') + '</span><span class="barx"><i style="width:' + Math.max(2, 100 * (1 + Math.log10(t.ohm / top) / 2)) + '%"></i></span></li>').join('') + '</ol>' +
          (r.capacitance_pF_not_judged && r.capacitance_pF_not_judged.length ? '<p class="note">Nearest by capacitance: ' + r.capacitance_pF_not_judged.map((c) => esc(c.net) + ' ' + c.pF + ' pF').join(', ') + '. Not judged.</p>' : '') + '</div>';
      }).join('');
    }
    document.querySelectorAll('#listen ol.talk li[data-a]').forEach((e) => { if (ix(e.dataset.a) >= 0) e.onclick = () => { st.pf = nearPic(+e.dataset.f); pick(ix(e.dataset.a), ix(e.dataset.b)); }; });
  }

  // ---- two runs side by side (--against)
  function compare() {
    const c = D.compare; if (!c) return;
    $('cmp').hidden = false;
    $('cmps').textContent = 'Against ' + c.a.board + (c.a.board === c.b.board ? ' (' + c.a.file.split('/').slice(-2).join('/') + ')' : '');
    $('cmpnote').innerHTML = 'A is the other run, B is this one. A change is B over A: negative dB is quieter here. ' + c.paths_in_both + ' paths are in both' +
      (c.only_in_a.length ? '; only in A: ' + c.only_in_a.map(esc).join(' ') : '') + (c.only_in_b.length ? '; only here: ' + c.only_in_b.map(esc).join(' ') : '') + '. ' + c.notes.map(esc).join('. ');
    const cell = (x) => !x ? '–' : (x.verdict ? eng(x.sum_worst_V, 'V') + ' <span class="x">RSS ' + eng(x.sum_rss_V, 'V') + '</span> ' + x.verdict : 'not judged');
    const chg = (d) => d == null ? '' : '<b style="color:var(--' + (d > 1 ? 'red' : d < -1 ? 'green' : 'ink') + ')">' + (d > 0 ? '+' : '') + d.toFixed(1) + ' dB</b>';
    $('cmptab').innerHTML = c.listeners.length ? '<thead><tr><th>listener</th><th>band</th><th>A: all talkers, worst case</th><th>B: here</th><th class="num">change</th></tr></thead><tbody>' + c.listeners.map((r) =>
      '<tr><td><b>' + r.listener + '</b></td><td>' + (r.band ? fq(r.band[0]) + ' to ' + fq(r.band[1]) : 'unbanded') + '</td><td>' + cell(r.a) + '</td><td>' + cell(r.b) + '</td><td class="num">' + chg(r.dB) + '</td></tr>').join('') + '</tbody>' : '';
    const row = (what, r) => '<tr data-a="' + esc(r.b) + '" data-b="' + esc(r.a) + '" data-f="' + r.hz + '"><td>' + what + '</td><td><b>' + esc(r.a) + '</b> ~ ' + esc(r.b) + '</td><td>' + fq(r.hz) + '</td><td class="num">' + eng(r.ohm_a, 'Ω') + '</td><td class="num">' + eng(r.ohm_b, 'Ω') + '</td><td class="num">' + chg(r.dB) + '</td></tr>';
    let h = '';
    (c.into_listeners || []).forEach((l) => { h += l.strongest.slice(0, 2).map((r) => row('into ' + l.listener + ', strongest', r)).join('') + l.louder_in_b.slice(0, 2).map((r) => row('into ' + l.listener + ', louder here', r)).join('') + l.quieter_in_b.slice(0, 2).map((r) => row('into ' + l.listener + ', quieter here', r)).join(''); });
    if (c.pairs && c.pairs.louder_in_b) h += c.pairs.louder_in_b.slice(0, 6).map((r) => row('other pairs, louder here', r)).join('') + c.pairs.quieter_in_b.slice(0, 6).map((r) => row('other pairs, quieter here', r)).join('');
    (c.ground || []).filter((r) => Math.abs(r.dB) >= 1).slice(0, 8).forEach((r) => { h += '<tr><td>ground between connectors</td><td><b>' + r.a + '</b> to ' + r.b + '</td><td>' + r.at + '</td><td class="num">' + eng(r.ohm_a, 'Ω') + '</td><td class="num">' + eng(r.ohm_b, 'Ω') + '</td><td class="num">' + chg(r.dB) + '</td></tr>'; });
    $('cmptab2').innerHTML = h ? '<thead><tr><th></th><th>pair</th><th>at</th><th class="num">A</th><th class="num">B: here</th><th class="num">change</th></tr></thead><tbody>' + h + '</tbody>' : '';
    $('cmptab2').querySelectorAll('tr[data-a]').forEach((e) => { if (ix(e.dataset.a) >= 0 && ix(e.dataset.b) >= 0) e.onclick = () => { st.pf = nearPic(+e.dataset.f); pick(ix(e.dataset.a), ix(e.dataset.b)); }; });
  }

  // ---- the words
  const nd = D.paths.filter((p) => p.how === 'declared').length, S0 = D.stated || [], nj = S0.filter((r) => r.verdict).length;
  $('meta').innerHTML = '<div><b>' + D.title + '</b>pcb coupling</div><div><b>' + n + ' paths in ' + D.trees.length + ' circuits</b>' + (n - nd) + ' found on the board, ' + (nd ? nd + ' declared' : 'none declared') + (D.left.length ? ', ' + D.left.length + ' left out' : '') + '</div><div><b>' + F.map(fq).join(', ') + '</b>' + D.d + ' mm raster' + (D.band.coarse ? ' (coarse)' : '') + ', solved in ' + D.solve.seconds + ' s</div><div><b>reciprocity ' + D.solve.asym.toExponential(1) + '</b>worst |Zij − Zji| against the paths\' own Z</div>';
  $('h1').innerHTML = D.title + ' <span>what talks to what through the copper</span>';
  const nover = S0.filter((r) => r.verdict === 'over').length, nclose = S0.filter((r) => r.verdict === 'too close to call').length, nph = S0.filter((r) => r.flags.includes('placeholder')).length;
  $('lead').textContent = (nj
    ? 'Judged here: ' + nj + ' listener band' + (nj === 1 ? '' : 's') + ' against stated limits, all stated talkers added up: ' + (nj - nover - nclose) + ' pass, ' + nover + ' over' + (nclose ? ', ' + nclose + ' too close to call on this raster' : '') + '.' + (nph ? ' ' + (nph === S0.length ? 'Every one' : nph + ' of them') + ' rests on placeholder numbers, so the verdicts are provisional.' : '')
    : 'Nothing on this page is judged: no current and no limit is stated for this board.') +
    ' Not judged: everything in ohms, picofarads or mm². Those say how strongly two circuits are tied through the copper, not whether it matters; that takes a real current and a limit, and the tool invents neither.' +
    (D.band.rel ? ' On this ' + D.d + ' mm raster ' + D.band.note.replace('coarse raster: ', '') + '.' : '');
  $('notes').innerHTML = D.notes.map((s) => '<p>' + s + '</p>').join('');
  if (D.left.length) {
    $('leftd').hidden = false; $('lefts').textContent = 'Paths left out (' + D.left.length + ')';
    $('left').innerHTML = D.left.map((x) => '<p><b>' + esc(x.id) + '</b> <span class="x">' + esc(x.net) + '</span>: ' + esc(x.why) + '</p>').join('');
  }
  compare();
  // the first picture: the listener nearest its limit with its loudest talker; with nothing stated, the first analog listener; else the strongest pair
  const drawn = (r) => (t) => t.through === 'copper' && ix(t.talker) >= 0 && ix(r.listener) >= 0;      // a path that was only read has no picture
  const jr = S0.filter((r) => r.verdict && r.talkers.some(drawn(r))).sort((p, q) => p.margin_dB - q.margin_dB)[0];
  if (jr) { const t = jr.talkers.find(drawn(jr)); st.a = ix(t.talker); st.b = ix(jr.listener); st.pf = nearPic(t.at_hz); }
  else if ((D.into || []).length && Object.values(D.into[0].in_ohms_not_judged)[0].length) { st.a = ix(Object.values(D.into[0].in_ohms_not_judged)[0][0].talker); st.b = ix(D.into[0].listener); }
  else { const first = rank(0).between[0]; if (first) { st.a = first.i; st.b = first.j; } else { st.view = 'path'; } }
  const hs = new URLSearchParams(location.hash.slice(1));
  if (hs.get('view')) st.view = hs.get('view');
  if (hs.get('f') && D.pic.includes(+hs.get('f'))) st.pf = +hs.get('f');
  if (hs.get('a') && ix(hs.get('a')) >= 0) st.a = ix(hs.get('a'));
  if (hs.get('b') && ix(hs.get('b')) >= 0) st.b = ix(hs.get('b'));
  if (hs.get('bare')) document.body.classList.add('bare');
  if (hs.get('focus')) st.focus = hs.get('focus');
  draw();
})();
