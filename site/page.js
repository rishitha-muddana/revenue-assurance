const $ = (id) => document.getElementById(id);
const make = (tag, text = '', props = {}) => Object.assign(document.createElement(tag), { textContent: text }, props);
const KINDS = {
  missing: { name: 'Missing', c: '#de3f34', glow: '#ff5f52' },
  duplicate: { name: 'Counted twice', c: '#f2a100', glow: '#ffb31f', on: '#0b302a', text: '#8a5800' },
  incorrect_price: { name: 'Wrong price', c: '#7253e8', glow: '#b3a0ff' },
};

/* The small bill at the top. Prices are in thousandths of a dollar, so the sums stay exact. */
const searches = ['flights to Rome', 'rain tomorrow', 'pasta recipe', 'train times'];
const PRICE = 5;
const dollars = (n) => `$${(n / 1000).toFixed(3)}`;
let nextId = 0;
const line = (search, price = PRICE) => ({ id: nextId++, search, price });
let lines = [line(0), line(2), line(2), line(3)];
let state = 'unchecked';

const count = (search) => lines.filter((l) => l.search === search).length;
const should = () => searches.length * PRICE;
const billed = () => lines.reduce((sum, l) => sum + l.price, 0);
// The same three questions the project asks: is there a line, only one, at the right price?
function problem(search) {
  const mine = lines.filter((l) => l.search === search);
  if (!mine.length) return 'missing';
  if (mine.length > 1) return 'duplicate';
  return mine[0].price === PRICE ? null : 'incorrect_price';
}
const problems = () => searches.map((_, n) => problem(n));

const lens = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" stroke-width="3"/><path d="m15.5 15.5 6 6" stroke="currentColor" stroke-width="3" stroke-linecap="round"/></svg>';
function item(text, kind, checked) {
  const li = make('li');
  if (checked) li.className = kind ? 'bad' : 'good';
  if (checked && kind) { li.style.setProperty('--c', KINDS[kind].c); li.style.setProperty('--t', KINDS[kind].text ?? KINDS[kind].c); li.style.setProperty('--on', KINDS[kind].on ?? '#fff'); }
  li.append(make('span', text));
  return li;
}
function draw() {
  const checked = state !== 'unchecked';
  const found = problems();
  $('searches').replaceChildren(...searches.map((name, n) => {
    const li = item(name, found[n], checked);
    li.insertAdjacentHTML('afterbegin', lens);
    if (checked && found[n]) li.append(make('em', KINDS[found[n]].name));
    return li;
  }));
  $('lines').replaceChildren(...lines.map((l) => {
    const li = item(checked ? searches[l.search] : 'Search', found[l.search], checked);
    li.append(make('b', dollars(l.price)));
    return li;
  }));
  $('should').textContent = dollars(should());
  $('billed').textContent = dollars(billed());
  const wrong = found.filter(Boolean).length;
  const same = billed() === should();
  $('says').textContent = state === 'fixed' ? 'Fixed. Every search has one line at the right price.'
    : state === 'checked' && wrong ? `${wrong === 1 ? 'One search was' : `${wrong} searches were`} billed wrong${same ? ', even though the totals match' : ''}.`
    : state === 'checked' ? 'This bill is correct.'
    : same ? 'The totals match, so this bill looks fine. Is it?' : `The totals are ${dollars(Math.abs(billed() - should()))} apart. Where is the mistake?`;
  $('go').textContent = state === 'checked' && wrong ? 'Fix only those' : state === 'unchecked' ? 'Check the bill' : 'Start over';
  for (const b of document.querySelectorAll('[data-break]')) {
    const full = b.dataset.break === 'double' && lines.length >= 5;
    b.setAttribute('aria-disabled', String(full || !searches.some((_, n) => !problem(n))));
    b.style.opacity = b.getAttribute('aria-disabled') === 'true' ? .45 : 1;
  }
  wires();
}
function wires() {
  const box = $('desk').getBoundingClientRect();
  const checked = state !== 'unchecked';
  const paths = [];
  const row = (list, n) => list.children[n].getBoundingClientRect();
  const join = (x0, y0, x1, y1, c) => paths.push(`<path d="M${x0} ${y0}C${(x0 + x1) / 2} ${y0} ${(x0 + x1) / 2} ${y1} ${x1} ${y1}" stroke="${c}"/>`);
  if (checked) searches.forEach((_, n) => {
    const a = row($('searches'), n), kind = problem(n), c = kind ? KINDS[kind].c : '#0f7f5f';
    const x0 = a.right - box.left + 8, y0 = a.top - box.top + a.height / 2;
    const mine = lines.map((l, i) => [l, i]).filter(([l]) => l.search === n);
    for (const [, i] of mine) { const b = row($('lines'), i); join(x0, y0, b.left - box.left - 8, b.top - box.top + b.height / 2, c); }
    if (!mine.length) {
      const x = x0 + Math.min(46, (row($('lines'), 0).left - a.right) * .45);
      join(x0, y0, x, y0 - 8, c);
      paths.push(`<circle cx="${x + 4}" cy="${y0 - 8}" r="11" fill="${c}"/><path d="m${x} ${y0 - 12} 8 8m0-8-8 8" stroke="#fff" style="stroke-width:2.5"/>`);
    }
  });
  $('wires').innerHTML = paths.join('');
}
$('go').onclick = () => {
  if (state === 'unchecked') state = 'checked';
  else if (state === 'checked' && problems().some(Boolean)) {
    // Replace only the lines that are wrong. A correct line keeps its own record.
    lines = searches.map((_, n) => (problem(n) ? line(n) : lines.find((l) => l.search === n)));
    state = 'fixed';
  } else { lines = [line(0), line(2), line(2), line(3)]; state = 'unchecked'; }
  draw();
};
for (const button of document.querySelectorAll('[data-break]')) button.onclick = () => {
  if (button.getAttribute('aria-disabled') === 'true') return;
  if (state === 'fixed') state = 'unchecked';
  const fine = searches.map((_, n) => n).filter((n) => !problem(n));
  const n = fine[Math.floor(Math.random() * fine.length)];
  const at = lines.findIndex((l) => l.search === n);
  if (button.dataset.break === 'lose') lines.splice(at, 1);
  if (button.dataset.break === 'double') lines.splice(at + 1, 0, line(n));
  if (button.dataset.break === 'price') lines[at] = line(n, PRICE + 10);
  state = 'unchecked';
  draw();
};
new ResizeObserver(wires).observe($('desk'));
document.fonts.ready.then(wires);
draw();

/* The real test: one dot for each of the 100,000 requests. */
const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 6 });
const signed = (value) => (value < 0 ? '−' : '+') + usd.format(Math.abs(value));
const when = new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'UTC' });
let data, show = 'all', chosen, repaired = 0, cols, rows, cell, base;
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const canvas = $('field'), c = canvas.getContext('2d');

function layout() {
  const width = canvas.parentElement.clientWidth;
  if (width < 100) return;
  const dpr = Math.min(devicePixelRatio || 1, 2);
  cell = width < 500 ? 1.5 : 2;
  cols = Math.floor(width / cell); rows = Math.ceil(data.count / cols);
  canvas.width = Math.round(cols * cell * dpr); canvas.height = Math.round(rows * cell * dpr);
  canvas.style.width = `${cols * cell}px`; canvas.style.height = `${rows * cell}px`;
  // Draw the 100,000 small dots once, one pixel each, and scale that picture up.
  base = new OffscreenCanvas(canvas.width, canvas.height);
  const b = base.getContext('2d'), size = cell * dpr, dot = Math.max(1, size - dpr * .7);
  for (const paid of [false, true]) {
    b.fillStyle = paid ? '#5fb79c' : '#235248';
    b.beginPath();
    for (let i = 0; i < data.count; i++) if (data.paid[i] === paid) b.rect((i % cols) * size, Math.floor(i / cols) * size, dot, dot);
    b.fill();
  }
  paintField();
}
const place = (m) => [((m.n - 1) % cols + .5) * cell, (Math.floor((m.n - 1) / cols) + .5) * cell];
function paintField() {
  const dpr = canvas.width / (cols * cell);
  c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, canvas.width, canvas.height);
  c.globalAlpha = .8; c.drawImage(base, 0, 0); c.globalAlpha = 1; c.setTransform(dpr, 0, 0, dpr, 0, 0);
  const r = cell < 2 ? 3.6 : 4.6;
  data.mistakes.forEach((m, i) => {
    if (show !== 'all' && m.kind !== show) return;
    const [x, y] = place(m);
    c.fillStyle = i < repaired ? '#8cf0cf' : KINDS[m.kind].glow;
    c.beginPath(); c.arc(x, y, r, 0, 7); c.fill();
  });
  if (chosen) {
    const [x, y] = place(chosen);
    c.strokeStyle = '#fff'; c.lineWidth = 3; c.beginPath(); c.arc(x, y, r + 5, 0, 7); c.stroke();
  }
}
const WHY = {
  missing: () => 'This request should cost money, but the bill has no line for it.',
  duplicate: (m) => `The bill has ${m.lines} lines for this one request.`,
  incorrect_price: () => 'The bill has a line, but the charge is not the price this customer agreed to.',
};
function pick(m) {
  chosen = m;
  const slip = $('slip'), list = make('dl');
  slip.style.setProperty('--c', KINDS[m.kind].c);
  const rowsOf = [
    ['Request', m.n.toLocaleString('en-US')], ['Who', m.customer], ['What', m.product + (m.units > 1 ? `, ${m.units} units` : '')],
    ['When', when.format(new Date(`${m.time}Z`))], ['Billed', usd.format(m.billed), 'mono'], ['Should be', usd.format(m.right), 'mono'], ['Fix', signed(m.fix), 'mono fix'],
  ];
  for (const [name, value, style = ''] of rowsOf) { const d = make('div'); d.append(make('dt', name), make('dd', value, { className: style })); list.append(d); }
  const next = make('button', 'Next mistake', { type: 'button' });
  next.onclick = () => {
    const pool = data.mistakes.filter((x) => show === 'all' || x.kind === show);
    pick(pool[(pool.indexOf(chosen) + 1) % pool.length]); slip.querySelector('button').focus({ preventScroll: true });
  };
  slip.replaceChildren(make('h3', KINDS[m.kind].name), make('p', WHY[m.kind](m)), list, next);
  paintField();
}
canvas.onclick = (event) => {
  const box = canvas.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top;
  let best, near = 40 ** 2;
  for (const m of data.mistakes) if (show === 'all' || m.kind === show) {
    const [mx, my] = place(m), d = (mx - x) ** 2 + (my - y) ** 2;
    if (d < near) { near = d; best = m; }
  }
  if (best) pick(best);
};
function money() {
  // Add the fixes in millionths of a dollar, so the total is exact.
  const micro = (value) => Math.round(Number(value) * 1e6);
  const now = data.mistakes.slice(0, repaired).reduce((sum, m) => sum + micro(m.fix), micro(data.billed));
  $('money').textContent = usd.format(now / 1e6);
  $('money').className = now === micro(data.right) ? 'right' : '';
}
let frame;
function repair() {
  cancelAnimationFrame(frame); // stops a repair that is still running, so "Undo" really undoes it
  const back = repaired > 0, end = data.mistakes.length, start = performance.now();
  $('repair').textContent = back ? 'Repair all 275' : 'Undo the repair';
  if (back || calm.matches) { repaired = back ? 0 : end; money(); paintField(); return; }
  const step = (t) => {
    repaired = Math.max(1, Math.min(end, Math.round((t - start) / 1400 * end))); money(); paintField();
    if (repaired < end) frame = requestAnimationFrame(step);
  };
  repaired = 1; frame = requestAnimationFrame(step);
}
async function start() {
  data = await (await fetch('requests.json')).json();
  const bytes = data.billable.match(/../g).map((h) => parseInt(h, 16));
  data.paid = Array.from({ length: data.count }, (_, i) => ((bytes[i >> 3] >> (7 - (i & 7))) & 1) === 1);
  const kinds = [['all', `All ${data.mistakes.length}`, '#fff'], ...Object.entries(KINDS).map(([k, v]) => [k, `${data.mistakes.filter((m) => m.kind === k).length} ${v.name.toLowerCase()}`, v.glow])];
  $('kinds').replaceChildren(...kinds.map(([kind, label, color]) => {
    const b = make('button', label, { type: 'button' });
    b.style.setProperty('--c', color); b.setAttribute('aria-pressed', String(kind === show));
    b.onclick = () => {
      show = kind;
      for (const other of $('kinds').children) other.setAttribute('aria-pressed', String(other === b));
      if (kind !== 'all' && chosen.kind !== kind) pick(data.mistakes.find((m) => m.kind === kind)); else paintField();
    };
    return b;
  }));
  $('target').textContent = usd.format(data.right);
  chosen = data.mistakes.find((m) => m.kind === 'duplicate');
  money(); layout(); pick(chosen);
  let width = canvas.parentElement.clientWidth;
  new ResizeObserver(() => { const w = canvas.parentElement.clientWidth; if (w !== width) { width = w; layout(); } }).observe(canvas.parentElement);
  $('repair').onclick = repair;
}
start().catch(() => { $('slip').textContent = 'The test data did not load. Reload the page to try again.'; });

for (const box of document.querySelectorAll('.copy')) {
  const button = box.querySelector('button');
  button.onclick = async () => {
    try { await navigator.clipboard.writeText(box.querySelector('code').textContent); button.textContent = 'Copied'; } catch { button.textContent = 'Press Ctrl+C'; getSelection().selectAllChildren(box.querySelector('code')); }
    setTimeout(() => { button.textContent = 'Copy'; }, 1800);
  };
}
