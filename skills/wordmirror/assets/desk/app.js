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
let syncedAt;
function stamp(time) {
  syncedAt = time;
  $('#stamp').textContent = (time ? `上次更新：${new Date(time).toLocaleDateString('zh-CN')} · ` : '') + '仅手动同步';
}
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
    body[runtime.letterKey] ??
    body.idea_id ??
    body.story_id ??
    body.source_story_id ??
    body.target_story_id ??
    body.target_op_id ??
    body.target_id ??
    body.tool ??
    body.line ??
    body.title ??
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
  let init = path === 'public/draft' ? { headers: runtime.headers } : {},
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
// 报告不随行动页日期切换；手动更新之后不接受更早发出的请求。
let report = DESK_DATA.report?.has_report ? DESK_DATA.report : null,
  reportVersion = 0;
async function loadReport() {
  const version = ++reportVersion;
  const data = await api('report');
  if (version !== reportVersion) return;
  report = data.has_report ? data : null;
}
async function refresh(syncReport = false) {
  const [next] = await Promise.all([api('desk', period), syncReport && loadReport()]);
  view = next;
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
function reportEdit(kind, fields) {
  return save(async () => {
    const result = await post('report/' + kind, fields);
    const undo = kind === 'undo' ? null : () => reportEdit('undo', { target_op_id: result.op_id });
    closeAll();
    stop();
    try {
      await refresh(true);
    } catch {
      notify((undo ? '已保存' : '已撤销') + '，请刷新页面查看。', undo);
      return;
    }
    notify(undo ? '已保存 ·' : '已撤销。', undo);
  });
}
// 表单就放在被改的文字旁，取消时把焦点还给原来的按钮。
function editHere(button, slot, fields, submit, label = '保存') {
  const previous = slot.querySelector('form');
  if (previous) {
    previous.reset();
    if (previous.getAttribute('aria-label') === button.textContent) return;
  }
  const form = document.createElement('form');
  form.className = 'amend';
  form.method = 'post';
  form.setAttribute('aria-label', button.textContent);
  form.innerHTML = fields + `<div class="actions"><button type="submit" class="primary">${label}</button><button type="reset" class="quiet">取消</button></div><div role="alert"></div>`;
  button.setAttribute('aria-expanded', 'true');
  form.onreset = () => {
    form.remove();
    button.setAttribute('aria-expanded', 'false');
    button.focus();
  };
  form.onkeydown = (e) => {
    if (!e.isComposing && e.key === 'Escape') {
      e.preventDefault();
      form.reset();
    }
  };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const error = form.querySelector('[role=alert]');
    const data = new FormData(form);
    for (const [name, value] of data) {
      data.set(name, value.trim());
      if (form.elements.namedItem(name).required && !value.trim()) {
        error.textContent = '请填写内容。';
        form.elements.namedItem(name).focus();
        return;
      }
    }
    error.textContent = '';
    const send = form.querySelector('[type=submit]');
    send.disabled = true;
    try {
      await submit(Object.fromEntries(data));
    } catch (err) {
      error.textContent = err.message;
    } finally {
      send.disabled = false;
    }
  };
  slot.append(form);
  form.elements[0].focus();
}
function lineState({status}) {
  if (status === '已经收线') return '已完成';
  if (status === '没了下文' || status.includes('准备')) return '已搁置';
  return status === '还在走' ? '进行中' : status;
}
function lineTools(item, i = '') {
  if (!live || item.promise_only) return '';
  // 只有已有主线能直接改状态，其他事项补记成果后才会成为主线。
  const known = item.source === 'report' || view.report?.lines.some((line) => line.title === item.title);
  return `<div class="lineTools"><div class="actions">${known ? btn('改状态', 'lineStatus', i, 'pencil') : ''}${btn('补记一条结果', 'addResult', i, 'pencil')}</div></div>`;
}
function amendLine(i, button) {
  const item = mirror ? story() : objects()[i];
  const slot = button.closest('.lineTools');
  const add = button.dataset.act === 'addResult';
  if (add) {
    const today = dayAfter(0);
    const when = !mirror && view.span.to < today ? view.span.to : today;
    editHere(button, slot, field('你做成了什么？', 'resultTitle', '', 200) +
      `<label for="resultDay">完成日期</label><input id="resultDay" name="date" type="date" max="${today}" value="${esc(when)}" required>`,
      ({resultTitle, date}) => reportEdit('line', {line: item.title, title: resultTitle, kind: 'done', date}));
  } else {
    const states = ['进行中', '已完成', '已搁置'];
    const current = lineState(item);
    editHere(button, slot, `<label for="lineState">主线状态</label><select name="status" id="lineState">${states.map((s) =>
      `<option ${s === current ? 'selected' : ''}>${s}</option>`).join('')}</select>`,
      ({status}) => reportEdit('line', {title: item.title, status}));
  }
}
function sourceDay(row, short = false) {
  const approx = row.date_confidence && row.date_confidence !== 'exact';
  const label = row.date_label || (row.date ? (approx ? '约 ' : '') + row.date : '');
  return short ? label.replace(/\d{4}-(\d\d)-(\d\d)$/, '$1.$2') : label;
}
function sourceLine(row, short = false) {
  return [row.tool || row.agent, sourceDay(row, short)].filter(Boolean).map(print).join(' · ');
}
function quote(row) {
  const s = plain(row.msg || row.excerpt || row.full || row.quote || '');
  const short = s.slice(0, 86) + '…';
  const text =
    s.length > 100 ? `<details><summary>展开完整原话</summary><p>${esc(s)}</p></details>` : '';
  return `<article class="source"><b>${sourceLine(row)}</b><p class="excerpt">${esc(text ? short : s)}</p>${text}${live && row.ref ? btn('展开前后文', 'context', esc(row.ref)) : ''}<div></div></article>`;
}
async function context(ref, target, excerpt = '') {
  if (!excerpt) target.innerHTML = '<p>正在查找当时的记录…</p>';
  try {
    const { messages, note, order_uncertain } = await api('context', { [refField]: ref, around: 4 });
    const uncertain = order_uncertain || messages.some((m) => m.order_uncertain === true);
    const drawer = target.closest('.quoteDrawer');
    const hint = uncertain ? '较早记录缺少精确时间顺序，相邻问答仅供参考' : note;
    const turns = messages.map((m) => {
      const person = m.role === 'user' ? (drawer ? '当时的你' : '你') : (drawer ? 'AI 回复' : 'AI');
      const label = [person, m.date_label].filter(Boolean).map(print).join(' · ');
      const text = plain(m.msg).replace(/\r\n?/g, '\n');
      let content = esc(text);
      if (m.highlight) {
        const at = excerpt ? text.indexOf(excerpt) : -1;
        content = at < 0 ? `<mark>${content}</mark>` :
          `${esc(text.slice(0, at))}<mark>${esc(excerpt)}</mark>${esc(text.slice(at + excerpt.length))}`;
      }
      return `<p class="${m.highlight ? 'target excerpt' : ''}"><b>${label}</b><span>${content}</span></p>`;
    });
    if (messages.length) {
      target.innerHTML = `<div class="context">${turns.join('')}${hint ? `<small>${print(hint)}</small>` : ''}</div>`;
    } else {
      const missing = '<small>未找到这条原话，可能已被排除。</small>';
      if (excerpt) target.insertAdjacentHTML('beforeend', missing);
      else target.innerHTML = missing;
    }
  } catch (e) {
    if (!excerpt) target.replaceChildren();
    throw e;
  }
}
function showQuote(row) {
  const tool = plain(row.tool || row.agent) || '原话记录';
  const text = plain(row.msg || row.excerpt || row.full || row.quote).replace(/\r\n?/g, '\n');
  const d = modal('当时的原话', `<div class="quoteDate"><time>${print(sourceDay(row))}</time><b>${esc(tool)}</b></div>
    <div class="dialogue"><p class="excerpt"><mark>${esc(text)}</mark></p></div>
    ${live ? '' : '<small>本机打开可展开完整前后文</small>'}`, 'quoteDrawer');
  if (live && row.ref) return context(row.ref, d.querySelector('.dialogue'), text);
}
// 报告正文只按文字排版，不执行其中的链接或标记。
const displayText = (text) => String(text ?? '')
  .replace(/https?:\/\/[^\s「」。，；）)]+/gi, '〔链接已隐藏〕')
  .replace(/\b(?:[ua]_[\w-]+|[cm]-\d+|C[01]\d)\b/g, '');
const plain = (text) => displayText(text).trim();
const print = (text) => esc(plain(text));
function citation({ text, date, tool }) {
  if (!text) return '';
  const caption = [date, tool].filter(Boolean).map(print).join(' · ');
  return `<figure class="citation"><blockquote>“${print(text)}”</blockquote>${caption ? `<figcaption>${caption}</figcaption>` : ''}</figure>`;
}
// 画像、时间轴和工具对照里的原话仍在段落中，按原顺序分开排。
const dated = /「([^」\n]+)」[（(]\s*(\d{4}-\d\d-\d\d)(?:\s*[，,]\s*([^）)]+))?\s*[）)]|(\d{4}-\d\d-\d\d)\s*(?:你说|[（(]([^）)]+)[）)])?\s*「([^」\n]+)」(?:\s*[（(]\s*(?:\d{4}-\d\d-\d\d\s*[，,]\s*)?([^）)]+)\s*[）)])?/g;
function prose(text) {
  return plain(text).split('\n').map((line) => {
    line = line.replace(/^[-+>•]\s+|\*\*/g, '').trim();
    const paragraph = (s) => s && !/^[：:，。；—\s]+$/.test(s) ? `<p>${esc(s)}</p>` : '';
    let html = '', at = 0;
    for (const m of line.matchAll(dated)) {
      html += paragraph(line.slice(at, m.index)) + citation({text: m[1] || m[6], date: m[2] || m[4], tool: m[3] || m[5] || m[7]});
      at = m.index + m[0].length;
    }
    return html + paragraph(line.slice(at));
  }).join('');
}
function readingSection(title, lines) {
  const body = lines.map(prose).join('');
  return body ? `<section class="readingSection"><h2>${title}</h2>${body}</section>` : '';
}
const question = (text) => text ? `<p class="question">${print(text)}</p>` : '';
function readNote() {
  const d = modal('画像与短笺', tabs(['给现在的你', '你是谁', '说话算数'], 0, 'leaf', '画像与短笺') +
    '<article role="tabpanel" tabindex="0"></article>', 'notebook');
  d.report = report;
  leaf(0, d.querySelector('[role=tab]'));
}
function leaf(i, button) {
  const d = button.closest('dialog'), panel = d.querySelector('[role=tabpanel]');
  d.querySelectorAll('[role=tab]').forEach((b) => {
    b.setAttribute('aria-selected', String(b === button));
    b.tabIndex = b === button ? 0 : -1;
  });
  panel.setAttribute('aria-labelledby', button.id);
  const { note, portrait, promises } = d.report;
  if (i === 0) {
    panel.innerHTML = (note.title ? `<h2>${print(note.title)}</h2>` : '') + note.quotes.map(citation).join('') +
      prose(note.body) + question(note.question) || empty('这次没有留下短笺。');
  } else if (i === 1) {
    panel.innerHTML = (portrait.one_liner ? `<h2>${print(portrait.one_liner)}</h2>` : '') +
      readingSection('基本情况', portrait.basics) + readingSection('你的脾气与红线', portrait.rules) +
      readingSection('跟你合作最顺的方式', portrait.best_way) + readingSection('这版改了上一版什么', portrait.revisions) ||
      empty('还没有整理出你的画像。');
  } else {
    panel.innerHTML = promises.length ? '<h2>还没办完的承诺</h2>' + promises.map((p) =>
      `<section class="record"><h3>${print(p.text)}</h3><small>${print([p.proj, p.date, `已过 ${p.days_open} 天`].filter(Boolean).join(' · '))}</small>${citation({text: p.ref, date: p.date})}</section>`).join('') : empty('没有尚未办完的承诺。');
  }
  d.scrollTop = 0;
  button.focus();
}
function sync() {
  const lastUpdate = syncedAt ? `<p>上次同步：${esc(new Date(syncedAt).toLocaleString('zh-CN'))}</p>` : '';
  modal(
    '手动更新',
    offline + lastUpdate +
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
      await refresh(true);
      f.textContent = `重算 ${r.recomputed_stories.length} 件，未变动 ${r.unchanged_stories.length} 件。`;
      b.textContent = '更新完成';
    } catch (e) {
      b.disabled = false;
      f.textContent = e.message;
    }
  });
}
function change(side, start = 0) {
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
  if (!side) $('#mirror').classList.remove('focused');
  if (start !== 5) panel.classList.add('paperFlip');
  window.scrollTo(0, 0);
  if (side) {
    $('#desk').classList.remove('revealed');
    return openChapter(start, start === 5);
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
  lineStatus: amendLine,
  addResult: amendLine,
  close: (i, b) => b.closest('dialog').close(),
  work: () => change(false),
  mirror: () => change(true),
  readLetters: async () => {
    letterId = undefined;
    await change(true, 5);
    if (mirror && chapter === 5) $('.post h1')?.focus({ preventScroll: true });
  },
  readNote,
  leaf,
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
  const b = e.target.closest('button[data-act], [role=button][data-act]');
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
const reportReady = live && attempt(async () => {
  await loadReport();
  drawNote();
});
document.addEventListener('keydown', (e) => {
  if (e.isComposing || e.altKey || e.ctrlKey || e.metaKey) return;
  const actBtn = e.target.closest('[role=button][data-act]');
  if (actBtn && (e.key === 'Enter' || e.key === ' ')) {
    e.preventDefault();
    actBtn.click();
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
