// 八种版画共用页面里的网点、排线和金属夹图案。
document.body.insertAdjacentHTML(
  'beforeend',
  `<template id="art-exam"><svg class="art" viewBox="0 0 260 230" aria-hidden="true">
<g transform="rotate(-8 130 115)" stroke="#1440DB" stroke-linejoin="round">
 <path d="M46 24H209L216 217L41 222Z" fill="url(#hatch)" stroke="none"/><path d="M42 18L206 20L211 213L39 216Z" fill="#D7E0F9"/><path d="M43 13L174 13L206 44L204 210L41 210Z" fill="#FFFDF5" stroke-width="1.8"/><path d="M43 14H54V210H43Z" fill="url(#dots)" stroke="none" opacity=".55"/><path d="M173 14V48L205 44" fill="url(#hatch)"/><path d="M174 13L176 43L206 44Z" fill="#B9C9FA"/>
 <path d="M53 18V205" stroke-dasharray="3 3"/><g fill="#FBF7EE"><circle cx="48" cy="38" r="2.5"/><circle cx="48" cy="112" r="2.5"/><circle cx="48" cy="185" r="2.5"/></g>
 <text x="69" y="39" font-size="13" fill="#1440DB" stroke-width=".4" font-weight="900" data-badge="7"></text><path d="M62 47H171M62 50H171M63 64H92M102 64H130M140 64H185"/><path d="M62 76H132M62 117H141M62 161H115" stroke-width="3.6"/><path d="M62 83H160M62 87H92M62 108H177M62 124H150M62 128H120M62 151H168M62 168H178M62 172H145M62 192H173" stroke-width="1"/>
 <g fill="none" stroke-width="1.2"><use href="#boxes"/><use href="#boxes" y="42"/><use href="#boxes" y="84"/></g>
 <g stroke="#E8921A" fill="none" stroke-linecap="round" stroke-width="3"><path d="M99 97L108 104L122 88M140 137L149 146L162 124M63 180L70 187L88 169"/><path d="M141 58Q165 50 197 54L192 84L142 91Z" fill="#FBF7EE" stroke="none"/><path d="M187 42C147 35 119 76 142 92S211 91 207 61C203 37 161 37 144 53" stroke-width="3.8"/></g><text data-stamp="3" x="171" y="78" font-size="24" transform="rotate(-8 171 78)" fill="#1440DB" stroke="none" font-weight="900" text-anchor="middle">✓</text><g stroke="#E8921A" fill="none" stroke-linecap="round"><path d="M150 102L207 93L161 105M182 124L197 142M197 121L181 144" stroke-width="2"/></g></g></svg></template>
<template id="art-audio"><svg class="art" viewBox="0 0 260 230" aria-hidden="true">
<g transform="rotate(6 130 119)"><path d="M24 70H241V195H24Z" fill="url(#hatch)"/><path d="M18 63L25 55H227L235 63V182L230 187H23L18 180Z" fill="#121D3A" stroke="#0B1F52" stroke-width="2"/><path d="M20 60H230V184H20Z" fill="url(#dots)" opacity=".75"/><rect x="22" y="59" width="209" height="124" rx="6" fill="none" stroke="#748BCB"/>
<rect x="30" y="67" width="193" height="93" rx="6" fill="#FBF7EE"/><path d="M30 127H223V154Q223 160 217 160H36Q30 160 30 154Z" fill="#1440DB"/>
<path d="M31 129H223V158H31Z" fill="url(#mesh)" opacity=".54"/>
<path fill="#E8921A" d="M31 127H223V131H31Z M160 76L215 73V92L159 94Z"/><path d="M151 71L145 98M148 71L142 98" stroke="#1440DB"/>
<rect x="37" y="75" width="22" height="20" fill="#1440DB"/><text x="41" y="91" fill="#FBF7EE" font-size="16" font-weight="bold">A</text><text x="67" y="90" font-size="16" fill="#1440DB" font-weight="bold" data-badge="4"></text><text x="187" text-anchor="middle" y="89" font-size="16" fill="#121D3A" font-weight="bold" data-stamp="5">▶</text><path d="M37 100H216" stroke="#1440DB" stroke-width="1.2"/>
<rect x="56" y="106" width="142" height="43" rx="21" fill="#121D3A"/><rect x="96" y="114" width="62" height="27" rx="4" fill="#E8921A"/><path d="M104 128H148M109 122V134M118 125V131M127 122V134M136 125V131M145 122V134" fill="none" stroke="#121D3A"/>
<use href="#spool" width="40" height="40" x="58" y="108"/><use href="#spool" width="40" height="40" x="156" y="108"/>
<path d="M61 185L68 165H185L192 185Z" fill="url(#hatch)"/><path d="M58 185L66 163H186L195 185Z" stroke="#B3C6FF" fill="none"/><g stroke="#D1DDFF" fill="none"><circle cx="78" cy="176" r="4"/><circle cx="174" cy="176" r="4"/><path d="M97 173H104V178H97ZM148 173H155V178H148Z"/></g><g fill="#DCE2F6"><circle cx="28" cy="65" r="2"/><circle cx="225" cy="65" r="2"/><circle cx="28" cy="177" r="2"/><circle cx="225" cy="177" r="2"/></g></g>
<g stroke="#1440DB" fill="none" stroke-width="3.2" stroke-linecap="round"><path d="M22 26L35 41M47 14L50 33M13 46L26 51"/></g></svg></template>
<template id="art-doc"><svg class="art" viewBox="0 0 260 230" aria-hidden="true"><g transform="rotate(3 125 116)">
<path d="M57 30L212 14L225 212L71 224Z" fill="url(#hatch)"/><path d="M49 26L208 11L221 207L62 219Z" stroke="#1440DB" fill="#D1DBF5"/><path d="M51 28L209 12L222 209L62 220Z" fill="url(#dots)"/><path d="M46 14H206V210H46Z" fill="#FFFDF5" stroke="#1440DB" stroke-width="1.6"/><path d="M55 23H197V202H55Z" stroke="#1440DB" stroke-width=".8" fill="none"/><rect x="56" y="64" width="140" height="130" fill="url(#lines)"/>
<path fill="url(#hatch)" d="M56 24H196V34H56Z"/><path d="M62 81L164 80L161 90L63 89Z M67 120L180 121L182 131L66 129Z" fill="#E8921A" opacity=".33"/>
<text x="126" y="51" text-anchor="middle" font-size="15" font-weight="900" fill="#1440DB" data-badge="8"></text><path d="M67 57H183" stroke="#1440DB"/><path d="M79 69H184M65 77H182M65 85H172M65 93H186M65 101H119M79 117H180M65 125H189M65 133H185M65 141H127M79 157H189M65 165H168M65 173H178M65 181H147" stroke="#1440DB" stroke-width="2" stroke-dasharray="9 1 12 2 5 1 7 2"/>
<g stroke="#E8921A" stroke-width="3.5" fill="none" stroke-linecap="round"><path d="M67 88Q106 91 163 87M65 129Q102 127 180 129M59 136L136 137M65 137Q33 136 42 118Q47 110 62 110M46 155Q64 141 91 145M167 101Q203 102 221 66M201 72L221 66L222 87"/><path d="M153 183Q165 193 183 184L178 191L199 186"/></g>
<path d="M71 38V16C71 4 86 4 86 16V32Q86 42 77 38V17" fill="none" stroke="#121D3A" stroke-width="2.7"/></g></svg></template>
<template id="art-headphone"><svg class="art" viewBox="0 0 260 230" aria-hidden="true">
<g transform="rotate(-7 127 160)"><path d="M40 123H215V208H40Z" fill="url(#hatch)"/><path d="M35 118H210V203H35Z" fill="#D9E1F3" stroke="#1440DB"/><path d="M45 127H201V194H45Z" stroke="#1440DB" fill="none"/><path d="M37 118H210V158H37Z" fill="url(#dots)" opacity=".46"/><path d="M59 175L148 173L146 185L56 186Z" fill="#E8921A"/><text x="104" y="185" fill="#0B1F52" text-anchor="middle" font-weight="bold" font-size="14" data-badge="6"></text></g>
<g transform="rotate(8 130 105)"><path d="M45 117C-1 -19 257 -30 212 117" stroke="#121D3A" fill="none" stroke-width="8"/><path d="M45 117C-1 -19 257 -30 212 117" stroke="#FBF7EE" fill="none" stroke-width="2"/><path d="M39 69C58 -4 185 -14 216 64L197 72C169 16 85 21 59 76Z" stroke="#121D3A" stroke-width="2" fill="#121D3A"/><path d="M41 68C60 -5 187 -15 218 63L199 71C171 15 87 20 61 75Z" fill="#1440DB"/><path d="M40 69C58 -4 185 -14 216 64L197 72C169 16 85 21 59 76Z" fill="url(#mesh)" opacity=".65"/><path d="M45 59C78 -6 186 4 212 61" stroke="#FBF7EE" fill="none" stroke-width="2"/><path d="M50 64C82 9 182 11 204 65" stroke="#FBF7EE" fill="none" stroke-width="3" stroke-dasharray="1.1 3"/>
<g transform="rotate(-18 63 125)"><use href="#ear" x="33" y="81" width="65" height="90"/></g><g transform="translate(260 0) scale(-1 1) rotate(-18 63 125)"><use href="#ear" x="33" y="81" width="65" height="90"/></g>
<path d="M57 162C36 222 142 236 153 210C162 183 85 208 184 210Q225 211 233 180" fill="none" stroke="#121D3A" stroke-width="3"/><path d="M233 181L237 170" stroke="#121D3A" stroke-width="7"/><path d="M237 170L240 160" stroke="#E8921A" stroke-width="2"/></g></svg></template>
<template id="art-code"><svg class="art" viewBox="0 0 260 230" aria-hidden="true">
 <g transform="rotate(-5 130 115)" stroke-linejoin="round">
 <path d="M39 37H235V201H39Z" fill="url(#hatch)"/><path d="M24 42L38 23H222L231 33V173L218 192H34L24 182Z" fill="#1440DB" stroke="#121D3A" stroke-width="2"/><path d="M35 25H219L204 41H25ZM212 42L229 30V172L212 190Z" fill="url(#mesh)"/>
 <rect x="23" y="38" width="191" height="153" rx="10" fill="#FBF7EE" stroke="#121D3A" stroke-width="2"/><rect x="34" y="48" width="169" height="104" rx="12" fill="#1440DB" stroke="#121D3A"/><rect x="40" y="54" width="157" height="92" rx="10" fill="#121D3A"/><rect x="41" y="56" width="155" height="89" rx="9" fill="url(#lines)"/>
 <path stroke="#E8921A" stroke-width="4" fill="none" d="M52 68L62 76L52 84M67 84H82M111 118H157"/><path stroke="#FBF7EE" stroke-width="3" d="M86 76H146M150 76H165M62 97H93M98 97H173M74 107H149M62 118H101M51 129H81"/><path stroke="#1440DB" stroke-width="3" d="M74 107H114M100 129H132M150 107H176"/>
 <path fill="#E8921A" d="M36 161H129V181H36Z"/><text x="82" y="176" text-anchor="middle" data-badge="6" font-weight="900" font-size="13" fill="#121D3A"></text><g stroke="#121D3A" stroke-width="2"><path d="M141 165H174M141 170H174M141 175H174"/><circle cx="191" cy="171" r="7" fill="#1440DB"/></g>
 <g transform="translate(163 129) rotate(14 35 35)"><path d="M0 0H63L73 10V75H0Z" fill="#1440DB" stroke="#121D3A" stroke-width="2"/><path fill="url(#mesh)" d="M2 2H60V73H2Z"/><path fill="#121D3A" d="M11 0H57V28H11Z"/><path fill="#FBF7EE" d="M41 2H50V24H41Z M8 37H65V74H8Z"/><path stroke="#1440DB" d="M13 44H60M13 65H60"/><text x="36" y="60" text-anchor="middle" fill="#1440DB" font-weight="900" font-size="12" data-stamp="4">&lt;/&gt;</text></g></g></svg></template>
<template id="art-blueprint"><svg class="art" viewBox="0 0 260 230" aria-hidden="true">
 <g transform="rotate(-9 130 115)" stroke-linejoin="round">
 <path d="M35 51H228V201H35Z" fill="url(#hatch)"/><path d="M32 39H216V189H32Z" fill="#1440DB" stroke="#121D3A" stroke-width="2"/>
 <path d="M47 48H200V180H47Z M47 150H200M150 150V180" stroke="#FBF7EE" fill="none"/><path d="M55 54H194V144H55Z" fill="url(#mesh)" opacity=".37"/>
 <g stroke="#FBF7EE" fill="none"><path d="M64 70H126V133H64ZM64 92H80V70M64 100H106V70M85 133V116H106V133 M146 72H186V132H146ZM146 87H186M166 87V132" stroke-width="2"/><path stroke-dasharray="4 2" d="M54 115H194M96 52V144M136 56V145"/><path d="M57 130L125 60M64 63H126M64 58V66M126 58V66"/></g>
 <g fill="none" stroke="#E8921A" stroke-width="3"><circle cx="102" cy="92" r="25"/><path d="M125 84Q159 112 189 60M172 62L189 60L190 77"/></g>
 <text x="98" y="170" data-badge="7" text-anchor="middle" font-size="13" font-weight="bold" fill="#FBF7EE"></text><text x="175" y="171" data-stamp="3" text-anchor="middle" font-size="13" font-weight="bold" fill="#E8921A">∆</text>
 <g stroke="#121D3A" stroke-width="1.6" fill="#FBF7EE"><path d="M22 34Q36 18 51 34V190Q38 178 22 190Z"/><path d="M200 34Q214 18 230 34V190Q212 179 200 190Z"/><ellipse cx="36" cy="190" rx="14" ry="7"/><ellipse cx="215" cy="190" rx="15" ry="7"/></g><path d="M23 35L34 30V181L23 187ZM201 35L213 31V181L201 187Z" fill="url(#dots)"/><path d="M47 33V183M226 33V182M27 191Q33 184 44 190M206 191Q213 184 223 190" stroke="#1440DB" stroke-width="2" fill="none"/>
 </g></svg></template>
<template id="art-ticket"><svg class="art" viewBox="0 0 260 230" aria-hidden="true">
 <g transform="rotate(-12 130 115)">
 <path d="M42 78H222V194H42Z" fill="url(#hatch)"/><path d="M27 66H237V185H27Z" transform="rotate(20 132 125)" fill="#1440DB" stroke="#121D3A" stroke-width="2"/><path transform="rotate(20 132 125)" d="M30 69H234V182H30Z" fill="url(#mesh)"/>
 <path d="M20 45H238V95a12 12 0 0 0 0 24V168H20V119a12 12 0 0 0 0-24Z" fill="#FBF7EE" stroke="#121D3A" stroke-width="2"/><path d="M32 56H171V85H32Z" fill="#1440DB"/><text x="101" y="77" text-anchor="middle" fill="#FBF7EE" data-badge="8" font-weight="900" font-size="15"></text>
 <path stroke="#1440DB" stroke-width="2" d="M42 98H88M42 106H118M42 114H86M42 122H100"/><path d="M34 136H170V155H34Z" fill="url(#hatch)"/><path d="M182 46V168" stroke="#121D3A" stroke-width="2" stroke-dasharray="4 4"/>
 <circle cx="146" cy="111" r="25" stroke="#E8921A" stroke-width="4" fill="#FBF7EE"/><path d="M133 112L142 121L161 100" fill="none" stroke="#E8921A" stroke-width="5"/>
 <path d="M194 56H225V156H194Z" fill="#E8921A"/><text transform="translate(204 105) rotate(90)" text-anchor="middle" font-size="16" font-weight="900" data-stamp="5" fill="#121D3A">✳</text><path stroke="#1440DB" stroke-width="6" stroke-linecap="round" stroke-dasharray=".1 13" d="M178 53V161"/>
 </g></svg></template>
<template id="art-folder"><svg class="art" viewBox="0 0 260 230" aria-hidden="true">
 <g transform="rotate(6 130 115)">
 <path d="M58 29H218V211H58Z" fill="url(#hatch)"/><path d="M46 18H206V203H46Z" fill="#FBF7EE" stroke="#121D3A" stroke-width="2"/><path d="M48 20H204V201H48Z" fill="url(#dots)" opacity=".34"/><path d="M48 20H58V203H48ZM194 20H205V203H194Z" fill="url(#hatch)"/>
 <path d="M46 18H206V66L180 86H72L46 66Z" stroke="#121D3A" stroke-width="2" fill="#1440DB"/><path d="M48 20H204V65L178 83H74L48 65Z" fill="url(#mesh)" opacity=".65"/><path d="M53 24H198V62L175 78H78L53 62Z" fill="none" stroke="#FBF7EE" stroke-dasharray="3 2"/>
 <g fill="#E8921A" stroke="#121D3A" stroke-width="2"><circle cx="126" cy="67" r="14"/><circle cx="126" cy="109" r="14"/></g><path d="M129 65C148 55 146 80 125 88C101 98 109 122 127 109C156 88 99 83 119 65Q141 49 126 87L170 106" fill="none" stroke="#121D3A" stroke-width="2.3"/><circle cx="126" cy="67" r="4" fill="#FBF7EE"/><circle cx="126" cy="109" r="4" fill="#FBF7EE"/>
 <path d="M67 137H185V185H67Z" stroke="#1440DB" fill="#FBF7EE"/><text x="126" y="158" data-badge="7" text-anchor="middle" font-size="15" font-weight="900" fill="#1440DB"></text><path stroke="#1440DB" d="M74 166H178M74 173H119"/><text x="154" y="181" data-stamp="4" fill="#121D3A" font-size="12" font-weight="bold" text-anchor="middle"></text>
 </g></svg></template>
`,
);
function art(o) {
  const tpl = document.getElementById('art-' + o.icon) || $('#art-folder');
  const svg = tpl.content.firstElementChild.cloneNode(true);
  for (const field of ['badge', 'stamp']) {
    const el = svg.querySelector('[data-' + field + ']');
    if (el && o[field + '_text'])
      el.textContent = Array.from(o[field + '_text'])
        .slice(0, Number(el.dataset[field]))
        .join('');
  }
  return svg.outerHTML;
}
function avatar(i) {
  i %= 4;
  const shapes = [
    '<circle cx="30" cy="30" r="25"/>',
    '<path d="M30 2L59 53L3 53Z"/>',
    '<path d="M30 0L37 12L51 8L48 22L60 30L48 38L51 52L37 48L30 60L23 48L9 52L12 38L0 30L12 22L9 8L23 12Z"/>',
    '<rect x="6" y="7" width="48" height="46" rx="6" transform="rotate(-7 30 30)"/>',
  ];
  return `<svg class="avatar" viewBox="0 0 60 60" aria-hidden="true"><g fill="#e8921a" transform="translate(3 2)">${shapes[i]}</g><g fill="#1440db">${shapes[i]}</g><g fill="url(#mesh)" opacity=".4">${shapes[i]}</g><path d="M23 27V34M36 27V34" stroke="#fbf7ee" stroke-width="4"/><path d="M23 41Q30 ${i % 2 ? 38 : 47} 37 41" stroke="#ffcc62" stroke-width="3" fill="none"/></svg>`;
}
function download(blob, name) {
  let a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
const mask = (s) =>
  String(s).replace(/(?:[\w.+-]+@[\w.-]+|(?:\+?\d[ -]?){7,}|https?:\/\/\S+|\[已脱敏\])/gi, '＊＊');
function share(i) {
  const item = speeches()[i];
  stop();
  const player = $('[data-act=play]');
  if (player) player.textContent = '逐条播放';
  const c = document.createElement('canvas');
  c.width = 1080;
  c.height = 1560;
  const x = c.getContext('2d'),
    ink = '#1440DB',
    paper = '#FBF7EE',
    gold = '#E8921A',
    line = mask(item.safe_share_text).slice(0, 96);
  function rect(color, ...args) {
    x.fillStyle = color;
    x.fillRect(...args);
  }
  function text(s, size, y, color, left = 95) {
    x.fillStyle = color;
    x.font = `900 ${size}px "Microsoft YaHei",sans-serif`;
    x.fillText(s, left, y);
  }
  let lines = [''];
  x.font = '900 86px "Microsoft YaHei",sans-serif';
  for (const ch of line) {
    if (x.measureText(lines.at(-1) + ch).width > 888) lines.push('');
    lines[lines.length - 1] += ch;
  }
  const more = Math.max(0, lines.length - 4) * 124;
  c.height = 1560 + more;
  rect(ink, 0, 0, 1080, c.height);
  rect(paper, 39, 39, 1002, c.height - 78);
  rect(ink, 94, 207, 892, 6);
  text('言镜 / AI 视角', 45, 151, ink);
  text('“', 282, 497, ink);
  rect(gold, 91, 530 + (lines.length - 1) * 124, Math.min(875, lines.at(-1).length * 80), 39);
  lines.forEach((s, k) => text(s, 86, 550 + k * 124, ink));
  x.translate(0, more);
  text('—— ' + mask(item.speaker).slice(0, 18), 45, 1100, ink);
  for (let j = 0; j < 4; j++) {
    let cx = 208 + j * 220;
    x.beginPath();
    x.arc(cx, 1310, 90, 0, 7);
    x.fillStyle = j === i % 4 ? gold : ink;
    x.fill();
    for (let a = -75; a < 76; a += 11)
      for (let b = -75; b < 76; b += 11) if (a * a + b * b < 7000) rect('#ffffff70', cx + a, 1310 + b, 4, 4);
    rect(paper, cx - 27, 1287, 12, 27);
    rect(paper, cx + 15, 1287, 12, 27);
    rect(paper, cx - 20, 1341, 40, 6);
  }
  x.resetTransform();
  for (let j = 0; j < 70000; j++)
    rect(j % 2 ? '#ffffff48' : '#092f8f18', Math.random() * 1080, Math.random() * c.height, 2, 2);
  const d = modal(
    '保存前核对一次',
    `<p class="suggest">已按隐私清单打码，请再核对人名和画面中的细节。</p><img class="preview" width="1080" height="${c.height}" alt="${esc(line)}"><div class="center">${btn('确认没问题，保存 PNG', 'save', '', 'primary')}</div>`,
  );
  d.querySelector('img').src = c.toDataURL();
  d.querySelector('[data-act=save]').onclick = () =>
    c.toBlob((blob) => {
      if (blob) {
        download(blob, '言镜-AI视角.png');
        notify('已开始保存 PNG。');
      } else notify('图片生成失败，请重新打开预览。');
    });
}
