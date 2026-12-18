const arrow =
  '<svg viewBox="0 0 180 54" aria-hidden="true"><path d="M8 24Q92 54 166 14L140 11M166 14L150 38" stroke="#1440db" stroke-width="5" stroke-linecap="round" fill="none"/></svg>';
const intro = (title, sub, extra = '') =>
  `<div class="intro bar"><div><h1 class="hero">${title}</h1><p>${sub}</p></div>${extra}</div>`;
const moon = `<svg class="moon" viewBox="0 0 150 95" aria-hidden="true"><circle cx="101" cy="37" r="29" fill="#E8921A"/><path fill="url(#dots)" d="M4 80Q48 20 143 79Z"/><path fill="#1440db" d="M20 82Q73 45 144 82Z"/><path d="M53 69Q52 44 42 23Q71 28 53 50Q59 31 82 29Q72 51 54 52M103 7L112 14L124 7" fill="#1440db" stroke="#1440db" stroke-width="3"/></svg>`;
function stop() {
  clearInterval(playing);
  playing = null;
}
let reviewData = {},
  storyId,
  months = false,
  turn = 0,
  letterId,
  playing,
  shown = 4,
  request = 0;
const stories = () => reviewData.chronicle.stories;
const story = () => stories().find((s) => s.story_id === storyId) || stories()[0];
const shifts = () => reviewData.chronicle.viewpoint_shifts;
const ideas = () => reviewData.chronicle.shelved_ideas;
const mailItem = () => reviewData.letters.find((l) => l.letter_id === letterId) || reviewData.letters[0];
const empty = (text) => `<p class="empty">${esc(text)}</p>`;
const date = (s) => s.slice(5).replace('-', '.');
function illustration(title) {
  const icons = [
    ['exam', /考试|练习|试题/],
    ['doc', /文章|文档|写作/],
    ['code', /代码|工具|开发/],
    ['audio', /录音|听力/],
    ['ticket', /运动|旅行/],
    ['blueprint', /设计|方案/],
  ];
  return art({ icon: icons.find(([, re]) => re.test(title))?.[0] || 'folder', badge_text: title });
}
async function openChapter(i, focus = false) {
  stop();
  chapter = i;
  const key = i < 4 ? 'chronicle' : i === 4 ? 'perspectives' : 'letters';
  const n = ++request;
  document.title = chapters[i] + ' · 言镜';
  if (live) await reportReady;
  if (n !== request || !mirror) return;
  const leaves = tabs(chapters, chapter, 'chapter', '复盘');
  const heading = report ? `<div class="reviewHead">${leaves}${btn('画像与短笺', 'readNote', '', 'link', 'aria-haspopup="dialog"')}</div>` : leaves;
  $('#mirror').innerHTML = heading + `<div role="tabpanel" aria-labelledby="chapter${i}"></div>`;
  if (focus) $('#chapter' + i).focus();
  const panel = $('#mirror [role=tabpanel]');
  try {
    if (!reviewData[key]) {
      panel.textContent = '正在整理…';
      const data = live ? await api(key) : DESK_DATA[key];
      if (n !== request || !mirror) return;
      reviewData[key] = live && key === 'letters' ? data.letters : data;
    }
    paintReview();
  } catch (e) {
    panel.textContent = '暂时无法读取这一页，请检查本机记录后重试。';
    throw e;
  }
}
function paintReview() {
  const panel = $('#mirror [role=tabpanel]');
  if (!panel || !mirror) return;
  panel.innerHTML = [timeline, contrast, recipe, graveyard, chat, mail][chapter]();
}
function stages({ reconcile, stages, before_after, linked }) {
  const pairs = [...before_after, ...linked].map((item) => {
    const text = item.paragraphs.map((line) => `<p>${print(line)}</p>`).join('');
    return `<section class="readingSection"><h2>${print(item.title)}</h2>${text}</section>`;
  });
  return `<div class="months">${readingSection('本期对账', reconcile)}<ol class="events">${stages.map((s) =>
    `<li class="event"><div><time>${print(s.span)}</time><h2>${print(s.name)}</h2></div><div>${prose(s.text)}</div></li>`).join('')}</ol>${pairs.join('')}</div>`;
}
function milestone(r, j, main) {
  const when = main ? r.date : date(r.date);
  const stamp = r.tool ? `<br><span class="stamp">${print(r.tool)}</span>` : '';
  const body = main && r.excerpt ? citation({ text: r.excerpt }) : print(r.summary);
  const controls = r.excerpt ? btn('看原话', 'node', j) + (r.ref ? writable('移出此事', 'split', j, 'quiet') : '') : '';
  return `<li class="event ${r.stage === '转折' ? 'turning' : ''}">
    <div><time datetime="${esc(r.date)}">${print(when)}</time>${stamp}</div>
    <div><h2><span class="step">${print(r.stage)}</span>${main && r.excerpt ? '' : body}</h2>
    ${main && r.excerpt ? body : ''}${controls ? `<div class="actions">${controls}</div>` : ''}</div></li>`;
}
function timeline() {
  const s = story(), track = report?.timeline;
  const toggle = track?.stages.length && s ? `<div class="tracks">${choices(['核心主线', '这几个月时间轴'], Number(months), 'track')}</div>` : '';
  if (track?.stages.length && (months || !s)) return toggle + stages(track);
  if (!s) return empty('还没有可串起来的经历。导入对话后，手动更新一次。');
  const shown = stories().length,
    total = Number(reviewData.chronicle.total_stories) || 0;
  const more =
    total > shown ? `<p class="small storyNote">已按持续脉络显示前 ${shown} 件，共 ${total} 件</p>` : '';
  const main = s.source === 'report';
  const buttons = (items) => `<div class="actions">${items.map((item) =>
    btn(print(item.title), 'story', stories().indexOf(item), item === s ? 'chosen' : 'quiet', `aria-pressed="${item === s}"`)).join('')}</div>`;
  const core = stories().filter((item) => item.source === 'report');
  const extra = stories().filter((item) => item.source !== 'report');
  const menu = core.length && extra.length
    ? buttons(core) + `<details ${main ? '' : 'open'}><summary>其他事项（${extra.length}）</summary>${buttons(extra)}</details>`
    : buttons(stories());
  const tools = writable('修改总结', 'editStory') + writable('移出结果', 'removeStory', '', 'quiet');
  return `${toggle}<div class="strip">${menu}${stories().length > 1 ? writable('+ 合并另一件事', 'join') : ''}${more}</div>
    <div class="chron ${main ? 'mainStory' : ''}"><aside>${illustration(plain(s.title))}
      ${main ? '<p><b class="underline">主线</b></p>' : ''}<h1 class="hero">${print(s.title)}</h1>
      <p class="pen">${print(s.summary)}</p><p class="small">${print(s.status)} · ${s.message_count} 条记录</p>
      ${s.nodes.length < s.message_count ? '<p class="small">这里只展示起点和近期记录。</p>' : ''}
      ${main ? lineTools(s) : ''}${tools ? `<div class="actions">${tools}</div>` : ''}</aside>
      <div><ol class="events">${s.nodes.map((r, j) => milestone(r, j, main)).join('')}</ol>${question(s.question)}</div>
    </div>`;
}
function join() {
  modal(
    '把哪件事合到这页？',
    stories()
      .map((s, i) => (s === story() ? '' : `<p>${btn(print(s.title), 'mergeStory', i)}</p>`))
      .join(''),
  );
}
const remember = (id, text) => `<label class="remember" for="${id}"><input type="checkbox" id="${id}" name="remember">${text}</label>`;
let opinions = [];
function responseBar(item, title) {
  const note = item.action === 'confirm' ? '你觉得说得对。' : item.reply ? '你的补充：' + item.reply : '';
  const saved = note ? `<p class="marginNote">${print(note)}</p>` : '';
  if (!live || !item.target_id) return saved;
  const i = opinions.push({ target_id: item.target_id, title }) - 1;
  return `${saved}<div class="responses"><div class="actions">${btn('说得对', 'agree', i, 'pencil') +
    btn('不准，划掉', 'disagree', i, 'pencil') + btn('补一句', 'annotate', i, 'pencil')}</div></div>`;
}
function replyHere(i, button) {
  const dismiss = button.dataset.act === 'disagree';
  const input = dismiss ? remember('dismiss' + i, '记住别再这样写') : field('补上当时的情况', 'note' + i, '', 400);
  editHere(button, button.closest('.responses'), input, (data) => reportEdit('noticed', {
    ...opinions[i], action: dismiss ? 'dismiss' : 'note', note: data['note' + i] || '', save_rule: !!data.remember,
  }), dismiss ? '确认划掉' : '保存');
}
function discoveries() {
  const { noticed, insights, timeline } = report;
  const findings = [...noticed, ...insights.filter((s) => s.status === 'active' || s.action), ...timeline.before_after, ...timeline.linked];
  const items = [], seen = new Set();
  for (const f of [...findings, ...shifts()]) {
    const quotes = f.quotes ? [...f.quotes] : [f.before, f.after].map((q) => ({ ...q, text: q.excerpt }));
    if (quotes.length < 2) continue;
    quotes.sort((a, b) => a.date.localeCompare(b.date));
    const title = f.title || f.fact || f.topic || f.commentary || '你前后说过的两句话';
    const key = JSON.stringify([title, quotes[0].text, quotes.at(-1).text]);
    if (seen.has(key)) continue;
    seen.add(key);
    const shift = shifts().find((s) => s.before.date === quotes[0].date && s.after.date === quotes.at(-1).date &&
      s.before.excerpt === quotes[0].text && s.after.excerpt === quotes.at(-1).text);
    const excerpts = quotes.map((q) => {
      const source = shift && [shift.before, shift.after].find((s) => s.date === q.date && s.excerpt === q.text);
      return citation({ ...q, tool: q.tool || source?.tool });
    }).join('');
    const text = f.commentary || f.summary;
    const commentary = text?.includes('「') ? `<p>${print(text)}</p>` : prose(text);
    const context = live && shift ? `<div class="actions">${btn('看前后文', 'compareQuotes', shifts().indexOf(shift))}</div>` : '';
    items.push(`<article class="finding"><h2>${print(title)}</h2><div class="pair">${excerpts}</div>
      ${text && text !== title ? commentary : ''}${question(f.question || shift?.question)}${context}
      ${responseBar(f, title)}</article>`);
  }
  return items.length ? `<div class="findings">${items.join('')}</div>` : '';
}
function contrast() {
  opinions = [];
  if (report) {
    const cards = discoveries();
    if (cards) return cards;
  }
  const all = shifts();
  if (!all.length) return empty('暂时没有找到同一件事上前后不同的说法。');
  if (!all[turn]) turn = 0;
  const t = all[turn];
  const side = (r, h, i) =>
    `<article><h2>${h}</h2><blockquote>“${esc(r.excerpt)}”</blockquote><div class="bar"><span class="stamp">${esc(r.date)} · ${esc(r.tool)}</span>${btn(live ? '看前后文' : '看原话', 'side', i)}</div></article>`;
  const days = (Date.parse(t.after.date) - Date.parse(t.before.date)) / 86400000;
  return `<div class="strip">${choices(
    all.map((t) => t.topic),
    turn,
    'turn',
  )}</div><h1 class="hero">${esc(t.topic)}</h1><div class="duet">${side(t.before, days >= 165 && days <= 198 ? '半年前' : '当初', 0)}<div class="turnpoint">转折点 · <b>${esc(date(t.turn_date))}</b>${arrow}<p>${esc(t.turn_reason)}</p></div>${side(t.after, '现在', 1)}</div>${responseBar(t, t.topic)}`;
}
function phraseTable(phrases) {
  if (!phrases.length) return '';
  return `<table class="phrases"><caption>你常说的词</caption><thead><tr>
    <th scope="col">常说词</th><th scope="col">次数与跨天数</th><th scope="col">出现时的信号</th></tr></thead>
    <tbody>${phrases.map((p) => `<tr><th scope="row">${print(p.word)}</th><td>${print(p.freq)}</td><td>${print(p.signal)}</td></tr>`).join('')}</tbody></table>`;
}
function recipe() {
  const list = reviewData.chronicle.recipes;
  const link = (id) => {
    const i = stories().findIndex((s) => s.story_id === id);
    return i < 0 ? '' : btn(print(stories()[i].title) + ' ↗', 'jump', i);
  };
  const habits = report?.habits;
  // 来龙去脉已把规矩与合作节奏整理成可确认的做法，每条只排一次。
  const covered = (line, rule) => line.replace(dated, '').trim().replace(/[ ：:—。-]+$/, '') === rule.summary;
  const rhythm = habits?.rhythm || [];
  const extra = habits?.rules.filter((line) => !list.some((r) => covered(line, r))) || [];
  let pace = '';
  const rules = list
      .map((r, i) => {
        const good = r.feedback_status === 'confirmed',
          bad = r.feedback_status === 'dismissed';
        const links = r.supporting_story_ids.map(link).filter(Boolean).join('　');
        const example = link(r.counterexample);
        const detail = r.source === 'report' ? r.summary.slice(r.title.length).replace(/^[—：。]+/, '') : r.detail;
        const card = `<article class="rule">${illustration(plain(r.title))}<div><h2 class="${bad ? 'crossed' : ''}">${print(r.title)}</h2>
          ${prose(detail)}${citation({ text: r.quote, date: r.date })}
          ${links ? `<p>对应经历：${links}</p>` : ''}${example ? `<p class="small">反例：${example}</p>` : ''}</div>
          <div class="actions">${live ? btn(good ? '✓ 确认有效' : '确认有效', 'good', i, 'state', `aria-pressed="${good}"`) + btn(bad ? '已划掉' : '这条不准', 'bad', i, 'quiet', bad ? 'disabled' : '') : good ? '已确认' : ''}</div></article>`;
        if (!rhythm.some((line) => covered(line, r))) return card;
        pace += card;
        return '';
      }).join('');
  if (!habits) return intro('做成的事，<strong>有什么共同点</strong>', '每一条都来自做成的经历和走过的弯路。') +
    (rules || empty('还没有足够的经历可供比较。'));
  pace += rhythm.filter((line) => !list.some((r) => covered(line, r))).map(prose).join('');
  return intro('跟你合作，<strong>怎么做更顺</strong>', '从你说过的话里，看看哪些做法值得留下。') +
    (rules + extra.map(prose).join('') + phraseTable(habits.phrases) +
      (pace ? `<section class="readingSection"><h2>跟你搭伙的节奏</h2>${pace}</section>` : '') || empty('还没有整理出合作习惯。'));
}
function feedback(i, status) {
  return correct({ action: 'recipe_feedback', recipe_id: reviewData.chronicle.recipes[i].recipe_id, status });
}
function graveyard() {
  return (
    intro(
      '那些暂时搁置的<strong>想法</strong>',
      '这几件事，后来怎么样了？你可以接着做，也可以放下。',
      moon,
    ) +
    (ideas()
      .map(
        (o, i) =>
          `<article class="grave"><div class="days">${o.chat_count ? `${o.idle_days}<small>天前</small>` : ''}</div>
            <div><h2>${print(o.title)}</h2><p class="small">${print(o.last_stage)}${o.chat_count ? ` · ${o.chat_count} 条线索` : ''}</p>
            ${o.summary && o.summary !== o.title ? `<p class="pen">${print(o.summary)}</p>` : ''}</div>
            <div class="actions">${o.status === 'active' ? writable('转入当前计划', 'revive', i) + writable('彻底放下', 'bury', i, 'quiet') : `<span class="seal ${o.status === 'promoted' ? 'live' : ''}">${o.status === 'promoted' ? '已重拾' : '已放下'}</span>`}</div></article>`,
      )
      .join('') || empty('暂时没有搁置的想法。'))
  );
}
function speeches() {
  const p = reviewData.perspectives;
  return p.dialogues.length
    ? p.dialogues
    : p.tool_profiles.map((t) => ({ speaker: t.tool, text: t.style, safe_share_text: t.style }));
}
let visibleTools = [];
function renameTool(i, button) {
  stop();
  const tool = visibleTools[i], card = tool.card;
  const nickname = plain(card?.nickname || tool.nickname);
  const summary = plain(card?.brief || tool.summary || card?.doing || card?.style || tool.style);
  const name = 'nickname' + i, bio = 'bio' + i;
  editHere(button, button.closest('.toolHead'), field('称呼（最多 12 字）', name, nickname, 12) +
    `<label for="${bio}">一句话简介</label><textarea name="${bio}" id="${bio}" rows="3" maxlength="300" required>${esc(summary)}</textarea>` +
    remember('rule' + i, '记为规矩，以后别再写反'),
    (data) => reportEdit('tool', { tool: card?.tool || tool.tool, nickname: data[name], summary: data[bio], save_rule: !!data.remember }));
}
function profiles(stats) {
  const cards = report?.ai_eyes.cards || [];
  const toolKey = (tool) => {
    const key = tool.toLowerCase().replace(/[\s_-]/g, '');
    return ({claude: 'claudecode', googleantigravity: 'antigravity', deepseekharness: 'dsh'})[key] || key;
  };
  const counts = new Map(stats.map((t) => [toolKey(t.tool), t]));
  const tools = cards.map((card) => {
    const key = toolKey(card.tool), t = counts.get(key);
    counts.delete(key);
    return { ...t, card };
  });
  tools.push(...counts.values());
  visibleTools = tools;
  if (!tools.length) return '';
  const faces = tools.map((t, i) => {
    const card = t.card;
    const name = plain(card?.tool || t.tool);
    const title = `<div class="toolHead"><div class="who">${avatar(i)}<span>${esc(name)}${t.message_count ? `<small>${t.message_count} 次</small>` : ''}</span>${writable('改称呼', 'renameTool', i, 'pencil')}</div></div>`;
    const nickname = Array.from(plain(card?.nickname || t.nickname)).slice(0, 12).join('');
    const quotes = card?.quotes.length ? card.quotes.map(citation).join('') : (t.quote ? `<div class="small">“${print(t.quote)}”</div>` : '');
    return `<article>${title}${nickname ? `<h2>${esc(nickname)}</h2>` : ''}${card ? prose(card.doing) + prose(card.style) : ''}${prose(card?.brief || t.summary)}
      ${t.style ? `<p class="small">${print(t.style)}</p>` : ''}${quotes}</article>`;
  });
  if (!cards.length) return `<div class="faces">${faces.join('')}</div>`;
  const rest = faces.slice(4);
  return `<div class="faces reportFaces">${faces.slice(0, 4).join('')}</div>` + (rest.length ?
    `<details class="otherTools"><summary>再看 ${rest.length} 个工具</summary><div class="faces reportFaces">${rest.join('')}</div></details>` : '');
}
function observations(eyes) {
  if (!eyes) return '';
  const pairs = eyes.corrections.map((c) => `<article class="correction"><div class="pair">
    <div><b>AI 当时说</b>${citation({text: c.ai_quote, date: c.ai_date, tool: c.ai_tool})}</div>
    <div><b>你当场纠正</b>${citation({text: c.user_quote, date: c.user_date, tool: c.user_tool})}</div>
    </div>${prose(c.text)}</article>`).join('');
  return readingSection('换了 AI，你也换了一种说法', eyes.contrasts) +
    readingSection('不同 AI 都看见了这一点', eyes.shared_obs) +
    readingSection('AI 这样看你（观察不是定论）', eyes.ai_views) +
    (pairs ? `<section class="readingSection"><h2>AI 也看错过你</h2>${pairs}</section>` : '') +
    readingSection('现在，AI 应该这样认识你', [eyes.closing]);
}
function chat() {
  const p = reviewData.perspectives,
    lines = speeches();
  return (
    intro('在不同 AI 里，<strong>你的沟通习惯</strong>', '对照不同工具里的提问方式。') +
    profiles(p.tool_profiles) +
    (lines.length
      ? `<div class="bar"><h2>${p.dialogues.length ? 'AI 的对比观察' : '提问统计'}</h2><div class="actions">${btn(playing ? '暂停' : '逐条播放', 'play') + btn('展开全部', 'all')}</div></div><div class="chat" aria-live="polite">${lines
          .slice(0, shown)
          .map(
            (s, i) =>
              `<div class="speech"><div class="who">${avatar(i)}${print(s.speaker)}</div>${btn(print(s.text), 'share', i, 'say') + btn('生成分享图', 'share', i)}</div>`,
          )
          .join('')}</div>`
      : '') +
    (!p.dialogues.length ? empty(p.note || '暂无可展示的 AI 对谈。') : '') + observations(report?.ai_eyes)
  );
}
function playChat() {
  if (playing) {
    stop();
    paintReview();
    return;
  }
  shown = 1;
  playing = setInterval(() => {
    shown++;
    if (shown >= speeches().length) stop();
    paintReview();
  }, 1250);
  paintReview();
}
function mail() {
  const l = mailItem();
  const header = `<div class="strip"><b class="blue">只在你点名写阶段来信、读完点头收藏后才收进这里 · 绝不写入公开名片</b>${choices(
    reviewData.letters.map((o) => o.title),
    reviewData.letters.indexOf(l),
    'letter',
  )}</div>`;
  if (!l) return header + empty(report
    ? '还没有收藏的阶段来信。平时不会自动生成——想看时，在对话里直接说「给我写封阶段来信」，读完觉得值得留再让它收进这里；眼下想先看看最近的自己，可以先翻翻上面的「画像与短笺」。'
    : '还没有收藏的阶段来信。平时不会自动生成——想看时，在对话里直接说「给我写封阶段来信」，读完觉得值得留再让它收进这里。');
  // 在原文上定位，再分别转义各段；不对生成的标签做二次替换。
  let body = '',
    rest = l.body,
    extra = '';
  l.anchors.forEach((a, i) => {
    const at = rest.indexOf(a.quote),
      anchor = a.resolved ? btn(esc(a.quote), 'anchor', i, 'anchor') : esc(a.quote);
    if (at < 0) {
      extra += `<p>${anchor}</p>`;
      return;
    }
    body += esc(rest.slice(0, at)) + anchor;
    rest = rest.slice(at + a.quote.length);
  });
  return (
    header +
    `<article class="post"><div class="bar"><h1 class="hero">${esc(l.title)}</h1><div class="postmark">${esc(l.date.slice(0, 4))}<br>${esc(date(l.date))}</div></div><div class="pen"><p>${body + esc(rest)}</p>${extra}${l.rebuttals.map((r) => `<p class="crossed">${esc(r.quote)}</p><p class="reply">我的看法：${esc(r.note)}</p>`).join('')}</div><div class="bar">${writable('对这句判断记下我的看法', 'reply') + writable('移出信箱', 'trash', '', 'quiet')}</div></article>`
  );
}
function reply() {
  const sentences = mailItem()
    .body.split(/(?<=[。！？])|\n/)
    .map((s) => s.trim())
    .filter(Boolean);
  modal(
    '写下我的看法',
    `<label for="claim">选择一句判断</label><select id="claim">${sentences.map((s) => `<option>${esc(s)}</option>`).join('')}</select><label for="response">写下你对这句判断的看法</label><textarea id="response" rows="4" maxlength="400" required autofocus></textarea>${btn('划线并保存', 'respond', '', 'primary')}`,
  );
}
function letterAction(action, id, fields = {}) {
  return save(async () => {
    await post('letters', { action, letter_id: id, ...fields });
    closeAll();
    delete reviewData.letters;
    letterId = id;
    if (mirror && chapter === 5) await openChapter(5);
    if (action === 'remove') notify('信已移出。', () => letterAction('restore', id));
    else notify(action === 'restore' ? '已恢复。' : '你的看法仅保存在这封信里。');
  });
}
const reviewActions = {
  chapter: (i) => openChapter(i, true),
  renameTool,
  agree: (i) => reportEdit('noticed', { ...opinions[i], action: 'confirm' }),
  disagree: replyHere,
  annotate: replyHere,
  track: (i) => {
    months = Boolean(i);
    paintReview();
    $('.tracks [aria-pressed=true]').focus();
  },
  editStory: () => modal('修改总结', field('一句话说清这件事', 'summary', story().summary, 300) + btn('记住更正', 'saveStory', '', 'primary')),
  saveStory: () => {
    const summary = val('summary');
    if (summary) return correct({ action: 'edit_summary', story_id: story().story_id, summary });
  },
  removeStory: () => correct({ action: 'exclude_result', item_id: story().story_id }, '这件事已移出结果。'),
  compareQuotes: (i) => {
    const s = shifts()[i];
    modal('前后的原话', quote(s.before) + quote(s.after));
  },
  story: (i) => {
    storyId = stories()[i].story_id;
    paintReview();
  },
  node: (i) => showQuote(story().nodes[i]),
  join,
  mergeStory: (i) =>
    correct({
      action: 'merge_story',
      source_story_id: stories()[i].story_id,
      target_story_id: story().story_id,
    }),
  split: (i) =>
    correct({ action: 'split_node', story_id: story().story_id, [refField]: story().nodes[i].ref }),
  turn: (i) => {
    turn = i;
    paintReview();
  },
  side: (i) => showQuote(shifts()[turn][i ? 'after' : 'before']),
  jump: (i) => {
    months = false;
    storyId = stories()[i].story_id;
    return openChapter(0, true);
  },
  good: (i) => feedback(i, 'confirmed'),
  bad: (i) => feedback(i, 'dismissed'),
  bury: (i) => correct({ action: 'shelved_drop', idea_id: ideas()[i].idea_id }),
  revive: (i) => planForm(ideas()[i].title, ideas()[i]),
  play: playChat,
  all: () => {
    stop();
    shown = speeches().length;
    paintReview();
  },
  share,
  letter: (i) => {
    letterId = reviewData.letters[i].letter_id;
    paintReview();
  },
  anchor: (i) => {
    const a = mailItem().anchors[i];
    return showQuote({ ...a, ref: a.resolved_ref || a.ref });
  },
  reply,
  respond: () => {
    const note = val('response');
    if (note) return letterAction('rebut', mailItem().letter_id, { quote: val('claim'), note });
  },
  trash: () => letterAction('remove', mailItem().letter_id),
};
