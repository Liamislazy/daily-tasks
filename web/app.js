'use strict';

/* ============================================================ basics */
const TOKEN = new URLSearchParams(location.search).get('t') || '';
const WINDOW_ID = Math.random().toString(36).slice(2);
const HOUR = 48;          // px per hour in the timeline (matches --hour)
const SNAP = 15;          // minutes
const COLORS = ['blue', 'purple', 'green', 'orange', 'pink', 'yellow', 'red', 'gray'];

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const pad = n => String(n).padStart(2, '0');
const ymd = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseYmd = s => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const addDays = (s, n) => { const d = parseYmd(s); d.setDate(d.getDate() + n); return ymd(d); };
const today = () => ymd(new Date());
const fmtTime = d => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

function isoLocal(d) {
  const off = -d.getTimezoneOffset(), a = Math.abs(off);
  return `${ymd(d)}T${fmtTime(d)}:00${off >= 0 ? '+' : '-'}${pad(Math.floor(a / 60))}:${pad(a % 60)}`;
}

function dueLabel(due) {
  if (!due) return '';
  const diff = Math.round((parseYmd(due) - parseYmd(today())) / 864e5);
  if (diff === 0) return 'Today';
  if (diff === 1) return 'Tomorrow';
  if (diff === -1) return 'Yesterday';
  if (diff < 0) return `${-diff} days ago`;
  if (diff < 7) return parseYmd(due).toLocaleDateString([], { weekday: 'long' });
  return parseYmd(due).toLocaleDateString([], { day: 'numeric', month: 'short' });
}

function nextSlot() {
  const d = new Date();
  d.setMinutes(Math.ceil((d.getMinutes() + 1) / SNAP) * SNAP, 0, 0);
  return d.getHours() >= 23 ? '09:00' : fmtTime(d);
}

/* ============================================================== api */
async function api(path, body) {
  const opts = { headers: { 'X-Token': TOKEN } };
  if (body !== undefined) {
    opts.method = 'POST';
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch('/api/' + path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function toast(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove('show'), 3500);
}

/** Run a mutation; on failure show it, and either way re-sync from Google shortly after. */
async function act(promise, okMsg) {
  try {
    const r = await promise;
    if (okMsg) toast(okMsg);
    return r;
  } catch (e) {
    toast('⚠️ ' + e.message);
    return null;
  } finally {
    scheduleSync();
  }
}

let syncTimer;
function scheduleSync() {
  clearTimeout(syncTimer);
  syncTimer = setTimeout(() => load(true), 1500);
}

/* ============================================================ state */
const VIEWS = ['today', 'board', 'lists'];
const S = {
  lists: [], tasks: [], events: [], todayEvents: [],
  day: today(),
  view: VIEWS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'board',
  q: '', loaded: false, error: null, lastLoad: 0,
  peek: null, adding: null, showDone: {},
  dragging: null, renderPending: false, evDrag: false, scrolledDay: null,
};

async function load(quiet) {
  if (!quiet && !S.loaded) render();
  try {
    const d = await api('state?day=' + S.day);
    S.lists = d.lists;
    S.tasks = d.tasks;
    S.events = sortEvents(d.events);
    if (S.day === today()) S.todayEvents = S.events;
    S.loaded = true;
    S.error = null;
    S.lastLoad = Date.now();
  } catch (e) {
    S.error = e.message;
    if (S.loaded) toast('⚠️ ' + e.message);
  }
  render();
}

/** All-day first, then by start time (events arrive grouped per calendar). */
const sortEvents = evs => evs.sort((a, b) => (b.all_day - a.all_day) || (new Date(a.start) - new Date(b.start)));
const findTask = id => S.tasks.find(t => t.id === id);
const listName = id => S.lists.find(l => l.id === id)?.title || '';
const listColor = id => COLORS[Math.max(0, S.lists.findIndex(l => l.id === id)) % COLORS.length];
const visible = t => !S.q || `${t.title} ${t.notes}`.toLowerCase().includes(S.q);
const byDuePos = (a, b) => (a.due || '9999').localeCompare(b.due || '9999') || a.position.localeCompare(b.position);
const defaultList = () => S.lists[0]?.id;

/* ========================================================== render */
function render() {
  if (S.dragging) { S.renderPending = true; return; }
  const keep = captureInput();
  $$('.tab').forEach(b => b.classList.toggle('active', b.dataset.view === S.view));
  $('#sub').textContent = new Date().toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  const v = $('#view');
  if (!S.loaded) v.innerHTML = S.error ? errorHtml(S.error) : loadingHtml();
  else v.innerHTML = S.view === 'today' ? todayHtml() : S.view === 'board' ? boardHtml() : listsHtml();
  renderCal();
  restoreInput(keep);
}

const loadingHtml = () => `
  <div class="loading"><div class="spinner"></div>Connecting to Google… first time? Finish signing in in the browser window that opened.</div>
  <div class="board">${[0, 1, 2].map(() => `<div class="column"><div class="stack">${'<div class="skeleton"></div>'.repeat(3)}</div></div>`).join('')}</div>`;

const errorHtml = err => `<div class="loading">⚠️ ${esc(err)} <button class="btn" data-retry>Retry</button></div>`;

function cardHtml(t, { showList = true, child = false } = {}) {
  const t0 = today();
  const overdue = !t.done && t.due && t.due < t0;
  const meta = [];
  if (t.due) meta.push(`<span class="pill ${overdue ? 'c-red' : t.due === t0 ? 'c-blue' : 'c-gray'}">📅 ${esc(dueLabel(t.due))}</span>`);
  if (showList && S.lists.length > 1) meta.push(`<span class="pill c-${listColor(t.list_id)}">${esc(listName(t.list_id))}</span>`);
  if (t.notes) meta.push(`<span class="notes-icon" title="${esc(t.notes)}">≡ notes</span>`);
  return `<div class="card${t.done ? ' done' : ''}${child ? ' child' : ''}" draggable="true" data-task="${esc(t.id)}">`
    + `<div class="card-row"><button class="check${t.done ? ' on' : ''}" data-check="${esc(t.id)}" aria-label="Mark done"></button>`
    + `<div class="title">${esc(t.title)}</div></div><div class="meta">${meta.join('')}</div></div>`;
}

function newRowHtml(key, label = 'New') {
  return S.adding === key
    ? `<input class="new-input" data-new="${esc(key)}" placeholder="Type a name, Enter to save" autocomplete="off">`
    : `<button class="new-row" data-add="${esc(key)}">＋ ${label}</button>`;
}

/* ---- board: columns by due date; dragging a card between columns changes its date */
function boardColumns() {
  const t = today(), tm = addDays(t, 1);
  return [
    { key: 'overdue', title: 'Overdue', color: 'red', match: x => !x.done && x.due && x.due < t },
    { key: 'today', title: 'Today', color: 'blue', match: x => !x.done && x.due === t, due: t },
    { key: 'tomorrow', title: 'Tomorrow', color: 'purple', match: x => !x.done && x.due === tm, due: tm },
    { key: 'upcoming', title: 'Upcoming', color: 'orange', match: x => !x.done && x.due > tm, due: addDays(t, 7), hint: 'drop = in 1 week' },
    { key: 'nodate', title: 'No date', color: 'gray', match: x => !x.done && !x.due, due: null },
    { key: 'done', title: 'Done today', color: 'green', match: x => x.done, done: true },
  ];
}
const column = key => boardColumns().find(c => c.key === key);
const droppable = c => c && (c.done || c.due !== undefined);

function boardHtml() {
  return `<div class="board">${boardColumns().map(c => {
    const items = S.tasks.filter(x => c.match(x) && visible(x)).sort(byDuePos);
    if (!items.length && !droppable(c)) return '';  // e.g. no overdue tasks: hide the column
    return `<div class="column${items.length ? '' : ' empty'}" data-col="${c.key}">
      <div class="col-head"><span class="pill c-${c.color}">${c.title}</span><span class="count">${items.length}</span>${c.hint ? `<span class="hint">${c.hint}</span>` : ''}</div>
      <div class="col-cards">${items.map(x => cardHtml(x)).join('')}</div>
      ${droppable(c) && !c.done ? newRowHtml('col:' + c.key) : ''}
    </div>`;
  }).join('')}</div>`;
}

/* ---- lists: one column per Google Tasks list; drag to reorder or move between lists */
function listsHtml() {
  const cols = S.lists.map(l => {
    const mine = S.tasks.filter(t => t.list_id === l.id);
    const open = mine.filter(t => !t.done);
    const done = mine.filter(t => t.done && visible(t));
    const ids = new Set(open.map(t => t.id));
    const byPos = (a, b) => a.position.localeCompare(b.position);
    const blocks = open.filter(t => !t.parent || !ids.has(t.parent)).sort(byPos).map(t => {
      const kids = open.filter(k => k.parent === t.id && visible(k)).sort(byPos);
      if (!visible(t) && !kids.length) return '';
      return `<div class="block" data-block="${esc(t.id)}">${cardHtml(t, { showList: false })}${kids.map(k => cardHtml(k, { showList: false, child: true })).join('')}</div>`;
    }).join('');
    const showDone = S.showDone[l.id];
    return `<div class="column" data-list="${esc(l.id)}">
      <div class="col-head"><span class="pill c-${listColor(l.id)}">${esc(l.title)}</span><span class="count">${open.length}</span></div>
      <div class="col-cards" data-sortable>${blocks}</div>
      ${newRowHtml('list:' + l.id)}
      ${done.length ? `<button class="completed-toggle" data-toggle-done="${esc(l.id)}">${showDone ? '▾' : '▸'} Completed today (${done.length})</button>
        ${showDone ? `<div class="col-cards">${done.map(t => cardHtml(t, { showList: false })).join('')}</div>` : ''}` : ''}
    </div>`;
  }).join('');
  return `<div class="board">${cols}<div class="add-list">${newRowHtml('newlist', 'Add a list')}</div></div>`;
}

/* ---- today: the morning briefing */
function todayHtml() {
  const t = today();
  const open = S.tasks.filter(x => !x.done && visible(x));
  const overdue = open.filter(x => x.due && x.due < t).sort(byDuePos);
  const dueToday = open.filter(x => x.due === t).sort(byDuePos);
  const soon = open.filter(x => x.due > t && x.due <= addDays(t, 3)).sort(byDuePos);
  const undated = open.filter(x => !x.due).sort(byDuePos);
  const doneToday = S.tasks.filter(x => x.done).length;
  const evs = S.todayEvents;
  const h = new Date().getHours();
  const greet = h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening';
  const now = new Date();
  const s = n => (n === 1 ? '' : 's');

  const agenda = evs.length ? evs.map((e, i) => {
    const time = e.all_day ? 'All day' : `${fmtTime(new Date(e.start))} – ${fmtTime(new Date(e.end))}`;
    const past = !e.all_day && new Date(e.end) < now;
    return `<div class="agenda-item${past ? ' past' : ''}" data-tev="${i}" role="button">
      <span class="t">${time}</span><span class="dot" style="background:${esc(e.color)}"></span>
      <span><b>${esc(e.title)}</b> <span style="color:var(--muted)">${esc([e.location, e.calendar].filter(Boolean).join(' · '))}</span></span></div>`;
  }).join('') : '<div class="empty">Nothing on your calendar today.</div>';

  const section = (title, items, color, col, emptyMsg) => (items.length || col) ? `
    <div class="section-title"><span class="pill c-${color}">${title}</span><span class="count">${items.length}</span></div>
    <div class="stack zone"${col ? ` data-col="${col}"` : ''}>${items.map(x => cardHtml(x)).join('') || `<div class="empty">${emptyMsg}</div>`}
    ${col ? newRowHtml('col:' + col, col === 'today' ? 'Add a task for today' : 'New') : ''}</div>` : '';

  return `<div class="today">
    <div class="hero"><h2>${greet} 👋</h2>
      <div class="chips">
        <span class="pill c-blue">📅 ${evs.length} event${s(evs.length)}</span>
        <span class="pill c-purple">✅ ${dueToday.length} due today</span>
        ${overdue.length ? `<span class="pill c-red">⏰ ${overdue.length} overdue</span>` : ''}
        ${doneToday ? `<span class="pill c-green">🎉 ${doneToday} done today</span>` : ''}
      </div></div>
    <div class="section-title">Agenda</div><div class="stack">${agenda}</div>
    ${section('Overdue', overdue, 'red')}
    ${section('Due today', dueToday, 'blue', 'today', 'No tasks due today 🎉')}
    ${section('Next 3 days', soon, 'orange')}
    ${section('No date', undated.slice(0, 8), 'gray', 'nodate', 'Nothing here')}
  </div>`;
}

/* ---- keep an inline "new task" input alive across re-renders */
function captureInput() {
  const el = $('.new-input');
  return el ? { key: el.dataset.new, value: el.value, focused: document.activeElement === el } : null;
}
function restoreInput(keep) {
  if (!keep) return;
  const el = $$('.new-input').find(i => i.dataset.new === keep.key);
  if (!el) return;
  el.value = keep.value;
  if (keep.focused) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
}

/* ========================================================= calendar */
function layoutEvents(evs) {
  const day0 = parseYmd(S.day).getTime();
  const items = evs.map(({ e, i }) => {
    const s = Math.max(0, (new Date(e.start) - day0) / 6e4);
    const en = Math.min(1440, (new Date(e.end) - day0) / 6e4);
    return { e, i, s, en: Math.max(en, s + 15) };
  }).sort((a, b) => a.s - b.s || b.en - a.en);
  // Greedy column packing within clusters of overlapping events.
  const out = [];
  let cluster = [], colEnds = [], clusterEnd = -1;
  const flush = () => { cluster.forEach(c => (c.cols = colEnds.length)); out.push(...cluster); cluster = []; colEnds = []; };
  for (const it of items) {
    if (cluster.length && it.s >= clusterEnd) flush();
    let c = colEnds.findIndex(end => end <= it.s);
    if (c < 0) { c = colEnds.length; colEnds.push(0); }
    colEnds[c] = it.en;
    it.col = c;
    cluster.push(it);
    clusterEnd = Math.max(cluster.length > 1 ? clusterEnd : -1, it.en);
  }
  flush();
  return out;
}

function renderCal() {
  if (S.evDrag) return;
  const d = parseYmd(S.day);
  const isToday = S.day === today();
  $('#cal-day').innerHTML = `${isToday ? 'Today' : esc(d.toLocaleDateString([], { weekday: 'long' }))}`
    + `<small>${esc(d.toLocaleDateString([], { day: 'numeric', month: 'long', year: 'numeric' }))}</small>`;

  const indexed = S.events.map((e, i) => ({ e, i }));
  $('#all-day').innerHTML = indexed.filter(x => x.e.all_day)
    .map(({ e, i }) => `<div class="ev-chip" style="background:${esc(e.color)}" data-ev="${i}">${esc(e.title)}</div>`).join('');

  let html = '';
  for (let h = 0; h < 24; h++) {
    html += `<div class="hour-line" style="top:${h * HOUR}px"></div>`;
    if (h) html += `<div class="hour-label" style="top:${h * HOUR}px">${pad(h)}:00</div>`;
  }
  const now = new Date();
  for (const it of layoutEvents(indexed.filter(x => !x.e.all_day))) {
    const { e } = it;
    const top = it.s * HOUR / 60, height = Math.max(18, (it.en - it.s) * HOUR / 60) - 2, w = 100 / it.cols;
    const past = new Date(e.end) < now;
    html += `<div class="event${e.editable ? ' editable' : ''}${past ? ' past' : ''}" data-ev="${it.i}"
      style="--ev:${esc(e.color)};top:${top}px;height:${height}px;left:calc(${it.col * w}% + 1px);width:calc(${w}% - 3px)">
      <div class="et">${esc(e.title)}</div>${height > 32 ? `<div class="es">${fmtTime(new Date(e.start))} – ${fmtTime(new Date(e.end))}</div>` : ''}
      ${e.editable ? '<div class="resize"></div>' : ''}</div>`;
  }
  if (isToday) html += `<div class="now-line" style="top:${(now.getHours() * 60 + now.getMinutes()) * HOUR / 60}px"></div>`;
  $('#timeline').innerHTML = html;

  if (S.scrolledDay !== S.day) {
    S.scrolledDay = S.day;
    const focusMin = isToday ? now.getHours() * 60 + now.getMinutes() : 8 * 60;
    // After layout settles (the window may still be sizing itself on first paint).
    setTimeout(() => { $('#tl-scroll').scrollTop = Math.max(0, (focusMin - 90) * HOUR / 60); }, 50);
  }
}

async function setDay(d) {
  S.day = d;
  S.events = [];
  renderCal();
  try {
    const r = await api('events?day=' + d);
    if (S.day !== d) return;
    S.events = sortEvents(r.events);
    if (d === today()) S.todayEvents = S.events;
    renderCal();
  } catch (e) {
    toast('⚠️ ' + e.message);
  }
}

function createEvent(title, start, end, description = '') {
  const ev = { id: 'tmp-' + Date.now(), calendar_id: 'primary', calendar: '', color: '#2383e2', title, all_day: false,
               start: isoLocal(start), end: isoLocal(end), location: '', link: '', editable: false };
  if (ymd(start) === S.day) { S.events.push(ev); renderCal(); }
  act(api('event/create', { title, start: ev.start, end: ev.end, description }),
      `📅 Scheduled “${title}” ${ymd(start) === today() ? 'today' : dueLabel(ymd(start)).toLowerCase()} at ${fmtTime(start)}`);
}

/* drag events on the timeline to move them, drag their bottom edge to resize */
$('#timeline').addEventListener('pointerdown', e => {
  const el = e.target.closest('.event');
  if (!el || e.button !== 0) return;
  const ev = S.events[+el.dataset.ev];
  const resize = e.target.classList.contains('resize');
  const st = { y0: e.clientY, top0: el.offsetTop, h0: el.offsetHeight, moved: false, d: 0 };
  const snapPx = HOUR * SNAP / 60;
  el.setPointerCapture(e.pointerId);
  S.evDrag = true;

  const move = m => {
    const dy = m.clientY - st.y0;
    if (Math.abs(dy) > 4) st.moved = true;
    if (!st.moved || !ev.editable) return;
    el.classList.add('moving');
    st.d = Math.round(dy / snapPx) * snapPx;
    if (resize) el.style.height = Math.max(snapPx - 2, st.h0 + st.d) + 'px';
    else el.style.top = Math.min(Math.max(0, st.top0 + st.d), 24 * HOUR - st.h0) + 'px';
  };
  const up = () => {
    el.removeEventListener('pointermove', move);
    el.removeEventListener('pointerup', up);
    el.removeEventListener('pointercancel', up);
    S.evDrag = false;
    if (!st.moved) return openEventPeek(ev);
    if (!ev.editable) { toast("This event isn't yours to move"); return renderCal(); }
    if (!st.d) return renderCal();
    const mins = st.d * 60 / HOUR;
    const s = new Date(ev.start), en = new Date(ev.end);
    if (!resize) s.setMinutes(s.getMinutes() + mins);
    en.setMinutes(en.getMinutes() + mins);
    if (en <= s) return renderCal();
    ev.start = isoLocal(s);
    ev.end = isoLocal(en);
    renderCal();
    act(api('event/move', { calendar_id: ev.calendar_id, id: ev.id, start: ev.start, end: ev.end }),
        `Moved “${ev.title}” to ${fmtTime(s)} – ${fmtTime(en)}`);
  };
  el.addEventListener('pointermove', move);
  el.addEventListener('pointerup', up);
  el.addEventListener('pointercancel', up);
});

/* ======================================================= mutations */
function updateTask(task, changes) {
  Object.assign(task, changes);
  render();
  if (S.peek?.type === 'task' && S.peek.id === task.id && !('notes' in changes && Object.keys(changes).length === 1)) renderPeek();
  return act(api('task/update', { list_id: task.list_id, id: task.id, changes }));
}

const toggleDone = task => updateTask(task, { done: !task.done });

async function moveTask(task, listId, previous) {
  if (previous === task.id) return;
  const fromList = task.list_id;
  const prevTask = previous && findTask(previous);
  const wasDone = task.done;
  // Optimistic: a position just after `previous` (Google positions are zero-padded digit strings).
  Object.assign(task, { list_id: listId, parent: null, done: false, position: prevTask ? prevTask.position + '5' : '' });
  render();
  if (wasDone) await act(api('task/update', { list_id: fromList, id: task.id, changes: { done: false } }));
  await act(api('task/move', { list_id: fromList, id: task.id, dest_list_id: listId, previous }));
}

function deleteTask(task) {
  if (!confirm(`Delete “${task.title}”?`)) return;
  S.tasks = S.tasks.filter(t => t !== task && t.parent !== task.id);
  if (S.peek?.id === task.id) closePeek();
  render();
  act(api('task/delete', { list_id: task.list_id, id: task.id }), '🗑 Deleted');
}

async function createFromInput(key, title) {
  if (key === 'newlist') {
    S.adding = null;
    const l = await act(api('list/create', { title }));
    if (l) { S.lists.push(l); render(); }
    return;
  }
  let listId = defaultList(), due = null, previous = null;
  if (key.startsWith('col:')) {
    due = column(key.slice(4)).due ?? null;
  } else {
    listId = key.slice(5);
    // Notion adds new rows at the bottom; Google inserts at the top unless told otherwise.
    const tops = S.tasks.filter(t => t.list_id === listId && !t.done && !t.parent).sort((a, b) => a.position.localeCompare(b.position));
    previous = tops.at(-1)?.id || null;
  }
  if (!listId) return toast('No task list found in your Google account');
  const tmp = { id: 'tmp-' + Math.random(), list_id: listId, title, notes: '', due, done: false, parent: null, position: '~' };
  S.tasks.push(tmp);
  render();
  const created = await act(api('task/create', { list_id: listId, title, due, previous }));
  const i = S.tasks.indexOf(tmp);
  if (i >= 0) { if (created) S.tasks[i] = created; else S.tasks.splice(i, 1); }
  render();
}

/* ============================================================ peek */
function openPeek(id) { S.peek = { type: 'task', id }; renderPeek(); }
function openEventPeek(ev) { if (ev) { S.peek = { type: 'event', ev }; renderPeek(); } }
function closePeek() {
  flushNotes();
  S.peek = null;
  $('#peek').classList.remove('open');
  $('#peek').setAttribute('aria-hidden', 'true');
}

function renderPeek() {
  if (!S.peek) return;
  const p = $('#peek');
  if (S.peek.type === 'task') {
    const t = findTask(S.peek.id);
    if (!t) return closePeek();
    p.innerHTML = `
      <div class="peek-bar"><button class="icon-btn" data-peek-close title="Close (Esc)">⇥</button><div class="spacer"></div>
        <button class="icon-btn" id="pk-delete">🗑 Delete</button></div>
      <div class="peek-body">
        <div class="peek-title" id="pk-title" contenteditable="plaintext-only" spellcheck="false">${esc(t.title)}</div>
        <div class="props">
          <div class="prop-name">☑️ Status</div>
          <div class="prop-val inline"><button class="check${t.done ? ' on' : ''}" id="pk-done"></button>&nbsp;${t.done ? 'Done' : 'To do'}</div>
          <div class="prop-name">📅 Due date</div>
          <div class="prop-val inline"><input type="date" id="pk-due" value="${t.due || ''}">${t.due ? '<button class="icon-btn" id="pk-clear-due" title="Clear date">✕</button>' : ''}</div>
          <div class="prop-name">🗂️ List</div>
          <div class="prop-val"><select id="pk-list">${S.lists.map(l => `<option value="${esc(l.id)}"${l.id === t.list_id ? ' selected' : ''}>${esc(l.title)}</option>`).join('')}</select></div>
          <div class="prop-name">⏰ Schedule</div>
          <div class="prop-val inline">
            <input type="date" id="pk-sdate" value="${t.due && t.due >= today() ? t.due : today()}">
            <input type="time" id="pk-stime" value="${nextSlot()}" step="900">
            <select id="pk-sdur"><option value="15">15 min</option><option value="30" selected>30 min</option><option value="60">1 hour</option><option value="90">1.5 hours</option><option value="120">2 hours</option></select>
            <button class="btn primary" id="pk-schedule">Add to calendar</button>
          </div>
        </div>
        <textarea class="notes" id="pk-notes" placeholder="Add notes…">${esc(t.notes)}</textarea>
      </div>`;
  } else {
    const e = S.peek.ev;
    const when = e.all_day ? 'All day' : `${fmtTime(new Date(e.start))} – ${fmtTime(new Date(e.end))}`;
    p.innerHTML = `
      <div class="peek-bar"><button class="icon-btn" data-peek-close title="Close (Esc)">⇥</button><div class="spacer"></div>
        ${e.editable ? '<button class="icon-btn" id="ev-delete">🗑 Delete</button>' : ''}</div>
      <div class="peek-body">
        <div class="peek-title">${esc(e.title)}</div>
        <div class="props">
          <div class="prop-name">🕒 When</div><div class="prop-val">${esc(when)}</div>
          <div class="prop-name">📆 Calendar</div><div class="prop-val"><span class="pill" style="background:${esc(e.color)};color:#fff">${esc(e.calendar || 'Primary')}</span></div>
          ${e.location ? `<div class="prop-name">📍 Where</div><div class="prop-val">${esc(e.location)}</div>` : ''}
        </div>
        ${e.link ? `<a class="btn" href="${esc(e.link)}" target="_blank" rel="noopener">Open in Google Calendar ↗</a>` : ''}
      </div>`;
  }
  p.classList.add('open');
  p.setAttribute('aria-hidden', 'false');
}

let notesTimer = null;
function flushNotes() {
  if (!notesTimer) return;
  clearTimeout(notesTimer);
  notesTimer = null;
  const el = $('#pk-notes'), t = S.peek?.type === 'task' && findTask(S.peek.id);
  if (el && t && el.value !== t.notes) updateTask(t, { notes: el.value });
}

const peek = $('#peek');
peek.addEventListener('click', e => {
  const t = S.peek?.type === 'task' && findTask(S.peek.id);
  if (e.target.closest('[data-peek-close]')) return closePeek();
  if (e.target.id === 'ev-delete') {
    const ev = S.peek.ev;
    if (!confirm(`Delete “${ev.title}” from your calendar?`)) return;
    S.events = S.events.filter(x => x !== ev);
    S.todayEvents = S.todayEvents.filter(x => x.id !== ev.id);
    closePeek();
    render();
    return act(api('event/delete', { calendar_id: ev.calendar_id, id: ev.id }), '🗑 Event deleted');
  }
  if (!t) return;
  if (e.target.id === 'pk-done') toggleDone(t);
  if (e.target.id === 'pk-clear-due') updateTask(t, { due: null });
  if (e.target.id === 'pk-delete') deleteTask(t);
  if (e.target.id === 'pk-schedule') {
    const date = $('#pk-sdate').value, time = $('#pk-stime').value;
    if (!date || !time) return toast('Pick a date and time');
    const start = parseYmd(date);
    const [h, m] = time.split(':').map(Number);
    start.setHours(h, m);
    const end = new Date(start.getTime() + $('#pk-sdur').value * 6e4);
    createEvent(t.title, start, end, t.notes);
    if (date !== S.day) setDay(date);
  }
});
peek.addEventListener('change', e => {
  const t = S.peek?.type === 'task' && findTask(S.peek.id);
  if (!t) return;
  if (e.target.id === 'pk-due') updateTask(t, { due: e.target.value || null });
  if (e.target.id === 'pk-list') moveTask(t, e.target.value, null).then(renderPeek);
});
peek.addEventListener('input', e => {
  if (e.target.id !== 'pk-notes') return;
  clearTimeout(notesTimer);
  notesTimer = setTimeout(flushNotes, 800);
});
peek.addEventListener('focusout', e => {
  const t = S.peek?.type === 'task' && findTask(S.peek.id);
  if (!t) return;
  if (e.target.id === 'pk-notes') flushNotes();
  if (e.target.id === 'pk-title') {
    const title = e.target.textContent.trim();
    if (title && title !== t.title) updateTask(t, { title });
    else e.target.textContent = t.title;
  }
});
peek.addEventListener('keydown', e => {
  if (e.target.id === 'pk-title' && e.key === 'Enter') { e.preventDefault(); e.target.blur(); }
});

/* ==================================================== drag & drop */
const dropLine = Object.assign(document.createElement('div'), { className: 'drop-line' });

function clearDropUI() {
  $$('.drop-ok, .drop-no').forEach(el => el.classList.remove('drop-ok', 'drop-no'));
  dropLine.remove();
  $('#ghost')?.remove();
}

function slotFromPointer(e) {
  const r = $('#timeline').getBoundingClientRect();
  const mins = Math.max(0, Math.min(1440 - 30, (e.clientY - r.top) * 60 / HOUR));
  return Math.floor(mins / SNAP) * SNAP;
}

/** In a list column, find where the card would land: returns the id of the task it goes after. */
function listDropPosition(col, y) {
  const cards = $('[data-sortable]', col);
  const blocks = $$('.block', cards).filter(b => b.dataset.block !== S.dragging.id);
  const idx = blocks.findIndex(b => { const r = b.getBoundingClientRect(); return y < r.top + r.height / 2; });
  if (idx < 0) cards.append(dropLine); else blocks[idx].before(dropLine);
  const prev = idx < 0 ? blocks.at(-1) : blocks[idx - 1];
  return prev ? prev.dataset.block : null;
}

document.addEventListener('dragstart', e => {
  const card = e.target.closest?.('.card');
  if (!card) return;
  S.dragging = { id: card.dataset.task };
  card.classList.add('dragging');
  e.dataTransfer.effectAllowed = 'move';
  e.dataTransfer.setData('text/plain', findTask(card.dataset.task)?.title || '');
});

document.addEventListener('dragover', e => {
  if (!S.dragging) return;
  clearDropUI();
  if (e.target.closest('#tl-scroll')) {
    e.preventDefault();
    const m = slotFromPointer(e);
    const g = Object.assign(document.createElement('div'), { id: 'ghost', className: 'ghost' });
    g.style.top = m * HOUR / 60 + 'px';
    g.style.height = 30 * HOUR / 60 - 2 + 'px';
    g.textContent = `${pad(Math.floor(m / 60))}:${pad(m % 60)}  ${findTask(S.dragging.id)?.title || ''}`;
    $('#timeline').append(g);
    return;
  }
  const zone = e.target.closest('[data-col], [data-list]');
  if (!zone) return;
  if (zone.dataset.col) {
    if (!droppable(column(zone.dataset.col))) { zone.classList.add('drop-no'); return; }
    e.preventDefault();
    zone.classList.add('drop-ok');
  } else {
    e.preventDefault();
    zone.classList.add('drop-ok');
    S.dragging.previous = listDropPosition(zone, e.clientY);
  }
});

document.addEventListener('drop', e => {
  if (!S.dragging) return;
  e.preventDefault();
  const { id, previous } = S.dragging;
  const task = findTask(id);
  S.dragging = null;
  clearDropUI();
  if (!task) return;

  if (e.target.closest('#tl-scroll')) {
    const start = parseYmd(S.day);
    start.setMinutes(slotFromPointer(e));
    createEvent(task.title, start, new Date(start.getTime() + 30 * 6e4), task.notes);
    return render();
  }
  const zone = e.target.closest('[data-col], [data-list]');
  if (zone?.dataset.list) return moveTask(task, zone.dataset.list, previous ?? null);
  const c = zone && column(zone.dataset.col);
  if (!droppable(c)) return render();
  const changes = {};
  if (c.done) { if (!task.done) changes.done = true; }
  else {
    if (task.done) changes.done = false;
    const alreadyThere = c.key === 'upcoming' ? task.due > addDays(today(), 1) : task.due === c.due;
    if (!alreadyThere) changes.due = c.due;
  }
  if (Object.keys(changes).length) updateTask(task, changes); else render();
});

document.addEventListener('dragend', () => {
  S.dragging = null;
  clearDropUI();
  $$('.card.dragging').forEach(c => c.classList.remove('dragging'));
  if (S.renderPending) { S.renderPending = false; render(); }
});

/* =================================================== global events */
function setView(v) {
  if (!VIEWS.includes(v)) return;
  S.view = v;
  S.adding = null;
  if (location.hash.slice(1) !== v) history.replaceState(null, '', '#' + v);
  render();
}

document.addEventListener('click', e => {
  const t = e.target;
  const check = t.closest('[data-check]');
  if (check) { const task = findTask(check.dataset.check); if (task) toggleDone(task); return; }
  const card = t.closest('.card');
  if (card) return openPeek(card.dataset.task);
  const add = t.closest('[data-add]');
  if (add) { S.adding = add.dataset.add; render(); $('.new-input')?.focus(); return; }
  const tog = t.closest('[data-toggle-done]');
  if (tog) { S.showDone[tog.dataset.toggleDone] = !S.showDone[tog.dataset.toggleDone]; return render(); }
  const tab = t.closest('.tab');
  if (tab) return setView(tab.dataset.view);
  const chip = t.closest('.ev-chip');
  if (chip) return openEventPeek(S.events[+chip.dataset.ev]);
  const ag = t.closest('[data-tev]');
  if (ag) return openEventPeek(S.todayEvents[+ag.dataset.tev]);
  if (t.closest('[data-retry]')) return load();
  if (S.peek && !t.closest('#peek') && !t.closest('.event')) closePeek();
});

document.addEventListener('keydown', e => {
  const input = e.target.closest?.('.new-input');
  if (input) {
    if (e.key === 'Enter' && input.value.trim()) {
      const title = input.value.trim();
      input.value = '';
      createFromInput(input.dataset.new, title);
    } else if (e.key === 'Escape') {
      S.adding = null;
      render();
    }
    return;
  }
  const typing = e.target.matches?.('input, textarea, select, [contenteditable]');
  if (e.key === 'Escape') { if (S.peek) closePeek(); else if (typing) e.target.blur(); return; }
  if (typing || e.ctrlKey && e.key !== 'k' || e.altKey || e.metaKey) return;
  if (e.key === '/' || (e.ctrlKey && e.key === 'k')) { e.preventDefault(); $('#search').focus(); }
  else if (e.key === 'r') load(true);
  else if (e.key === 'c') setCalOpen(!calOpen());
  else if (e.key === 'n') {
    e.preventDefault();
    S.adding = S.view === 'lists' && S.lists[0] ? 'list:' + S.lists[0].id : 'col:today';
    render();
    $('.new-input')?.focus();
  }
  else if (e.key === '1') setView('today');
  else if (e.key === '2') setView('board');
  else if (e.key === '3') setView('lists');
});

document.addEventListener('focusout', e => {
  const input = e.target.closest?.('.new-input');
  if (!input) return;
  setTimeout(() => {
    if (!input.isConnected || input.value.trim() || document.activeElement === input) return;
    if (S.adding === input.dataset.new) { S.adding = null; render(); }
  }, 150);
});

$('#search').addEventListener('input', e => { S.q = e.target.value.trim().toLowerCase(); render(); });
$('#refresh').addEventListener('click', () => load(true));
$('#cal-prev').addEventListener('click', () => setDay(addDays(S.day, -1)));
$('#cal-next').addEventListener('click', () => setDay(addDays(S.day, 1)));
$('#cal-today').addEventListener('click', () => { S.scrolledDay = null; setDay(today()); });
/** Show or hide the calendar sidebar and remember the choice. */
function setCalOpen(open) {
  $('#cal').classList.toggle('collapsed', !open);
  const btn = $('#toggle-cal');
  btn.classList.toggle('on', open);
  btn.title = open ? 'Hide calendar (C)' : 'Show calendar (C)';
  try { localStorage.setItem('calCollapsed', open ? '' : '1'); } catch { /* storage unavailable */ }
  if (open) { S.scrolledDay = null; renderCal(); }  // re-scroll to "now" after reopening
}
const calOpen = () => !$('#cal').classList.contains('collapsed');
$('#toggle-cal').addEventListener('click', () => setCalOpen(!calOpen()));
$('#cal-close').addEventListener('click', () => setCalOpen(false));
let startClosed = false;
try { startClosed = !!localStorage.getItem('calCollapsed'); } catch { /* ignore */ }
setCalOpen(!startClosed);
addEventListener('hashchange', () => setView(location.hash.slice(1)));

/* keep fresh: re-sync when the window regains focus, and roll over at midnight */
let lastDay = today();
addEventListener('focus', () => { if (Date.now() - S.lastLoad > 60e3) load(true); });
setInterval(() => {
  if (today() !== lastDay) { if (S.day === lastDay) S.day = today(); lastDay = today(); load(true); }
  else renderCal();
}, 60e3);
setInterval(() => { if (!document.hidden) load(true); }, 5 * 60e3);

/* tell the local server this window is open; it shuts down after the last one closes */
const beat = path => fetch('/api/' + path, {
  method: 'POST', keepalive: true,
  headers: { 'X-Token': TOKEN, 'Content-Type': 'application/json' },
  body: JSON.stringify({ window: WINDOW_ID }),
}).catch(() => {});
beat('heartbeat');
setInterval(() => beat('heartbeat'), 20e3);
addEventListener('pagehide', () => beat('bye'));

load();
