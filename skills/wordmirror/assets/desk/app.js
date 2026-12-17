const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)],
  esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt()};`);
const btn = (label, act, i = '', cls = 'link', attr = '') =>
  `<button type="button" class="${cls}" data-act="${act}" data-i="${i}" ${attr}>${label}</button>`;
const icon = (p) => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="${p}"/></svg>`;
const runtime = DESK_RUNTIME,
  live = runtime.mode === 'live';
const readonly = '离线只读版，执行 wm.py open 后可直接修改保存';
const chapters = ['来龙去脉', '观点变化', '有效做法', '搁置想法', 'AI 视角', '阶段来信'];
let view = DESK_DATA,
  mirror = false,
  chapter = 0,
  peeled = false,
  writing = false;
let period = view.range === 'custom' ? view.span : { window: view.range };
const offline = live ? '' : `<p class="suggest">${readonly}</p>`;
const writable = (label, act, i = '', cls = 'link') => (live ? btn(label, act, i, cls) : '');
const refField = Object.keys(runtime.fields || {}).find((key) => runtime.fields[key] === 'ref');
const stamp = (time) =>
  ($('#stamp').textContent =
    (time ? `上次更新：${new Date(time).toLocaleDateString('zh-CN')} · ` : '') + '仅手动同步');
async function attempt(fn) {
  try {
    await fn();
  } catch (e) {
    notify(e.message || '操作未完成，请重新打开工作台。');
  }
}
const pendingOps = new Map();
function opIdentity(path, body) {
  const target =
    body.id ??
    body.item_id ??
    body.card_id ??
    body.letter_id ??
    body.idea_id ??
    body.story_id ??
    body.source_story_id ??
    body.target_story_id ??
    body.target_op_id ??
    body.recipe_id ??
    body.ref ??
    (refField ? body[refField] : '') ??
    '';
  const key = [path, body.action || '', body.scene || '', target].join('|');
  const signature = JSON.stringify(body);
  const saved = pendingOps.get(key);
  if (saved && saved.signature === signature) return { key, op_id: saved.op_id };
  const op_id = crypto.randomUUID();
  pendingOps.set(key, { signature, op_id });
  return { key, op_id };
}
async function api(path, params = {}, body, givenOpId = '') {
  if (!live) throw Error(readonly);
  let init = {},
    pendingKey = null;
  if (body) {
    const explicit = givenOpId || body.op_id || '';
    const pending = explicit ? { key: null, op_id: explicit } : opIdentity(path, body);
    pendingKey = pending.key;
    init = {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...runtime.headers },
      body: JSON.stringify({ ...body, op_id: pending.op_id }),
    };
  }
  let response;
  try {
    const query = new URLSearchParams(params).toString();
    response = await fetch('/api/' + path + (query ? '?' + query : ''), init);
  } catch {
    throw Error('连不上本机服务，请执行 wm.py open 后重试。');
  }
  const data = await response.json();
  if (!response.ok) throw Error(data.error || '请求失败，请重试。');
  if (pendingKey) pendingOps.delete(pendingKey);
  // 接口的原话编号只用于本机定位，不进入导出的数据。
  function adapt(obj) {
    if (!obj || typeof obj !== 'object') return;
    for (const key of Object.keys(obj)) {
      const name = Object.hasOwn(runtime.fields, key) && runtime.fields[key];
      if (name) {
        obj[name] = obj[key];
        delete obj[key];
      } else adapt(obj[key]);
    }
  }
  adapt(data);
  return data;
}
const post = (path, body) => api(path, {}, body);
async function save(fn) {
  if (writing) return notify('正在保存，请稍等。');
  writing = true;
  try {
    await fn();
  } finally {
    writing = false;
  }
}
async function refresh() {
  view = await api('desk', period);
  reviewData = {};
  if (mirror) await openChapter(chapter);
  else work();
}
async function correct(fields, message = '已保存更正，下次更新时保留。') {
  await save(async () => {
    const result = await post('correction', fields);
    closeAll();
    await refresh();
    notify(
      message,
      fields.action === 'undo'
        ? null
        : () => correct({ action: 'undo', target_op_id: result.op_id }, '已撤销。'),
    );
  });
}
function highlight(s, q) {
  const i = q ? s.toLowerCase().indexOf(q.toLowerCase()) : -1;
  return i < 0
    ? esc(s)
    : esc(s.slice(0, i)) + '<mark>' + esc(s.slice(i, i + q.length)) + '</mark>' + esc(s.slice(i + q.length));
}
function quote(row, q = '', label = '展开前后文') {
  const s = row.msg || row.excerpt || row.full || row.quote || '',
    pos = Math.max(0, s.toLowerCase().indexOf(q.toLowerCase()) - 28);
  const short = (pos ? '…' : '') + s.slice(pos, pos + Math.max(86, q.length + 30)) + '…';
  const text =
    s.length > 100 ? `<details><summary>展开完整原话</summary><p>${highlight(s, q)}</p></details>` : '';
  return `<article class="source"><b>${esc([row.tool || row.agent, row.date].filter(Boolean).join(' · '))}</b><p class="excerpt">${highlight(text ? short : s, q)}</p>${text}${live && row.ref ? btn(label, 'context', esc(row.ref)) : ''}<div></div></article>`;
}
async function context(ref, target) {
  target.innerHTML = '<p>正在查找当时的记录…</p>';
  try {
    const { messages, note } = await api('context', { [refField]: ref, around: 4 });
    target.innerHTML = messages.length
      ? `<div class="context">${note ? `<small>${esc(note)}</small>` : ''}${messages.map((m) => `<p class="${m.highlight ? 'target' : ''}">${esc(m.role === 'user' ? '我' : m.agent || 'AI')}：${m.highlight ? `<mark>${esc(m.msg)}</mark>` : esc(m.msg)}</p>`).join('')}</div>`
      : '<p>未找到这条原话，可能已被排除。</p>';
  } catch (e) {
    target.replaceChildren();
    throw e;
  }
}
function showQuote(row) {
  const d = modal('当时的原话', quote(row) + offline);
  if (live && row.ref) d.querySelector('[data-act=context]').click();
}
function search() {
  const d = modal(
    '搜原话',
    `<search><div class="row"><div><label for="query">关键词</label><input autofocus type="search" id="query"></div><div><label for="filter">AI 工具</label><select id="filter"><option value="">全部工具</option>${DESK_DATA.agents.map((a) => `<option>${esc(a)}</option>`).join('')}</select></div></div></search><p class="muted">${live ? '搜索全部可见原话。' : '这里只能搜索离线摘句，执行 wm.py open 可搜索全部原话。'}</p><div id="matches" role="status"></div><div id="hits"></div>`,
  );
  let seq = 0,
    timer;
  function schedule() {
    const n = ++seq;
    clearTimeout(timer);
    timer = setTimeout(
      () =>
        attempt(async () => {
          if (!d.open) return;
          const q = $('#query').value.trim(),
            agent = $('#filter').value;
          const rows = live
            ? (await api('search', { q, agent })).results
            : view.search_samples.filter(
                (m) => (!agent || agent === m.agent) && m.msg.toLowerCase().includes(q.toLowerCase()),
              );
          if (n !== seq || !d.open) return;
          $('#matches').textContent = rows.length
            ? `找到 ${rows.length} 句${live && rows.length === 40 ? '（仅显示最近 40 句）' : ''}`
            : '没有找到相关记录，请更换关键词。';
          $('#hits').innerHTML = rows.map((r) => quote(r, q, '展开当时前后文')).join('');
        }),
      160,
    );
  }
  $('#query').oninput = $('#filter').onchange = schedule;
  schedule();
}
function sync() {
  modal(
    '手动更新',
    offline +
      `<p>只重新计算上次同步后有变化的事项。已保存的更正不会丢失。</p><p>仅手动同步，不在后台运行。</p>${writable('立即同步变动', 'update', '', 'primary')}<p role="status" id="feedback"></p>`,
  );
}
async function update(i, b) {
  await save(async () => {
    b.disabled = true;
    const f = $('#feedback');
    f.innerHTML = '正在核对变动…<div class="progress waiting"></div>';
    try {
      const r = await post('sync', {});
      stamp(r.synced_at);
      await refresh();
      f.textContent = `重算 ${r.recomputed_stories.length} 件，未变动 ${r.unchanged_stories.length} 件。`;
      b.textContent = '更新完成';
    } catch (e) {
      b.disabled = false;
      f.textContent = e.message;
    }
  });
}
function change(side) {
  if (side === mirror) return;
  stop();
  mirror = side;
  $('#mirror').hidden = !side;
  $('#work').hidden = side;
  $('#tip').hidden = true;
  $('#mode').classList.toggle('right', side);
  $$('#mode button').forEach((b, i) => {
    b.setAttribute('aria-selected', String(!!i === side));
    b.tabIndex = !!i === side ? 0 : -1;
  });
  const panel = side ? $('#mirror') : $('#work');
  panel.classList.remove('paperFlip');
  void panel.offsetWidth;
  panel.classList.add('paperFlip');
  window.scrollTo(0, 0);
  if (side) {
    $('#desk').classList.remove('revealed');
    return openChapter(0);
  }
  document.title = '行动复盘 · 言镜';
  work();
}
function tabs(labels, active, act, title) {
  return `<div class="leaves" role="tablist" aria-label="${title}">${labels.map((s, i) => btn(s, act, i, '', `id="${act}${i}" role="tab" aria-selected="${active === i}" tabindex="${active === i ? 0 : -1}"`)).join('')}</div>`;
}
function choices(labels, index, act) {
  return `<div class="actions">${labels.map((n, i) => btn(esc(n), act, i, i === index ? 'chosen' : 'quiet', `aria-pressed="${i === index}"`)).join('')}</div>`;
}
function modal(title, html, cls = '') {
  const d = document.createElement('dialog');
  d.setAttribute('aria-label', title);
  d.className = cls;
  d.setAttribute('closedby', 'any');
  d.innerHTML = `<div class="dialogTitle"><h1>${esc(title)}</h1>${btn('×', 'close', '', 'close', 'aria-label="关闭"')}</div><section class="content">${html}</section><div role="status" class="notice"></div>`;
  document.body.append(d);
  d.addEventListener('close', () => d.remove(), { once: true });
  if (!('closedBy' in d))
    d.addEventListener('click', (e) => {
      const r = d.getBoundingClientRect();
      if (
        e.target === d &&
        (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
      )
        d.close();
    });
  d.showModal();
  return d;
}
const topD = () => $$('dialog[open]').at(-1),
  closeAll = () =>
    $$('dialog[open]')
      .reverse()
      .forEach((d) => d.close());
function notify(text, undo) {
  let el = topD()?.querySelector('.notice') || $('#toast');
  clearTimeout(el.timeout);
  el.textContent = text;
  if (undo) {
    el.insertAdjacentHTML('beforeend', btn('撤销', 'undo', '', ''));
    el.querySelector('button').onclick = () => {
      el.replaceChildren();
      attempt(undo);
    };
  }
  el.timeout = setTimeout(() => el.replaceChildren(), undo ? 12000 : 4500);
}
function field(name, id, value = '', max = 60) {
  return `<label for="${id}">${name}</label><input id="${id}" name="${id}" value="${esc(value)}" maxlength="${max}" required>`;
}
function val(id) {
  let el = $('#' + id);
  if (!el.value.trim()) {
    el.setCustomValidity('请填写内容');
    el.reportValidity();
    el.oninput = () => el.setCustomValidity('');
    return '';
  }
  return el.value.trim();
}
const actions = {
  ...workActions,
  ...reviewActions,
  close: (i, b) => b.closest('dialog').close(),
  work: () => change(false),
  mirror: () => change(true),
  search,
  sync,
  update,
  context: (i, b) => {
    const el = b.nextElementSibling;
    if (el.hasChildNodes()) {
      el.replaceChildren();
      b.textContent = '展开前后文';
      return;
    }
    b.textContent = '收起前后文';
    return context(b.dataset.i, el);
  },
};
document.addEventListener('click', (e) => {
  const b = e.target.closest('button[data-act]');
  if (!b || b.disabled) return;
  const fn = actions[b.dataset.act];
  if (fn) attempt(() => fn(+b.dataset.i, b));
});
$('#action').onclick = () => (peeled ? compare() : peel());
$('.turn').onclick = peel;
$('#restore').onclick = () => {
  peeled = false;
  work();
  $('#desk').classList.add('filmBack');
  $('#action').focus();
};
if (!live) {
  $('.readonly').hidden = false;
  $('.readonly').textContent = readonly;
  $('#subtitle').textContent = '离线只读版';
}
stamp(view.synced_at);
work();
document.addEventListener('keydown', (e) => {
  if (e.isComposing || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === '/' && !topD()) {
    e.preventDefault();
    search();
    return;
  }
  let parent = e.target.closest('[role=tablist]');
  if (!parent) return;
  const buttons = [...parent.querySelectorAll('[role=tab]')],
    i = buttons.indexOf(e.target),
    k = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: buttons.length - 1 }[e.key];
  if (k === undefined) return;
  e.preventDefault();
  let b = buttons[(k + buttons.length) % buttons.length];
  b.click();
  if (b.isConnected) b.focus();
});
