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
const mailItem = () => {
  const letters = reviewData.letters;
  const selected = live ? letters.find((l) => l[runtime.letterKey] === letterId) : letters[letterId];
  return selected || letters[0];
};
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
  if (i !== 5) $('#mirror').classList.remove('focused');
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
    if (!reviewData[key] || (live && key === 'letters')) {
      panel.textContent = '正在整理…';
      const data = live ? await api(key) : DESK_DATA[key];
      if (n !== request || !mirror) return;
      reviewData[key] = live && key === 'letters' ? data.letters : data;
      if (key === 'letters') {
        reviewData.coverage = (live ? data : DESK_DATA).letter_coverage;
        if (live) {
          coverRequest++;
          view.letter_count = data.letters.length;
          view.mailCover = data.letters[0];
          drawNote();
        }
      }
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
const letterText = (text) => displayText(text).replace(/\r\n?/g, '\n');
function letterBody(letter) {
  const body = letterText(letter.body);
  // 同一句可能在信里出现多次。先找出所有位置，再按正文顺序分配出处。
  const sources = new Map();
  letter.anchors.forEach((anchor, i) => {
    const text = letterText(anchor.quote).trim();
    if (!text) return;
    if (!sources.has(text)) sources.set(text, { indices: [], used: 0 });
    sources.get(text).indices.push(i);
  });
  const ranges = [];
  for (const m of body.matchAll(/「([^「」]*)」/g)) {
    const text = m[1].trim(), source = sources.get(text);
    if (!source) continue;
    const start = m.index + 1 + m[1].length - m[1].trimStart().length;
    // 仅一条出处时允许重复引用。多条按出现次序使用，不把多出来的引文绕回第一条。
    const index = source.indices.length === 1 ? source.indices[0] : source.indices[source.used];
    source.used++;
    if (!letter.anchors[index]?.resolved) continue;
    ranges.push({ start, end: start + text.length, index });
  }
  // 每条眉批跟随首次引用它的段落。跨段的同一句话仍指向同一张原话卡。
  const cited = new Set();
  let notes = '';
  function link(text, i) {
    const a = letter.anchors[i];
    if (!cited.has(i)) {
      cited.add(i);
      const chars = Array.from(plain(a.quote).replace(/\s+/g, ' '));
      const excerpt = chars.slice(0, 14).join('') + (chars.length > 14 ? '…' : '');
      const label = [sourceDay(a, true), a.tool].filter(Boolean).map(print).join(' · ');
      notes += `<span role="button" tabindex="0" class="marginAnchor" data-act="anchor" data-i="${i}" aria-haspopup="dialog"><time>${label}</time><span>「${esc(excerpt)}」</span></span>`;
    }
    return `<span role="button" tabindex="0" class="anchor" data-act="anchor" data-i="${i}" aria-haspopup="dialog" aria-description="${sourceLine(a)}" data-source="${sourceLine(a, true)}">${esc(text)}</span>`;
  }
  function passage(content, cls = '') {
    const margin = notes ? `<aside class="timeMargin" aria-label="时光眉批">${notes}</aside>` : '';
    notes = '';
    return `<div class="passage ${cls}"><p>${content}</p>${margin}</div>`;
  }
  let html = '', from = 0, next = 0;
  for (const gap of body.matchAll(/\n(?:[^\S\n]*\n)+|$/g)) {
    const to = gap.index;
    let at = from, paragraph = '';
    while (next < ranges.length && ranges[next].start < to) {
      const { start, end, index } = ranges[next];
      paragraph += esc(body.slice(at, start)) + link(body.slice(Math.max(start, at), Math.min(end, to)), index);
      at = Math.min(end, to);
      if (end > to) break;
      next++;
    }
    if (to > from) html += passage(paragraph + esc(body.slice(at, to)));
    from = to + gap[0].length;
  }
  for (const [text, source] of sources) {
    const i = source.indices.find((index) => letter.anchors[index].resolved);
    if (!source.used && i !== undefined) {
      html += passage(`另附原话　「${link(text, i)}」`, 'extraQuote');
    }
  }
  if (letter.anchors.some((anchor) => !anchor.resolved)) {
    html += '<p class="small">有些原话暂时找不到出处。</p>';
  }
  return { html, hasNotes: cited.size > 0 };
}
function archiveLine(info = {}) {
  const line = [];
  if (info.start && info.end) {
    const months = [...new Set([info.start.slice(0, 7), info.end.slice(0, 7)])];
    line.push('本地记录 ' + months.map(m => esc(m.replace('-', '.'))).join('—'));
  }
  if (info.source_count) line.push(`${info.source_count} 个工具`);
  if (info.documents) line.push(`网页补充文档 ${info.documents} 份`);
  if (info.missing_months) line.push(`${info.missing_months} 个月无记录`);
  if (info.estimated_dates) line.push(`${info.estimated_dates} 条日期为估算`);
  return line.map(s => `<span>${s}</span>`).join('');
}
// 支持页边距盒时由浏览器逐页排页脚。连续预览和旧浏览器保留信尾文字。
if ('CSSMarginRule' in window) {
  window.addEventListener('beforeprint', () => document.body.classList.add('paged'));
  window.addEventListener('afterprint', () => document.body.classList.remove('paged'));
}
function mail() {
  const l = mailItem();
  const guide = `<details class="mailGuide" ${l ? '' : 'open'}><summary>如何写信与收藏</summary>
    <p>平时不会自动生成来信。想读时，在对话里说「给我写一封年度长信」或「给我写封阶段来信」。读完你点头收藏，信才会收进这里，绝不写入公开名片。</p></details>`;
  if (!l) {
    $('#mirror').classList.remove('focused');
    return `<section class="emptyMail"><h1>信箱里还没有收藏的信</h1>${guide}</section>`;
  }
  const focused = $('#mirror').classList.contains('focused');
  const menu = reviewData.letters.length > 1 ? `<details class="mailList"><summary>其他来信（${reviewData.letters.length - 1}）</summary>${choices(
    reviewData.letters.map((o) => plain(o.title)), reviewData.letters.indexOf(l), 'letter',
  )}</details>` : '';
  const replies = l.rebuttals.map((r) => `<aside class="annotation"><p>${print(r.quote)}</p><div class="reply"><h2>我的看法</h2>${print(r.note)}</div></aside>`).join('');
  const controls = live ? `<div class="bar">${btn('对这句判断记下我的看法', 'reply') + btn('移出信箱', 'trash', '', 'quiet')}</div>` : '';
  const { html, hasNotes } = letterBody(l);
  const written = esc(l.date.replaceAll('-', '.'));
  const archive = archiveLine(reviewData.coverage);
  const title = l.kind === 'annual' ? '年度来信' : '阶段来信';
  document.title = title + ' · 言镜';
  return `<div class="mailBar">${guide}<div>
      ${btn(focused ? '显示全部标签' : '专注读信', 'focusMail', '', 'focusMail', `aria-pressed="${focused}"`)}
      ${btn('打印 / 存为 PDF', 'printMail', '', 'printMail')}
    </div></div>${menu}
    <article class="post ${hasNotes ? 'withNotes' : ''}">
      <div class="letterHead"><b>言镜 · WORDMIRROR</b><div><time>${written}</time> · ${title}<div>${archive}</div></div></div>
      <div class="rules"></div>
      <div class="archiveLine"><strong class="mailTitle">${title}</strong><time>${written}</time>${archive}</div>
      <h1 tabindex="-1">${print(l.title)}</h1><div class="pen">${html}</div>
      <div class="endMatter"><time class="signed">${written}</time>${replies}${controls}</div>
      <footer class="bookFoot"><span>私人珍藏 · 本机生成</span>${hasNotes ? '<span>全部蓝线原话均可在本机言镜核对前后文</span>' : ''}</footer>
    </article>`;
}
// 复用工作台的浮签，按当前行的位置避开屏幕两侧和第一行文字。
function showSource(event) {
  const origin = event.target.closest('.post [data-act=anchor]');
  if (!origin || event.pointerType === 'touch') return;
  const matches = origin.closest('.post').querySelectorAll(`[data-act=anchor][data-i="${origin.dataset.i}"]`);
  for (const match of matches) match.classList.add('lit');
  const a = origin.closest('.anchor[data-source]');
  if (!a?.dataset.source) return;
  const tip = $('#tip');
  const rects = [...a.getClientRects()];
  const line = rects.find((r) => event.clientY >= r.top && event.clientY <= r.bottom) || rects[0];
  if (!line) return;
  tip.classList.add('sourceTip');
  tip.textContent = a.dataset.source;
  tip.hidden = false;
  tip.style.left = Math.max(6, Math.min(innerWidth - tip.offsetWidth - 8, line.left)) + 'px';
  tip.style.top = (line.top > tip.offsetHeight + 10 ? line.top - tip.offsetHeight - 5 : line.bottom + 5) + 'px';
}
function hideSource() {
  for (const match of $$('.post .lit')) match.classList.remove('lit');
  const tip = $('#tip.sourceTip');
  if (!tip) return;
  tip.hidden = true;
  tip.classList.remove('sourceTip');
}
for (const name of ['pointerover', 'focusin']) document.addEventListener(name, showSource);
for (const name of ['pointerout', 'focusout', 'scroll', 'click']) document.addEventListener(name, hideSource);
function reply() {
  const sentences = letterText(mailItem().body)
    .replace(/([。！？]+[」”’）]*)/g, '$1\n')
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
  const dialog = modal(
    '写下我的看法',
    `<label for="claim">选择一句判断</label><select id="claim">${sentences.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('')}</select><output for="claim" class="claimText"></output><label for="response">写下你对这句判断的看法</label><textarea id="response" rows="4" maxlength="400" required autofocus></textarea>${btn('划线并保存', 'respond', '', 'primary')}`,
  );
  const claim = dialog.querySelector('#claim');
  const preview = () => { dialog.querySelector('output').textContent = claim.value; };
  claim.addEventListener('change', preview);
  preview();
}
function letterAction(action, id, fields = {}) {
  return save(async () => {
    const { letter_count } = await post('letters', { action, [runtime.letterKey]: id, ...fields });
    view.letter_count = letter_count;
    delete view.mailCover;
    if (!mirror || chapter !== 5) drawNote();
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
  focusMail: (_, button) => {
    const on = $('#mirror').classList.toggle('focused');
    button.textContent = on ? '显示全部标签' : '专注读信';
    button.setAttribute('aria-pressed', String(on));
    window.scrollTo(0, 0);
  },
  printMail: () => window.print(),
  letter: (i) => {
    letterId = live ? reviewData.letters[i][runtime.letterKey] : i;
    paintReview();
    $('.post h1').focus({ preventScroll: true });
  },
  anchor: (i) => {
    const a = mailItem().anchors[i];
    return showQuote({ ...a, ref: a.resolved_ref || a.ref });
  },
  reply,
  respond: () => {
    const note = val('response');
    if (note) return letterAction('rebut', mailItem()[runtime.letterKey], { quote: val('claim'), note });
  },
  trash: () => letterAction('remove', mailItem()[runtime.letterKey]),
};
