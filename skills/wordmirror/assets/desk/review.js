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
  $('#mirror').innerHTML =
    tabs(chapters, chapter, 'chapter', '复盘') + `<div role="tabpanel" aria-labelledby="chapter${i}"></div>`;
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
function timeline() {
  const s = story();
  if (!s) return empty('还没有可串起来的经历。导入对话后，手动更新一次。');
  const shown = stories().length,
    total = Number(reviewData.chronicle.total_stories) || 0;
  const more =
    total > shown ? `<p class="small storyNote">已按持续脉络显示前 ${shown} 件，共 ${total} 件</p>` : '';
  return `<div class="strip">${choices(
    stories().map((s) => s.title),
    stories().indexOf(s),
    'story',
  )}${stories().length > 1 ? writable('+ 合并另一件事', 'join') : ''}${more}</div><div class="chron"><aside>${illustration(s.title)}<h1 class="hero">${esc(s.title)}</h1><p class="pen">${esc(s.summary)}</p><p class="small">${esc(s.status)} · ${s.message_count} 条记录</p>${s.nodes.length < s.message_count ? '<p class="small">离线版仅展示起点和近期记录。</p>' : ''}</aside><ol class="events">${s.nodes.map((r, j) => `<li class="event ${r.stage === '转折' ? 'turning' : ''}"><div><time datetime="${esc(r.date)}">${esc(date(r.date))}</time><br><span class="stamp">${esc(r.tool || '未标注')}</span></div><div><h2><span class="step">${esc(r.stage)}</span>${esc(r.summary)}</h2><div class="actions">${btn('看原话', 'node', j) + writable('移出此事', 'split', j, 'quiet')}</div></div></li>`).join('')}</ol></div>`;
}
function join() {
  modal(
    '把哪件事合到这页？',
    stories()
      .map((s, i) => (s === story() ? '' : `<p>${btn(esc(s.title), 'mergeStory', i)}</p>`))
      .join(''),
  );
}
function contrast() {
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
  )}</div><h1 class="hero">${esc(t.topic)}</h1><div class="duet">${side(t.before, days >= 165 && days <= 198 ? '半年前' : '当初', 0)}<div class="turnpoint">转折点 · <b>${esc(date(t.turn_date))}</b>${arrow}<p>${esc(t.turn_reason)}</p></div>${side(t.after, '现在', 1)}</div>`;
}
function recipe() {
  const list = reviewData.chronicle.recipes;
  const link = (id) => {
    const i = stories().findIndex((s) => s.story_id === id);
    return i < 0 ? '' : btn(esc(stories()[i].title) + ' ↗', 'jump', i);
  };
  return (
    intro('做成的事，<strong>有什么共同点</strong>', '每一条都来自做成的经历和走过的弯路。') +
    (list
      .map((r, i) => {
        const good = r.feedback_status === 'confirmed',
          bad = r.feedback_status === 'dismissed';
        return `<article class="rule">${illustration(r.title)}<div><h2 class="${bad ? 'crossed' : ''}">${esc(r.title)}</h2><p>${esc(r.detail)}</p><p>对应经历：${r.supporting_story_ids.map(link).filter(Boolean).join('　') || '请在本机查看'}</p><p class="small">反例：${link(r.counterexample) || '请在本机查看'}</p></div><div class="actions">${live ? btn(good ? '✓ 确认有效' : '确认有效', 'good', i, 'state', `aria-pressed="${good}"`) + btn(bad ? '已划掉' : '这条不准', 'bad', i, 'quiet', bad ? 'disabled' : '') : good ? '已确认' : ''}</div></article>`;
      })
      .join('') || empty('还没有足够的经历可供比较。'))
  );
}
function feedback(i, status) {
  return correct({ action: 'recipe_feedback', recipe_id: reviewData.chronicle.recipes[i].recipe_id, status });
}
function graveyard() {
  return (
    intro(
      '搁置超过两个月的<strong>想法</strong>',
      '反复聊过几次，但一直没有推进。挑一个重新开始，或者干脆放下。',
      moon,
    ) +
    (ideas()
      .map(
        (o, i) =>
          `<article class="grave"><div class="days">${o.idle_days}<small>天未推进</small></div><div><h2>${esc(o.title)}　<span class="small">聊过 ${o.chat_count} 次 · ${esc(o.last_stage)}</span></h2><p class="pen">“${esc(o.last_excerpt)}”</p></div><div class="actions">${o.status === 'active' ? writable('转入当前计划', 'revive', i) + writable('彻底放下', 'bury', i, 'quiet') : `<span class="seal ${o.status === 'promoted' ? 'live' : ''}">${o.status === 'promoted' ? '已重拾' : '已放下'}</span>`}</div></article>`,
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
function chat() {
  const p = reviewData.perspectives,
    lines = speeches();
  return (
    intro('在不同 AI 里，<strong>我的沟通习惯</strong>', '对照不同工具里的提问方式。') +
    (p.tool_profiles.length
      ? `<div class="faces">${p.tool_profiles.map((t, i) => `<article><div class="who">${avatar(i)}${esc(t.tool)} · ${t.message_count} 次</div><p><b>${esc(t.style)}</b></p>${t.quote ? `<div class="small">“${esc(t.quote)}”</div>` : ''}</article>`).join('')}</div>`
      : '') +
    (lines.length
      ? `<div class="bar"><h2>${p.dialogues.length ? 'AI 的对比观察' : '提问统计'}</h2><div class="actions">${btn(playing ? '暂停' : '逐条播放', 'play') + btn('展开全部', 'all')}</div></div><div class="chat" aria-live="polite">${lines
          .slice(0, shown)
          .map(
            (s, i) =>
              `<div class="speech"><div class="who">${avatar(i)}${esc(s.speaker)}</div>${btn(esc(s.text), 'share', i, 'say') + btn('生成分享图', 'share', i)}</div>`,
          )
          .join('')}</div>`
      : '') +
    (!p.dialogues.length ? empty(p.note || '暂无可展示的 AI 对谈。') : '')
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
  const header = `<div class="strip"><b class="blue">只保留你主动收藏的阶段复盘信 · 绝不写入公开名片</b>${choices(
    reviewData.letters.map((o) => o.title),
    reviewData.letters.indexOf(l),
    'letter',
  )}</div>`;
  if (!l) return header + empty('还没有收藏的阶段复盘信。');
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
