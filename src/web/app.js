const $ = (id) => document.getElementById(id);
const log = $('log'), input = $('input'), send = $('send'), modeButton = $('mode'), hint = $('hint');
const MODES = { chat: 'chat mode', brainstorm: 'brainstorm mode' };
const KINDS = { idea: 'idea', reframe: 'reframe', provocation: 'provocation', next_action: 'next action' };
const { brainstorm: BRAINSTORM, icq: ICQ } = window.FEATURES;
const RATINGS = ['not useful', 'useful', 'sparked something'];
let mode = null, busy = false, beta = false, requestAccess = '', miro = false;
// The conversation lives in this browser: what was shown, plus the signed memory the mentor needs.
const STORE = 'leadership.v1';
let saved = { entries: [], memory: null };

// ---------- building elements (never innerHTML: model and web text is untrusted)

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c != null));
  return node;
}

function link(url, text) {
  if (!/^https?:\/\//i.test(url || '')) return document.createTextNode(text);
  return el('a', { href: url, target: '_blank', rel: 'noopener noreferrer', textContent: text });
}

// **bold**, *italic*, [text](url) and bare links
function inline(text) {
  const out = document.createDocumentFragment();
  const pattern = /\*\*(.+?)\*\*|\*([^*\s][^*]*?)\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s)>\]]+)/g;
  let last = 0;
  for (const m of text.matchAll(pattern)) {
    out.append(text.slice(last, m.index));
    if (m[1]) out.append(el('strong', {}, inline(m[1])));
    else if (m[2]) out.append(el('em', {}, inline(m[2])));
    else if (m[3]) out.append(link(m[4], m[3]));
    else {
      const url = m[5].replace(/[.,;:!?]+$/, '');
      out.append(link(url, url), m[5].slice(url.length));
    }
    last = m.index + m[0].length;
  }
  out.append(text.slice(last));
  return out;
}

function prose(text) {
  const out = document.createDocumentFragment();
  let list = null, para = [];
  const flush = () => {
    if (para.length) out.append(el('p', {}, inline(para.join(' '))));
    para = [];
  };
  for (const line of text.split('\n')) {
    const item = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)/);
    if (item) {
      flush();
      if (!list) out.append(list = el('ul'));
      list.append(el('li', {}, inline(item[1])));
      continue;
    }
    list = null;
    if (line.trim()) para.push(line.replace(/^#+\s*/, ''));
    else flush();
  }
  flush();
  return out;
}

// ---------- messages

function atBottom() { return log.scrollHeight - log.scrollTop - log.clientHeight < 80; }

function show(node, follow = true) {
  log.append(node);
  if (follow) log.scrollTop = log.scrollHeight;
  return node;
}

function bubble(...children) {
  return el('div', { className: 'msg agent' }, el('div', { className: 'bubble' }, ...children));
}

let typingNode = null;
function typing(label) {
  if (!label) { typingNode?.remove(); typingNode = null; return; }
  const dots = el('span', { className: 'dots', ariaHidden: 'true' }, el('i'), el('i'), el('i'));
  const fresh = el('div', { className: 'typing' }, el('span', { textContent: label }), dots);
  if (typingNode?.firstChild.textContent === label) { log.append(typingNode); return; }
  typingNode?.remove();
  typingNode = show(fresh, atBottom());
}

function keep(entry) {
  saved.entries.push(entry);
}

function persist() {
  try { localStorage.setItem(STORE, JSON.stringify(saved)); } catch {
    hint.textContent = "This browser isn't saving the conversation.";
  }
}

function restore() {
  try {
    const data = JSON.parse(localStorage.getItem(STORE));
    if (data?.memory && Array.isArray(data.entries)) saved = data;
  } catch { /* nothing usable saved */ }
}

function draw(e) {
  if (e.type === 'user') show(el('div', { className: 'msg user', textContent: e.text }));
  else if (e.type === 'text_done') show(bubble(prose(e.text), reading(e.sources) ?? ''));
  else if (e.type === 'question') show(bubble(el('p', {}, inline(e.question))));
  else if (e.type === 'ideas') showIdeas(e);
  else if (e.type === 'recommendation') showRecommendation(e);
}

// A random number, so one person gets one beta try. Not linked to who you are.
function visitorId() {
  try {
    let id = localStorage.getItem('leadership.visitor');
    if (!id) localStorage.setItem('leadership.visitor', id = crypto.randomUUID());
    return id;
  } catch { return ''; }
}

function accessToken() {
  const found = location.hash.match(/^#access=([\w.-]+)$/);
  try {
    if (found) {
      localStorage.setItem('leadership.access', found[1]);
      history.replaceState(null, '', location.pathname);
    }
    return localStorage.getItem('leadership.access');
  } catch { return found?.[1] ?? null; }
}

function citation(who, c) {
  const name = `${c.concept}, ${who}`;
  return [c.url ? link(c.url, name) : `${name} (link not found)`, ` · ${c.work}`];
}

function refs(item) {
  return el('span', { className: 'refs' }, ...citation('Simon Sinek', item.sinek), el('br'),
    ...citation('Brené Brown', item.brown));
}

// Rating buttons and a note box under an answer. Both are remembered with the conversation,
// and notes are saved with the answer so they can be used to evaluate the mentor later.
function feedback(item, entry, title) {
  const state = ((entry.feedback ??= {})[item.id] ??= {});
  const buttons = el('div', { className: 'rating', role: 'group', ariaLabel: 'Rate this' });
  RATINGS.forEach((label, i) => {
    const button = el('button', { type: 'button', textContent: label, ariaPressed: String(state.rating === i + 1) });
    button.onclick = async () => {
      if (busy) return;
      try {
        await api('/api/ratings', { item_id: item.id, title: title.slice(0, 300), rating: i + 1 });
        for (const b of buttons.children) b.ariaPressed = String(b === button);
        state.rating = i + 1;
        persist();
      } catch (e) { hint.textContent = e.message; }
    };
    buttons.append(button);
  });

  const note = el('input', { type: 'text', maxLength: 2000, value: state.note ?? '',
    placeholder: 'Add a note: what helped, what was off?', ariaLabel: `Note on: ${title}` });
  const save = el('button', { type: 'submit', textContent: 'Save note', disabled: true });
  const status = el('span', { className: 'note-status', role: 'status', textContent: state.note ? 'Saved' : '' });
  note.oninput = () => {
    save.disabled = !note.value.trim() || note.value.trim() === state.note;
    status.textContent = note.value.trim() === state.note ? 'Saved' : '';
  };
  const form = el('form', { className: 'note' }, note, save, status);
  form.onsubmit = async (event) => {
    event.preventDefault();
    const text = note.value.trim();
    if (!text || busy) return;
    save.disabled = true;
    status.textContent = 'Saving...';
    try {
      await api('/api/annotations', { item_id: item.id, comment: text, rating: state.rating ?? null, memory: saved.memory });
      state.note = text;
      persist();
      status.textContent = 'Saved';
    } catch (e) {
      status.textContent = e.message;
      save.disabled = false;
    }
  };
  return el('div', { className: 'feedback' }, buttons, form);
}

function reading(items) {
  if (!items.length) return null;
  return el('div', { className: 'reading' }, el('strong', { textContent: 'Further reading' }),
    el('ul', {}, ...items.map((r) => el('li', {}, link(r.url, r.title)))));
}

function showIdeas(e) {
  const board = miro ? miroBoard(e) : null;
  const box = bubble();
  box.classList.add('wide');
  const groups = new Map();
  for (const idea of e.ideas) groups.set(idea.theme, [...(groups.get(idea.theme) || []), idea]);
  for (const [theme, ideas] of groups) {
    box.firstChild.append(el('h2', { className: 'theme', textContent: theme }),
      el('ul', { className: 'ideas' }, ...ideas.map((i) => el('li', {},
        board?.tick(i), el('span', { className: `kind ${i.kind}`, textContent: KINDS[i.kind] }),
        el('strong', { textContent: i.title }), el('br'), inline(i.text), refs(i), feedback(i, e, i.title)))));
  }
  box.firstChild.append(board?.bar ?? '', reading(e.further_reading) || '', el('p', { className: 'closing' }, inline(e.closing)));
  showFromTop(box);
}

// Miro (local only): tick ideas, then post them to the board as sticky notes.
// What is on the board is remembered with the conversation, so nothing is posted twice.
function miroBoard(entry) {
  const state = (entry.miro ??= { on: [], url: null });
  const ticks = new Map();
  const button = el('button', { type: 'button', textContent: 'Post to Miro', disabled: true });
  const status = el('span', { className: 'note-status', role: 'status' });
  const fresh = () => [...ticks].filter(([, b]) => b.checked && !b.disabled).map(([id]) => id);
  const sync = () => {
    for (const id of state.on) if (ticks.has(id)) Object.assign(ticks.get(id), { checked: true, disabled: true });
    button.disabled = !fresh().length;
  };
  const say = (...parts) => status.replaceChildren(...parts,
    ...(state.url ? [' ', link(state.url, 'Open the board')] : []));

  button.onclick = async () => {
    const ids = fresh();
    if (busy || !ids.length) return;
    setBusy(true);
    button.disabled = true;
    say('Posting...');
    try {
      const r = await (await api('/api/miro', { item_ids: ids, memory: saved.memory })).json();
      saved.memory = r.memory;
      state.on.push(...r.on_board.filter((id) => !state.on.includes(id)));
      if (r.posted) state.url = r.board_url;
      persist();
      const done = `Posted ${r.posted} ${r.posted === 1 ? 'idea' : 'ideas'} to Miro.`;
      say(...(r.error ? [r.posted ? `${done} ${r.error}` : r.error] : [done]));
    } catch (err) { say(err.message); }
    setBusy(false);
    sync();
  };
  if (state.url) say('On Miro.');
  return {
    tick(idea) {
      const box = el('input', { type: 'checkbox', ariaLabel: `Choose for Miro: ${idea.title}` });
      box.onchange = sync;
      ticks.set(idea.id, box);
      queueMicrotask(sync);
      return el('label', { className: 'miro-tick', title: 'Choose for Miro' }, box);
    },
    bar: el('div', { className: 'miro' }, button, status),
  };
}

function showRecommendation(e) {
  const box = bubble(el('p', {}, el('strong', {}, inline(e.headline))), prose(e.body),
    el('p', { className: 'first-step' }, el('strong', { textContent: 'This week: ' }), inline(e.first_step)),
    refs(e), feedback(e, e, e.headline), reading(e.further_reading));
  box.classList.add('wide');
  showFromTop(box);
}

// Long answers: start reading at the top, not the end.
function showFromTop(box) {
  show(box, false);
  log.scrollTop += box.getBoundingClientRect().top - log.getBoundingClientRect().top - 16;
}

// ---------- talking to the server

const UNREACHABLE = window.API ? "I can't be reached right now. Please try again later."
  : "I can't reach the local server. Is it still running?";

async function api(path, body) {
  let response;
  try {
    response = await fetch(window.API + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) });
  } catch { throw new Error(UNREACHABLE); }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw Object.assign(new Error(typeof data.detail === 'string' ? data.detail : 'That message could not be sent.'),
      { requestAccess: data.request_access });
  }
  return response;
}

async function* events(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const parts = buffer.split('\n\n');
    buffer = parts.pop();
    for (const part of parts) if (part.startsWith('data: ')) yield JSON.parse(part.slice(6));
  }
}

async function submit() {
  const text = input.value.trim();
  if (!text || busy || !mode) return;
  setBusy(true);
  const mine = show(el('div', { className: 'msg user', textContent: text }));
  input.value = '';
  grow();
  typing('Typing...');
  let streaming = null, raw = '', failed = null, finished = false, limited = false, memory = null;
  const entries = [{ type: 'user', text }];
  const shown = [];
  try {
    const response = await api('/api/messages', { text, mode, memory: saved.memory, access: accessToken(), visitor: visitorId() });
    for await (const e of events(response)) {
      if (['text_done', 'question', 'ideas', 'recommendation'].includes(e.type)) entries.push(e);
      const follow = atBottom();
      if (e.type === 'text_delta') {
        if (!streaming) { typing(null); shown.push(streaming = show(bubble(), follow)); raw = ''; }
        raw += e.text;
        // Links appear only once the server has checked them.
        streaming.firstChild.replaceChildren(prose(raw.replace(/\[([^\]]*)\]\([^)]*\)?/g, '$1').replace(/https?:\/\/\S+/g, '…')));
        if (follow) log.scrollTop = log.scrollHeight;
      } else if (e.type === 'text_done') {
        if (!streaming) shown.push(streaming = show(bubble(), follow));
        streaming.firstChild.replaceChildren(prose(e.text), reading(e.sources) ?? '');
        streaming = null;
        if (follow) log.scrollTop = log.scrollHeight;
        typing('Typing...');
      } else if (e.type === 'status') {
        typing(e.status === 'searching' ? 'Looking for sources...' : 'Typing...');
      } else if (e.type === 'question') {
        typing(null);
        shown.push(show(bubble(el('p', {}, inline(e.question)))));
      } else if (e.type === 'ideas') { typing(null); showIdeas(e); shown.push(log.lastChild); }
      else if (e.type === 'recommendation') { typing(null); showRecommendation(e); shown.push(log.lastChild); }
      else if (e.type === 'memory') memory = e.memory;
      else if (e.type === 'error') failed = e.message;
      else if (e.type === 'done') finished = true;
    }
    if (!finished && !failed) failed = 'The connection dropped before I finished. Please send that again.';
  } catch (e) {
    failed = e instanceof TypeError ? 'The connection dropped before I finished. Please send that again.'
      : e.message || 'Something went wrong. Please send it again.';
    limited = e.requestAccess;
  }
  typing(null);
  if (failed) {
    // The server forgot this turn, so take it off the screen and hand the text back.
    for (const node of shown) node.remove();
    mine.remove();
    const box = bubble(el('p', { textContent: failed }),
      limited && requestAccess ? el('p', {}, link(requestAccess, 'Request more access')) : null);
    box.classList.add('error');
    show(box);
    input.value = text;
    grow();
  } else {
    entries.forEach(keep);
    saved.memory = memory;
    persist();
    $('forget').hidden = false;
  }
  setBusy(false);
}

// ---------- controls

function setBusy(value) {
  busy = value;
  send.disabled = value || !mode;
  modeButton.disabled = value;
  $('forget').disabled = value;
  if (!value) input.focus();
}

function setMode(next, announce = true) {
  const changed = mode && mode !== next;
  mode = next;
  modeButton.hidden = !BRAINSTORM;
  modeButton.className = mode;
  modeButton.textContent = `▸▸ ${MODES[mode]}`;
  modeButton.setAttribute('aria-label', `${MODES[mode]}. Switch mode`);
  hint.textContent = BRAINSTORM ? 'shift+tab to switch' : '';
  input.disabled = false;
  input.placeholder = mode === 'chat' ? "What's on your mind?" : 'What are you trying to solve or prepare?';
  if (changed && announce) show(el('div', { className: 'note', textContent: `Switched to ${MODES[mode]}` }));
  setBusy(busy);
}

const otherMode = () => (mode === 'chat' ? 'brainstorm' : 'chat');

function grow() {
  input.style.height = 'auto';
  input.style.height = `${input.scrollHeight}px`;
}

function syncSkin() {
  $('skin').hidden = !ICQ;
  const on = document.documentElement.classList.contains('icq');
  $('skin').textContent = on ? 'Back to today' : 'ICQ mode';
  $('skin').ariaPressed = String(on);
}

$('skin').onclick = () => {
  const on = document.documentElement.classList.toggle('icq');
  try { localStorage.setItem('skin', on ? 'icq' : ''); } catch { /* not remembered */ }
  syncSkin();
};
// Two clicks instead of a pop-up, because this cannot be undone.
$('forget').onclick = () => {
  if ($('forget').dataset.sure) {
    try { localStorage.removeItem(STORE); } catch { /* nothing saved */ }
    location.reload();
    return;
  }
  $('forget').dataset.sure = '1';
  $('forget').textContent = beta ? 'Delete for good? (it may have been your beta try)' : 'Delete for good?';
  setTimeout(() => { delete $('forget').dataset.sure; $('forget').textContent = 'Delete conversation'; }, 5000);
};
modeButton.onclick = () => { if (!busy) setMode(otherMode()); };
$('form').onsubmit = (e) => { e.preventDefault(); submit(); };
input.oninput = grow;
input.onkeydown = (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
  // Only in the message box, so Shift+Tab still moves focus everywhere else.
  if (e.key === 'Tab' && e.shiftKey && BRAINSTORM && mode && !busy) { e.preventDefault(); setMode(otherMode()); }
};

// ---------- hello

async function start() {
  restore();
  syncSkin();
  typing('Typing...');
  const pause = new Promise((r) => setTimeout(r, 1500));
  const health = window.API === null ? null : await fetch(`${window.API}/api/health`).then((r) => r.json()).catch(() => null);
  await pause;
  typing(null);
  beta = Boolean(health?.beta);
  miro = Boolean(health?.miro) && !beta;
  requestAccess = health?.request_access ?? '';
  $('beta').hidden = !beta;
  accessToken();
  const pick = (m) => {
    for (const b of choices.children) b.disabled = true;
    show(el('div', { className: 'msg user', textContent: m === 'chat' ? 'Just chat' : 'Brainstorm together' }));
    setMode(m, false);
    show(bubble(el('p', { textContent: m === 'chat'
      ? "Lovely. Tell me what's going on: a challenge, a decision, or something that won't leave you alone. I'll ask a few questions first."
      : "Great. What problem are you trying to solve, or what are you preparing for? I'll come back with ideas, and you can dig into any of them." })));
  };
  const choices = el('div', { className: 'choices' },
    el('button', { type: 'button', textContent: 'Just chat', onclick: () => pick('chat') }),
    el('button', { type: 'button', textContent: 'Brainstorm together', onclick: () => pick('brainstorm') }));
  show(bubble(
    el('p', { textContent: "Hello, how nice that you're here! I'm your leadership mentor, inspired by the ideas of Simon Sinek and Brené Brown." }),
    el('p', { textContent: BRAINSTORM ? 'Would you like to just chat, or shall we brainstorm together?'
      : "Tell me what's going on: a challenge, a decision, or something that won't leave you alone. I'll ask a few questions first." }),
    beta && !saved.memory ? el('p', { className: 'small' }, 'This is a beta with one conversation each. Your messages go to Anthropic to write the answers, '
      + 'and searches for sources go to web search. The conversation is saved only in this browser. I record technical numbers such as time and '
      + 'tokens, your ratings, notes you write on an answer (saved with that answer), and a scrambled version of your IP address to limit the beta (removed after 90 days). Please leave out real names.') : null,
    BRAINSTORM && !saved.memory ? choices : null));
  if (saved.memory) {
    show(el('div', { className: 'note', textContent: 'Your conversation so far' }));
    for (const e of saved.entries) draw(e);
    $('forget').hidden = false;
    log.scrollTop = log.scrollHeight;
  }
  if (!BRAINSTORM || saved.memory) setMode('chat', false);
  if (window.API === null) {
    input.disabled = send.disabled = true;
    input.placeholder = '';
    show(bubble(el('p', { textContent: "The beta isn't open yet. Please come back later!" }))).classList.add('error');
    return;
  }
  if (!health?.ready) {
    show(bubble(el('p', { textContent: health && !beta
      ? 'One thing first: there is no API key yet, so I can’t answer. Copy .env.example to .env, add your ANTHROPIC_API_KEY, and restart the server.'
      : UNREACHABLE }))).classList.add('error');
  }
}
start();
