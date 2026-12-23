const presets = [
  ['近 7 天', '7d'],
  ['近 30 天', '30d'],
  ['本月', 'month'],
  ['近 90 天', '90d'],
  ['今年', 'year'],
  ['全部', 'all'],
];
const objects = () => [...view.shipped_objects, ...view.unshipped_objects, ...view.overflow_objects];
const plans = () => view.bets.filter((p) => p.status === 'active');
const holds = () => view.freezes.filter((p) => p.status === 'paused');
const activity = (o) => `推进 ${o.progress_count} 次 · 准备 ${o.prep_count} 次`;
const countsFor = (o) => `做成 ${o.shipped_count} 件 · ${activity(o)}`;
let coverRequest = 0;
function drawLetterStrip() {
  const count = live ? view.letter_count : DESK_DATA.letters.length;
  const latest = live ? view.mailCover : DESK_DATA.letters[0];
  $('.letterStrip').hidden = !count;
  const preview = $('#letterPreview');
  preview.replaceChildren();
  if (count && latest) {
    const kind = latest.kind === 'annual' ? '年度来信' : '阶段来信';
    preview.innerHTML = `<strong>${esc(latest.date.slice(0, 4))} ${kind}</strong> · ${print(latest.title)}`;
  } else if (count) preview.textContent = '收藏的来信';
  if (!live || !count || latest || view.loadingCover) return;
  // 首页只取最新信题，打开信箱再读正文。切换日期后丢弃旧请求。
  const current = view, n = ++coverRequest;
  current.loadingCover = true;
  attempt(async () => {
    try {
      const cover = await api('mail-preview', { cover: 1 });
      if (view !== current || n !== coverRequest) return;
      view.letter_count = cover.count;
      view.mailCover = cover;
      drawLetterStrip();
    } finally {
      current.loadingCover = false;
    }
  });
}
function drawNote() {
  const strip = $('.noteStrip');
  strip.hidden = !report;
  strip.querySelector('span').textContent = plain(report?.note.title || '');
  drawLetterStrip();
}
function work() {
  drawNote();
  const { span, meta, headline } = view;
  const label = presets.find((p) => p[1] === view.range)?.[0] || '这段时间';
  const date = (s) => s.slice(5).replace('-', '.');
  $('#desk').classList.toggle('revealed', peeled);
  $('#desk').classList.remove('filmBack');
  $('#lead').textContent = label + (peeled ? '，做成了' : '，和 AI 聊了');
  $('#num').textContent = peeled ? headline.shipped_count : meta.message_count;
  $('#unit').textContent = peeled ? '件事' : '次';
  $('.number').classList.toggle('wide', $('#num').textContent.length > 3);
  $('.period').innerHTML =
    `<div id="ranges">${btn(`${esc(date(span.from))} — ${esc(date(span.to))} ▾`, 'range', '', '', 'aria-haspopup="dialog"')}</div><small>${label} · ${meta.message_count} 次对话</small>`;
  const list = objects();
  function piece(o) {
    const recent = o.last_date.slice(0, 4) === span.to.slice(0, 4) ? date(o.last_date) : o.last_date;
    const summary = /^(?:推进 \d+ 次，准备 \d+ 次。|.*(?:推进|准备) \d+ 次，最近在 \d\d-\d\d。)$/.test(o.summary) ? '' : o.summary;
    return btn(
      `${art(o)}<b>${print(o.title)}</b><small>做成 ${o.shipped_count} 件 · 最近 ${print(recent)}</small><span class="tally">${activity(o)}</span>` +
        (o.status === '已搁置' ? '<span>已搁置</span>' : '') + (summary ? `<span>${print(summary)}</span>` : ''),
      'piece',
      list.indexOf(o),
      'piece',
    );
  }
  function shelf(arr, done) {
    return `<section class="shelf ${done ? '' : 'unfinished'}"><h2>${done ? '已完成' : '进行中'}（${done ? headline.shipped_count : headline.in_progress_count} 件）</h2><div class="objects" style="--n:${Math.min(arr.length || 1, 6)}">${arr.map(piece).join('') || '<p class="muted">这一栏暂时没有记录。</p>'}</div></section>`;
  }
  const ok = view.shipped_objects,
    no = view.unshipped_objects;
  $('.under').innerHTML =
    `<div class="shelves ${ok.length + no.length === 6 ? 'one-row' : ''}" style="--cols:${ok.length || 1}fr ${no.length || 1}fr">${shelf(ok, true) + shelf(no, false)}</div>` +
    (view.overflow_total
      ? `<details><summary>另有 ${view.overflow_total} 件，展开看其中 ${view.overflow_objects.length} 件</summary><div class="objects" style="--n:4">${view.overflow_objects.map(piece).join('')}</div></details>`
      : '');
  $('.under').inert = !peeled;
  $('#film').hidden = peeled;
  $('#film').classList.remove('peeling');
  $('#restore').hidden = !peeled;
  $('#action span').textContent = peeled ? '选两件对比' : '去掉准备，看真结果';
  $('#action').disabled = peeled && list.length < 2;
  $('.hint').textContent =
    !meta.message_count && !list.length
      ? '这段时间还没有记录，试试其他日期。'
      : peeled
        ? live
          ? '点任意一件查看原话，有误的地方可直接更正。'
          : '点任意一件查看原话。'
        : '这些准备之后，哪些事已经完成？';
  $('#tip').hidden = true;
  drawWords();
  drawTools();
}
function pickRange() {
  const input = (id, name, date) =>
    `<div><label for="${id}">${name}</label><input type="date" id="${id}" value="${esc(date)}"></div>`;
  const picker = modal(
    '选择日期区间',
    `<div class="quick">${presets.map(([name, key], i) => btn(name, 'preset', i, '', `aria-pressed="${view.range === key}"`)).join('')}</div>` +
      (live
        ? `<div class="dates">${input('start', '开始日期', view.span.from) + input('end', '结束日期', view.span.to)}</div>${btn('应用日期区间', 'apply', '', 'primary')}
          <p role="status" id="pendingRange"></p><p><a href="${esc(runtime.exportUrl + '?' + new URLSearchParams(period))}" download aria-label="导出当前区间的离线版" aria-describedby="copyScope pendingRange"><span id="copyScope">保存私人工作台副本（含全部预设时段、复盘与可见来信）</span></a></p>`
        : offline),
    'picker',
  );
  if (live) picker.addEventListener('input', () => {
    const changed = $('#start').value !== view.span.from || $('#end').value !== view.span.to;
    $('#pendingRange').textContent = changed ? '新日期还没应用。想把这段时间也存进副本，请先点「应用日期区间」。' : '';
  });
}
async function applyRange(next) {
  const d = topD();
  if (next.from !== undefined) {
    if (!next.from || !next.to) return notify('请填写有效的开始日期和结束日期。');
    if (next.from > next.to) return notify('开始日期不能晚于结束日期，请再选一下。');
  }
  const data = live ? await api('desk', next) : { ...DESK_DATA, ...DESK_DATA.periods[next.window] };
  if (!d.open) return;
  period = next;
  view = data;
  peeled = false;
  d.close();
  work();
  $('#ranges button').focus();
}
function evidence(i) {
  const o = objects()[i];
  const kinds = { done: '做成', progress: '推进', prep: '准备' };
  const events = [...o.milestones].sort((a, b) => a.date.localeCompare(b.date)).map((m) => `<li><time>${print(m.date)}</time> · ${kinds[m.kind]}　${print(m.title)}</li>`);
  modal(
    plain(o.title),
    `<div class="modalArt">${art(o)}</div><h2>${print(o.title)} · ${print(lineState(o))}</h2><p class="small">最近 ${print(o.last_date)} · ${countsFor(o)}</p>${lineTools(o, i)}` +
      `<p>${print(o.summary)}</p>` +
      (events.length ? `<h3>这段时间的进展</h3><ol class="results">${events.join('')}</ol>` : '') +
      `${o.sources.map((r) => quote(r)).join('') || '<p>这件事还没有关联原话。</p>'}<div class="actions">${o.promise_only ? '' : writable('移出结果', 'remove', i) + writable('修改总结', 'rewrite', i)}</div><div id="patch"></div>` +
      offline,
  );
}
function dayAfter(days) {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, '0')).join('-');
}
const dueField = (label = '复查日期') =>
  `<label for="due">${label}</label><input type="date" id="due" min="${dayAfter(0)}" value="${dayAfter(7)}" required>`;
function candidates(plan) {
  const list = plan ? view.suggestions?.plan_candidates : view.suggestions?.hold_candidates;
  if (!live || !list?.length) return `<p>${plan ? '暂无进行中的计划。' : '暂无暂缓事项。'}</p>`;
  const labels = plan ? {promise: '还没办完的承诺', line: '还在推进'} : {promise: '已过期的承诺', line: '还没下文'};
  return `<p class="muted">${plan ? '想先做哪一件？' : '哪些事可以晚点再看？'}确认后才会加入。</p>` + list.map((item, i) =>
    `<article class="record candidate"><div><small>${labels[item.source]}</small><h3>${print(item.title)}</h3></div>${plan ? btn('一键转入计划', 'pickPlan', i) : btn('一键暂缓', 'pickHold', i)}</article>`).join('');
}
function planForm(title = '', idea = null, suggested = false) {
  const d = modal(
    idea ? '转入当前计划' : '新建计划',
    field('要做什么', 'task', title, 200) +
      (suggested ? '' : field('第一步', 'step', '', 200)) +
      field('怎样算完成？', 'proof', '', 200) +
      (idea ? '' : field('什么情况下停下来？', 'pause', '到期没有拿出成果就先停下复盘。', 200)) +
      dueField('截止日期') +
      btn('确认加入当前计划', 'addPlan', '', 'primary'),
  );
  if (idea) {
    $('#task').readOnly = true;
    d.ideaId = idea.idea_id;
  }
}
async function addPlan() {
  const title = val('task'),
    step = $('#step') ? val('step') : '',
    proof = val('proof'),
    due = val('due');
  if (!title || ($('#step') && !step) || !proof || !due || !$('#due').reportValidity()) return;
  const idea_id = topD().ideaId;
  if (idea_id)
    return correct(
      { action: 'shelved_promote', idea_id, step, proof, due },
      '已加入当前计划，可在行动页查看。',
    );
  const stop = val('pause');
  if (stop)
    return record(
      'bet',
      { action: 'add', title, first_ship: step, win_criteria: proof, stop_criteria: stop, deadline: due },
      '已加入当前计划。',
    );
}
function showPlans() {
  const past = view.bets.filter((p) => p.status !== 'active');
  modal(
    `当前计划 · ${plans().length} 件`,
    offline +
      writable('＋ 新建计划', 'new', '', 'primary') +
      plans()
        .map(
          (p, i) =>
            `<article class="record ${p.overdue ? 'late' : ''}"><h2>${esc(p.title)}</h2>${p.first_ship ? `<p>下一步：${esc(p.first_ship)}</p>` : ''}<p>完成标准：${esc(p.win_criteria)}</p><p>暂停条件：${esc(p.stop_criteria)}</p><p>复查日期：${esc(p.deadline)} ${p.overdue ? '<strong>已到期，请确认结果</strong>' : ''}</p>${writable('记录结果', 'settle', i)}</article>`,
        )
        .join('') +
      (!plans().length ? candidates(true) : '') +
      past
        .map(
          (p) =>
            `<article class="record"><b>${esc(p.title)} · ${{ continue: '继续做', pivot: '换方向', dropped: '已放下' }[p.status]}</b><p>${esc(p.result)}</p></article>`,
        )
        .join(''),
    'drawer',
  );
}
function settle(i) {
  modal(
    '记录结果',
    field('实际结果', 'result', '', 500) +
      '<label for="outcome">接下来</label><select id="outcome"><option value="continue">继续做</option><option value="pivot">换方向</option><option value="drop">彻底放下</option></select>' +
      btn('保存结果', 'finish', i, 'primary'),
  );
}
function showHolds() {
  modal(
    `暂缓清单 · ${holds().length} 件`,
    offline +
      writable('＋ 新建暂缓事项', 'newHold', '', 'primary') +
      (holds()
        .map(
          (p, i) =>
            `<article class="record"><h2>${esc(p.title)}</h2><p>${esc(p.until)} 复查 · ${p.due ? '已到期' : '暂停中'}</p><div class="actions">${writable('恢复', 'recover', i) + writable('彻底放下', 'drop', i)}</div></article>`,
        )
        .join('') || candidates(false)),
    'drawer',
  );
}
function holdForm(title = '') {
  modal(
    '新建暂缓事项',
    field('暂缓事项', 'holdTitle', title, 200) +
      dueField() +
      btn('确认加入暂缓清单', 'addHold', '', 'primary'),
  );
}
function record(path, fields, message) {
  return save(async () => {
    await post(path, fields);
    closeAll();
    await refresh();
    notify(message);
  });
}
function idea() {
  const d = modal(
    '新想法评估',
    live
      ? `<div class="bar"><b>用三分钟核对历史记录，再决定是否开始。</b><span id="timer" role="timer">03:00</span></div>${field('新想法', 'thought', '', 200)}${btn('查看历史记录', 'check', '', 'primary')}<div id="verdict"></div>`
      : offline,
  );
  if (!live) return;
  const end = Date.now() + 180000;
  const clock = setInterval(() => {
    const s = Math.max(0, Math.ceil((end - Date.now()) / 1000));
    d.querySelector('#timer').textContent = s
      ? `0${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
      : '三分钟已到';
    if (!s) clearInterval(clock);
  }, 500);
  d.onclose = () => clearInterval(clock);
  $('#thought').oninput = () => $('#verdict').replaceChildren();
}
async function gate() {
  const el = $('#thought'),
    idea = val('thought');
  if (!idea) return;
  const r = await post('gate', { idea });
  if (!el.isConnected || idea !== el.value.trim()) return;
  const list = (rows) => rows.map((p) => esc(p.title || p.text)).join('、') || '没有';
  $('#verdict').innerHTML =
    `<h2 class="blue">${r.history_samples.length || r.promises.length ? '以前提过类似的事，先看看进展。' : '没有找到相似的原话或承诺。'}</h2><p>当前计划：${list(r.active_bets)}</p><p>暂缓事项：${list(r.paused_freezes)}</p><p>相关承诺：${list(r.promises)}</p>${r.history_samples.map((m) => quote(m)).join('')}<div class="actions">${btn('加入暂缓清单', 'shelve', '', 'primary') + btn('加入当前计划', 'allow')}</div>`;
}
const scenes = ['通用习惯', '编程偏好', '写作风格', '公开名片'],
  sceneKeys = ['general', 'coding', 'writing', 'public'],
  privateScenes = sceneKeys.slice(0, 3);
let scene = 0,
  memories,
  sceneSeq = 0;
const cards = () => memories.scenes[sceneKeys[scene]] || [];
async function memory() {
  const d = modal('AI 记忆卡', '<div id="memory">正在读取…</div>', 'wide');
  const token = ++sceneSeq;
  if (!live) {
    memories = view.memory;
    if (d.open) renderMemory();
    return;
  }
  const views = await Promise.all(privateScenes.map((key) => api('memory', { scene: key })));
  if (!d.open || token !== sceneSeq) return;
  memories = { scenes: {} };
  privateScenes.forEach((key, i) => (memories.scenes[key] = views[i].scenes[key] || []));
  renderMemory();
  if (scene === 3) {
    const data = await api('memory', { scene: 'public' });
    if (!d.open || token !== sceneSeq || scene !== 3) return;
    memories.scenes.public = data.scenes.public || [];
    renderMemory();
  }
}
async function draftCard(i, button) {
  const slot = button.parentElement;
  const { public_draft } = await api('public/draft');
  if (!slot.isConnected) return;
  if (!public_draft) return workActions.scene(3);
  editHere(button, slot, `<label for="publicText">只留下你愿意公开的话</label><textarea name="text" id="publicText" rows="6" maxlength="1000" required>${esc(public_draft)}</textarea>`,
    ({ text }) => save(async () => {
      await post('public/save', { text, confirmed: true });
      if (!slot.isConnected) return;
      await workActions.scene(3);
      notify('已保存到公开名片。');
    }), '确认保存到公开名片');
}
function renderMemory() {
  const pub = scene === 3,
    loading = pub && live && !memories.scenes.public;
  $('#memory').innerHTML =
    `<div class="bar"><span class="small">换用新 AI 工具时，只带走勾选的习惯。</span><div class="actions">${btn('下载打码文本', 'md') + btn('复制所选内容', 'copy', '', 'primary')}</div></div>${tabs(scenes, scene, 'scene', '合作场景')}<div role="tabpanel" aria-labelledby="scene${scene}">${pub ? `<p class="lock suggest">${icon('M4 10H20V22H4ZM7 10V6A5 5 0 0 1 17 6V10M12 15V18')}<b>${live && !loading && !cards().length ? '草稿只用通用示例，不会读取私人笔记。' : '独立只读名片，绝不包含私人笔记、复盘信和未打码原话。'}</b></p>` : offline + writable('＋ 新增', 'addMemory')}${
      loading
        ? '<p class="muted">正在读取公开名片…</p>'
        : cards()
            .map(
              (m, i) =>
                `<article class="memory"><label class="${m.dismissed ? 'crossed' : ''}"><input type="checkbox" data-check="${i}" ${m.enabled && !m.dismissed ? 'checked' : ''} ${pub || m.dismissed || !live ? 'disabled' : ''}>${esc(m.text)}</label>${pub ? '' : `<div class="bar">${m.sources?.refs?.length ? btn(`来自 ${m.sources.refs.length} 条原话`, 'refs', i, 'quiet') : ''}<div class="actions">${writable('修改', 'edit', i) + writable(m.dismissed ? '恢复' : '划掉', 'cut', i)}</div></div>`}</article>`,
            )
            .join('') || (pub ? `<div class="publicDraft">${live ? btn('生成去隐私草稿', 'draftCard', '', 'primary') : '<p>还没有公开名片。</p>' + offline}</div>` : '<p>还没有可用的记忆卡。</p>')
    }</div>`;
  $$('[data-check]').forEach(
    (el) =>
      (el.onchange = () => {
        const on = el.checked;
        el.checked = !on;
        attempt(() => modify(+el.dataset.check, 'toggle', { enabled: on }));
      }),
  );
}
async function modify(i, action, extra = {}) {
  const key = sceneKeys[scene],
    items = cards(),
    d = $('#memory');
  if (key === 'public') return;
  return save(async () => {
    const card = await post('memory', { action, scene: key, card_id: items[i]?.card_id, ...extra });
    if (action === 'add') items.push(card);
    else items[i] = card;
    if (!d.isConnected) return;
    if (topD() !== d.closest('dialog')) topD()?.close();
    renderMemory();
    notify('记忆卡已更新。');
  });
}
function editMemory(i = -1) {
  modal(
    i < 0 ? '新增记忆' : '修改记忆',
    field('改成你习惯的说法', 'entry', cards()[i]?.text, 500) + btn('保存修改', 'saveMem', i, 'primary'),
  );
}
async function exportCard(copy) {
  const key = sceneKeys[scene],
    title = scenes[scene];
  const selected = cards().filter((m) => m.enabled && !m.dismissed);
  if (!selected.length) return notify('请至少勾选一条。');
  const text = live
    ? (await api('memory/export', { scene: key })).markdown
    : '# ' + title + '\n\n' + selected.map((m) => '- ' + m.text.split('\n').join('\n  ')).join('\n') + '\n';
  const d = modal(
    '打码预览',
    `<p>请核对要带走的内容。</p><pre class="md">${esc(text)}</pre>${btn(copy ? '确认复制' : '确认下载 .md', 'confirm', '', 'primary')}`,
  );
  d.querySelector('[data-act=confirm]').onclick = async () => {
    if (!copy) {
      download(new Blob([text], { type: 'text/markdown;charset=utf-8' }), title + '.md');
      return notify('已开始下载。');
    }
    try {
      await navigator.clipboard.writeText(text);
      notify('复制成功。');
    } catch {
      const r = document.createRange();
      r.selectNodeContents(d.querySelector('pre'));
      const sel = getSelection();
      sel.removeAllRanges();
      sel.addRange(r);
      notify('已选好文字，请手动复制。');
    }
  };
}
const workActions = {
  range: pickRange,
  preset: (i) => applyRange({ window: presets[i][1] }),
  apply: () => applyRange({ from: $('#start').value, to: $('#end').value }),
  prep: (i) => showQuote(view.prep_items[i]),
  piece: evidence,
  remove: (i) => correct({ action: 'exclude_result', item_id: objects()[i].id }),
  rewrite: (i) => {
    $('#patch').innerHTML =
      field('一句话说清结果', 'summary', objects()[i].summary, 300) + btn('记住更正', 'rename', i, 'primary');
    $('#summary').focus();
  },
  rename: (i) => {
    const summary = val('summary');
    if (summary) return correct({ action: 'edit_summary', item_id: objects()[i].id, summary });
  },
  plans: showPlans,
  pickPlan: (i) => planForm(view.suggestions.plan_candidates[i].title, null, true),
  pickHold: (i) => holdForm(view.suggestions.hold_candidates[i].title),
  draftCard,
  new: () => planForm(),
  addPlan,
  settle,
  finish: (i) => {
    const result = val('result');
    if (result)
      return record(
        'bet',
        { action: 'settle', id: plans()[i].id, result, outcome: $('#outcome').value },
        '已记录结果。',
      );
  },
  holds: showHolds,
  newHold: () => holdForm(),
  addHold: () => {
    const title = val('holdTitle');
    if (title && $('#due').reportValidity())
      return record('freeze', { action: 'add', title, until: val('due') }, '已加入暂缓清单。');
  },
  recover: (i) => record('freeze', { action: 'status', id: holds()[i].id, status: 'woken' }, '已恢复。'),
  drop: (i) => record('freeze', { action: 'status', id: holds()[i].id, status: 'dropped' }, '已放下这件事。'),
  idea,
  check: gate,
  shelve: () => holdForm(val('thought')),
  allow: () => planForm(val('thought')),
  memory,
  scene: (i) => {
    scene = i;
    const token = ++sceneSeq;
    renderMemory();
    $('#scene' + i)?.focus();
    if (live && i === 3) {
      return api('memory', { scene: 'public' }).then((data) => {
        if (token !== sceneSeq || scene !== 3 || !$('#memory')) return;
        memories.scenes.public = data.scenes.public || [];
        renderMemory();
        $('#scene3')?.focus();
      });
    }
  },
  addMemory: () => editMemory(),
  edit: (i) => editMemory(i),
  saveMem: (i) => {
    const text = val('entry');
    if (text) return modify(i, i < 0 ? 'add' : 'edit', { text });
  },
  cut: (i) => modify(i, cards()[i].dismissed ? 'restore' : 'dismiss'),
  refs: (i) =>
    modal(
      '记忆来源',
      cards()
        [i].sources.refs.map((ref) => quote({ ref }))
        .join(''),
    ),
  copy: () => exportCard(true),
  md: () => exportCard(false),
};
const slots = [
  ['bold', 5, 15, 3.7, -3, 5, 8, 6.5, 'line'],
  ['mid', 37, 14, 3.02, 1.5, 51, 8, 5.1],
  ['low', 69, 15, 2.24, -3, 57, 19, 4.65],
  ['bold', 31, 33, 3.9, -2, 6, 19, 5.4, 'ring'],
  ['low', 7, 32, 2.16, 1.6, 5, 30, 4.36],
  ['mid', 70, 34, 2.82, 2.7, 46, 30, 5.54],
  ['mid', 5.5, 52, 3.29, 0.6, 7, 41, 5.74],
  ['bold', 60, 51, 3.71, -2, 5, 52, 5.51, 'line'],
  ['low', 5, 71, 2.28, -3, 54, 52, 4.15],
  ['bold', 27.5, 70, 3.54, 1.6, 5, 63, 5.65],
  ['low', 64, 70, 2.12, -2.4, 62, 63, 4.18],
  ['mid', 82, 68, 2.34, 3.1, 65, 74, 4.7],
  ['mid', 7, 87, 2.57, 2, 5, 74, 4.9],
  ['low', 24, 86, 2.03, -2.4, 32, 74, 4.1],
  ['bold', 42, 87, 2.81, -2, 7, 85, 5.52, 'line'],
  ['low', 62, 85, 1.95, 2.4, 47, 85, 4.89],
];
function peel() {
  if (peeled) return;
  let f = $('#film');
  if (f.classList.contains('peeling')) return;
  const finish = () => {
    peeled = true;
    work();
    if (!mirror) $('#action').focus({ preventScroll: true });
  };
  if (matchMedia('(prefers-reduced-motion:reduce)').matches) return finish();
  f.classList.add('peeling');
  f.addEventListener('animationend', function end(e) {
    if (e.target === f) {
      f.removeEventListener('animationend', end);
      finish();
    }
  });
}
function drawTools() {
  const icons = [
    'M5 5H19V22H5ZM9 3H15V7H9ZM8 14L11 17L16 11',
    'M3 9L6 4H18L21 9V20H3ZM3 9H21M10 13H14',
    'M4 4H17V10M11 19H4V4M8 8H13M8 12H10M19 15A4 4 0 1 1 11 15A4 4 0 1 1 19 15M18 18L22 22',
    'M3 6H18V20H3ZM6 3H21V17M8 10H14M8 14H12',
  ];
  $('.tools').innerHTML = ['当前计划', '暂缓清单', '新想法评估', 'AI 记忆卡']
    .map((s, i) =>
      btn(
        icon(icons[i]) + s + (i < 2 ? ` <em>${i ? holds().length : plans().length}</em>` : ''),
        ['plans', 'holds', 'idea', 'memory'][i],
        '',
        '',
      ),
    )
    .join('');
}
function drawWords() {
  const words = $('#words');
  words.replaceChildren();
  view.prep_items.slice(0, slots.length).forEach((item, i) => {
    let [weight, x, y, size, r, mx, my, ms, mark] = slots[i],
      limit = [24, 29, 26, 34, 20, 27, 46, 36, 20, 34, 16, 15, 15, 16, 18, 18][i],
      mobile = [43, 44, 40, 46, 39, 50, 87, 46, 42, 54, 34, 31, 25, 30, 38, 49][i],
      label = item.short,
      units = Array.from(label).reduce((s, c) => s + (/[ ×0-9]/.test(c) ? 0.61 : 1), 0);
    size = Math.min(size, (limit * 0.9) / units);
    ms = Math.min(ms, (mobile * 0.88) / units);
    let b = document.createElement('button');
    b.className = 'word ' + weight;
    b.dataset.act = 'prep';
    b.dataset.i = i;
    b.style.cssText = `--x:${x}%;--y:${y}%;--s:max(15px,${size}cqw);--r:${r}deg;--mx:${mx}%;--my:${my}%;--ms:max(14px,${ms}cqw);--mr:${i % 2 ? 1.15 : -1.5}deg;--limit:${limit}%;--mobile-limit:${mobile}%`;
    b.innerHTML = `<span>${esc(label)}</span>` + (mark ? $('#' + mark).innerHTML : '');
    b.onmouseenter = b.onfocus = () => {
      let tip = $('#tip'),
        rect = b.getBoundingClientRect();
      tip.innerHTML = `<small>${esc(item.agent)} · ${esc(item.date)}</small>${esc(item.full)}`;
      tip.hidden = false;
      tip.style.left = Math.max(6, Math.min(innerWidth - tip.offsetWidth - 8, rect.left)) + 'px';
      tip.style.top = Math.max(6, Math.min(innerHeight - tip.offsetHeight - 8, rect.bottom + 8)) + 'px';
    };
    b.onmouseleave = b.onblur = () => ($('#tip').hidden = true);
    words.append(b);
  });
}
function compare() {
  let things = objects(),
    a = things.map((_, i) => i);
  modal(
    '选两件对比',
    `<div class="pair">${[a[0], a.find((i) => things[i].kind !== 'shipped' && i !== a[0]) ?? a[1]].map((v, k) => `<article><select aria-label="${k ? '右' : '左'}边的事">${a.map((i) => `<option value="${i}" ${i === v ? 'selected' : ''}>${esc(things[i].title)}</option>`).join('')}</select><div></div></article>`).join('')}</div><p class="suggest" id="diff"></p>`,
    'wide',
  );
  let els = $$('.pair select');
  function draw() {
    let pair = els.map((el) => things[+el.value]);
    els.forEach((el, k) => {
      let o = pair[k];
      [...el.options].forEach((opt) => (opt.disabled = opt.value === els[1 - k].value));
      el.nextElementSibling.innerHTML =
        art(o) +
        `<strong>${countsFor(o)}</strong><p>${print(o.summary)}</p><p>${print(o.quote_note)}</p>`;
    });
    $('#diff').textContent =
      pair[0].kind === pair[1].kind
        ? '比较两件事的第一步，哪种做法今天还能用？'
        : `下一步，给「${pair.find((o) => o.kind !== 'shipped').title}」选一个今天就能验证的例子。`;
  }
  els.forEach((el) => (el.onchange = draw));
  draw();
}
