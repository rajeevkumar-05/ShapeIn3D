// ShapeIn3D Workshop: the chat with Kiro (task 16.4). Loaded by workshop.js as a module; it exports `init(context)`.
//
// The pure parts (the transcript model and the texts) come first and need no DOM, so Node can test them.
// All text goes in through textContent; styles come from workshop.css. The chat text is kept in memory only.
//
// What it does for the page (Requirements 7.2, 7.3, 18.1, 18.8, 18.9):
//   - polls POST /api/chat/poll and draws the Conversation and the chat state;
//   - tells workshop.js what each of Design it, Fix with Kiro and Send does now (send, busy or copy), so the words
//     beside the buttons follow the state;
//   - registers the sender that Design it and Fix with Kiro use while the chat is available, and opens the panel
//     when one sends; while the chat is not available the page copies instead;
//   - shows the install command or `kiro-cli login` with a Copy button, the Credits_Line of each reply and the one
//     saved-rules line the Workshop adds to the Conversation.

export const CHAT_MAX_CHARS = 2000;
export const POLL_MIN_GAP_MS = 250;
export const POLL_RETRY_MS = 2000;
export const REPLIED_TEXT = 'Kiro replied';
export const ALLOWED_MARK = '\u2713';
export const REFUSED_MARK = '\u2717';
export const EMPTY_TEXT = 'Type a message first.';
export const FIX_COPIED_TEXT = 'Copied. Paste it into a terminal and press Enter.';
export const FIX_BY_HAND_TEXT = 'Copy this text by hand (Ctrl+C), then paste it into a terminal.';
export const NO_ANSWER_TEXT = 'The Workshop did not answer. Try again.';

const PHASE_WORDS = {
  idle: 'not started',
  not_found: 'not installed',
  starting: 'starting\u2026',
  signed_out: 'sign-in needed',
  ready: 'ready',
  in_turn: 'answering',
  cancelling: 'stopping\u2026',
  resecuring: 'paused',
  ending: 'closing\u2026',
  failed: 'not working',
  stopped: 'closed',
};

/** The chat's state in a few words, for the header button. */
export function phaseWords(phase) {
  return PHASE_WORDS[phase] || 'starting\u2026';
}

export function headerLabel(state, unread) {
  const words = phaseWords(state ? state.phase : null);
  return `Chat with Kiro (${words})${unread ? ', new reply' : ''}`;
}

export function fixLabel(fix) {
  if (!fix) return '';
  return fix.kind === 'install' ? 'Install the Kiro CLI with this command in a terminal:' : 'Run this in a terminal:';
}

export function charCounter(length, limit = CHAT_MAX_CHARS) {
  return `${length} / ${limit}`;
}

/** The text of an action line: a tick or a cross is drawn next to it, so the words say it too. */
export function actionWords(message) {
  return `${message.allowed ? 'Allowed' : 'Refused'}: ${message.text}`;
}

/** What one of the three buttons does now: `send`, `busy` or `copy` (anything else copies). */
export function modeOf(state, kind) {
  const buttons = state && state.buttons && typeof state.buttons === 'object' ? state.buttons : {};
  const mode = buttons[kind];
  return mode === 'send' || mode === 'busy' ? mode : 'copy';
}

/** A typed message the person may send or copy: null, or the Plain_Message that says what is wrong (Req 7.8). */
export function typedProblem(text) {
  const trimmed = String(text == null ? '' : text).trim();
  if (!trimmed) return EMPTY_TEXT;
  const length = Array.from(trimmed).length;
  if (length > CHAT_MAX_CHARS) {
    return `This is ${length} characters long and the limit is ${CHAT_MAX_CHARS.toLocaleString('en-US')}. Please shorten your message.`;
  }
  return null;
}

// --- The transcript model -----------------------------------------------------------------------------------------

export function emptyTranscript() {
  return { conversation: null, cursor: 0, messages: [], state: null };
}

function copyMessage(wire) {
  const message = { id: wire.id, role: wire.role, text: typeof wire.text === 'string' ? wire.text : '' };
  if (wire.role === 'kiro') {
    message.status = wire.status || null;
    message.note = wire.note || null;
    message.credits = wire.credits || null;
  } else if (wire.role === 'action') {
    message.allowed = Boolean(wire.allowed);
  }
  return message;
}

function findMessage(transcript, id) {
  for (let at = transcript.messages.length - 1; at >= 0; at -= 1) {
    if (transcript.messages[at].id === id) return transcript.messages[at];
  }
  return null;
}

/**
 * Apply one event. Returns what it touched: `{ id, reset, replied }` (id is the message to redraw, or null).
 */
export function applyEvent(transcript, event) {
  const touched = { id: null, reset: false, replied: false };
  if (!event || typeof event !== 'object') return touched;
  switch (event.type) {
    case 'state':
      transcript.state = event.state || transcript.state;
      break;
    case 'message': {
      const wire = event.message;
      if (!wire) break;
      const existing = findMessage(transcript, wire.id);
      if (existing) Object.assign(existing, copyMessage(wire));
      else transcript.messages.push(copyMessage(wire));
      touched.id = wire.id;
      break;
    }
    case 'chunk': {
      const message = findMessage(transcript, event.message);
      if (message && typeof event.text === 'string') {
        message.text += event.text;
        touched.id = message.id;
      }
      break;
    }
    case 'action': {
      const existing = findMessage(transcript, event.message);
      const wire = { id: event.message, role: 'action', allowed: event.allowed, text: event.text };
      if (existing) Object.assign(existing, copyMessage(wire));
      else transcript.messages.push(copyMessage(wire));
      touched.id = event.message;
      break;
    }
    case 'done': {
      const message = findMessage(transcript, event.message);
      if (message) {
        message.status = event.status || message.status;
        message.note = event.note || null;
        message.credits = event.credits || null;
        touched.id = message.id;
        touched.replied = event.status === 'complete';
      }
      break;
    }
    case 'conversation':
      transcript.messages = [];
      if (typeof event.id === 'string') transcript.conversation = event.id;
      touched.reset = true;
      break;
    default:
      break;
  }
  if (Number.isInteger(event.seq) && event.seq > transcript.cursor) transcript.cursor = event.seq;
  return touched;
}

/**
 * Apply a chat poll answer `{conversation, next, state, snapshot, events}`.
 * Returns `{ reset, ids, replied }`: `reset` when the whole transcript must be drawn again.
 */
export function applyAnswer(transcript, answer) {
  const result = { reset: false, ids: [], replied: false };
  if (!answer || typeof answer !== 'object') return result;
  if (answer.snapshot && Array.isArray(answer.snapshot.messages)) {
    transcript.conversation = answer.conversation;
    transcript.messages = answer.snapshot.messages.map(copyMessage);
    result.reset = true;
  } else {
    for (const event of Array.isArray(answer.events) ? answer.events : []) {
      const touched = applyEvent(transcript, event);
      if (touched.reset) result.reset = true;
      if (touched.id !== null && !result.ids.includes(touched.id)) result.ids.push(touched.id);
      if (touched.replied) result.replied = true;
    }
  }
  if (answer.state) transcript.state = answer.state;
  if (typeof answer.conversation === 'string') transcript.conversation = answer.conversation;
  if (Number.isInteger(answer.next) && answer.next >= 1) transcript.cursor = answer.next - 1;
  return result;
}

/** The body of a poll request: no cursor yet gives a snapshot. */
export function pollBody(transcript) {
  if (transcript.conversation === null) return {};
  return { conversation: transcript.conversation, after: transcript.cursor };
}

/** What a message needs on screen: its class, its label, whether it shows at all and its small lines. */
export function messageView(message) {
  if (message.role === 'person') return { className: 'person', who: 'You', shown: true, credits: null, note: null };
  if (message.role === 'kiro') {
    const ended = message.status && message.status !== 'streaming';
    const credits = ended ? message.credits || null : null;
    const note = message.note || null;
    return { className: 'kiro', who: 'Kiro', shown: Boolean(message.text) || Boolean(note) || Boolean(credits), credits, note };
  }
  if (message.role === 'action') return { className: 'action', who: '', shown: true, credits: null, note: null };
  return { className: 'workshop', who: '', shown: true, credits: null, note: null };
}

// --- The panel ----------------------------------------------------------------------------------------------------

export function init(ctx) {
  const { shared, el, spinner, api } = ctx;
  const texts = ctx.texts || {};
  const transcript = emptyTranscript();
  const rows = new Map();
  const view = { open: false, unread: false, looping: false, stopped: false };

  // Header button.
  const toggle = el('button', {
    type: 'button',
    id: 'chat-toggle',
    attrs: { 'aria-controls': 'chat-panel', 'aria-expanded': 'false' },
    text: headerLabel(null, false),
  });
  toggle.addEventListener('click', () => (view.open ? close() : open()));

  // Panel parts.
  const closeButton = el('button', { type: 'button', text: 'Close' });
  closeButton.addEventListener('click', () => close());
  const stateText = el('p', { class: 'chat-state-line', attrs: { 'aria-live': 'polite' } });
  const stateSpinner = spinner();
  const stopButton = el('button', { type: 'button', text: 'Stop' });
  const stateRow = el('div', { class: 'chat-state' }, stateSpinner, stateText, stopButton);
  const fixLabelNode = el('p', { class: 'small' });
  const fixCode = el('code', { class: 'chat-command' });
  const fixCopy = el('button', { type: 'button', text: 'Copy' });
  const fixNote = el('p', { class: 'small', attrs: { role: 'status' } });
  const fixBox = el('div', { class: 'chat-fix' }, fixLabelNode, el('pre', {}, fixCode), fixCopy, fixNote);
  fixBox.hidden = true;
  const newChatButton = el('button', { type: 'button' });
  newChatButton.hidden = true;
  const list = el('ul', { class: 'chat-messages', attrs: { 'aria-label': 'Conversation with Kiro' } });
  const announcer = el('p', { class: 'visually-hidden', attrs: { 'aria-live': 'polite' } });
  const textarea = el('textarea', { id: 'chat-text', maxLength: CHAT_MAX_CHARS, rows: 3 });
  const counter = el('span', { class: 'char-count small', text: charCounter(0) });
  const sendButton = el('button', { type: 'button', class: 'primary', text: 'Send' });
  const sendLine = el('span', { class: 'small action-line' });
  const formNote = el('p', { class: 'small', attrs: { role: 'status' } });
  const form = el(
    'div',
    { class: 'chat-form' },
    el('label', { htmlFor: 'chat-text', text: `Message for Kiro (up to ${CHAT_MAX_CHARS} characters; every message spends Kiro credits)` }),
    textarea,
    counter,
    el('div', { class: 'row' }, sendButton, sendLine, newChatButton),
    formNote,
  );
  const panel = el(
    'aside',
    { id: 'chat-panel', class: 'chat-panel', attrs: { 'aria-label': 'Chat with Kiro' } },
    el('div', { class: 'chat-head' }, el('h2', { text: 'Chat with Kiro' }), closeButton),
    stateRow,
    fixBox,
    list,
    announcer,
    form,
  );
  panel.hidden = true;
  document.body.append(panel);
  ctx.on('header', (container) => container.append(toggle));

  // --- State -----------------------------------------------------------------------------------------------------

  function renderState() {
    const state = transcript.state;
    toggle.textContent = headerLabel(state, view.unread);
    if (!state) {
      stateText.textContent = 'Starting Kiro chat\u2026';
      stateSpinner.hidden = false;
      stopButton.hidden = true;
      fixBox.hidden = true;
      newChatButton.hidden = true;
      sendLine.textContent = ctx.buttonLine('copy');
      sendButton.disabled = false;
      return;
    }
    stateText.textContent = state.line || '';
    stateSpinner.hidden = !state.spinner;
    const offer = state.offer || {};
    stopButton.hidden = !offer.stop && state.phase !== 'cancelling';
    stopButton.disabled = state.phase === 'cancelling';
    const mode = modeOf(state, 'send');
    sendLine.textContent = ctx.buttonLine(mode);
    sendButton.disabled = mode === 'busy';
    if (offer.newChat) {
      newChatButton.textContent = offer.newChat;
      newChatButton.hidden = false;
    } else newChatButton.hidden = true;
    if (state.fix && state.fix.command) {
      fixLabelNode.textContent = fixLabel(state.fix);
      if (fixCode.textContent !== state.fix.command) fixCode.textContent = state.fix.command;
      fixBox.hidden = false;
    } else {
      fixBox.hidden = true;
      fixNote.textContent = '';
    }
  }

  function publishState() {
    ctx.setChatButtons(transcript.state ? transcript.state.buttons : null);
  }

  // --- Transcript drawing ----------------------------------------------------------------------------------------

  function nearBottom() {
    return list.scrollHeight - list.scrollTop - list.clientHeight < 48;
  }

  function fill(row, message) {
    const info = messageView(message);
    row.li.className = info.className;
    if (message.role === 'action') {
      row.mark.textContent = message.allowed ? ALLOWED_MARK : REFUSED_MARK;
      row.mark.setAttribute('aria-label', message.allowed ? 'Allowed' : 'Refused');
      row.mark.className = `mark ${message.allowed ? 'tick' : 'cross'}`;
    }
    if (row.who) row.who.textContent = info.who;
    if (row.body.textContent !== message.text) row.body.textContent = message.text;
    row.note.textContent = info.note || '';
    row.note.hidden = !info.note;
    row.credits.textContent = info.credits || '';
    row.credits.hidden = !info.credits;
    row.li.hidden = !info.shown;
  }

  function makeRow(message) {
    const li = el('li', {});
    const who = message.role === 'person' || message.role === 'kiro' ? el('span', { class: 'chat-who small' }) : null;
    const mark = message.role === 'action' ? el('span', { attrs: { role: 'img' } }) : null;
    const body = el('span', { class: 'chat-body' });
    const note = el('span', { class: 'chat-note small' });
    const credits = el('span', { class: 'chat-credits small' });
    if (who) li.append(who);
    if (mark) li.append(mark, document.createTextNode(' '));
    li.append(body, note, credits);
    return { li, who, mark, body, note, credits };
  }

  function drawMessages(ids, reset) {
    const stick = nearBottom();
    if (reset) {
      rows.clear();
      list.replaceChildren();
    }
    const wanted = reset ? transcript.messages.map((m) => m.id) : ids;
    for (const id of wanted) {
      const message = transcript.messages.find((m) => m.id === id);
      if (!message) continue;
      let row = rows.get(id);
      if (!row) {
        row = makeRow(message);
        rows.set(id, row);
        list.append(row.li);
      }
      fill(row, message);
    }
    if (stick || reset) list.scrollTop = list.scrollHeight;
  }

  function announceReplied() {
    announcer.textContent = '';
    setTimeout(() => {
      announcer.textContent = REPLIED_TEXT;
    }, 60);
    if (!view.open) {
      view.unread = true;
      renderState();
    }
  }

  // --- The poll loop ---------------------------------------------------------------------------------------------

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async function loop() {
    if (view.looping) return;
    view.looping = true;
    try {
      while (!view.stopped) {
        const began = Date.now();
        const result = await api('POST', '/api/chat/poll', pollBody(transcript));
        if (!result.ok || !result.data) {
          await sleep(POLL_RETRY_MS);
          continue;
        }
        const applied = applyAnswer(transcript, result.data);
        drawMessages(applied.ids, applied.reset);
        renderState();
        publishState();
        if (applied.replied) announceReplied();
        const spent = Date.now() - began;
        if (spent < POLL_MIN_GAP_MS) await sleep(POLL_MIN_GAP_MS - spent);
      }
    } catch (error) {
      console.error('Chat polling failed', error);
    } finally {
      view.looping = false;
    }
    if (!view.stopped) setTimeout(loop, POLL_RETRY_MS);
  }

  // --- Open and close --------------------------------------------------------------------------------------------

  function open() {
    view.open = true;
    view.unread = false;
    panel.hidden = false;
    toggle.setAttribute('aria-expanded', 'true');
    renderState();
    textarea.focus();
  }

  function close() {
    view.open = false;
    panel.hidden = true;
    toggle.setAttribute('aria-expanded', 'false');
    renderState();
    toggle.focus();
  }

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && view.open) {
      event.preventDefault();
      close();
    }
  });

  // --- Design it and Fix with Kiro (the page's buttons) ----------------------------------------------------------

  /**
   * Called by the page for Design it and Fix with Kiro. True: handled here (sent, or the person was told to press
   * Stop first). False: the page copies the prepared message instead (the chat is not available, or the send failed).
   */
  async function sender({ kind, pack, printer, material }) {
    const mode = modeOf(transcript.state, kind === 'fix' ? 'fix' : 'design');
    if (mode === 'copy') return false;
    if (mode === 'busy') {
      ctx.showNotice(texts.BUSY_LINE || 'Kiro is answering: press Stop to send something else');
      return true;
    }
    const body = { kind, pack };
    if (printer) body.printer = printer;
    if (material) body.material = material;
    const result = await api('POST', '/api/chat/send', body);
    if (result.ok) {
      open();
      loop();
      return true;
    }
    if (ctx.errorCode(result.data) === 'turn_running') {
      ctx.showNotice(result.message);
      return true;
    }
    return false;
  }
  ctx.setKiroSender(sender);

  // --- The panel's own buttons -----------------------------------------------------------------------------------

  textarea.addEventListener('input', () => {
    if (textarea.value.length > CHAT_MAX_CHARS) textarea.value = textarea.value.slice(0, CHAT_MAX_CHARS);
    counter.textContent = charCounter(textarea.value.length);
  });
  textarea.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      sendMessage();
    }
  });
  sendButton.addEventListener('click', () => sendMessage());

  /** Send copies the typed text when the chat is not available (Req 18.8). */
  async function copyTyped(text) {
    const copied = await ctx.copyToClipboard(text.trim());
    if (copied) {
      formNote.textContent = ctx.localizeKeys(texts.COPIED_TEXT || '', shared.system);
      return;
    }
    formNote.textContent = ctx.localizeKeys(texts.BY_HAND_TEXT || '', shared.system);
    if (typeof textarea.select === 'function') textarea.select();
  }

  async function sendMessage() {
    const text = textarea.value;
    const problem = typedProblem(text);
    if (problem) {
      formNote.textContent = problem;
      return;
    }
    const mode = modeOf(transcript.state, 'send');
    if (mode === 'busy') {
      formNote.textContent = texts.BUSY_LINE || '';
      return;
    }
    if (mode === 'copy') {
      await copyTyped(text);
      return;
    }
    sendButton.disabled = true;
    const result = await api('POST', '/api/chat/send', { kind: 'message', text });
    if (result.ok) {
      textarea.value = '';
      counter.textContent = charCounter(0);
      formNote.textContent = '';
    } else if (ctx.errorCode(result.data) === 'chat_not_available') {
      await copyTyped(text);
    } else {
      formNote.textContent = result.down ? NO_ANSWER_TEXT : result.message;
    }
    renderState();
    loop();
  }

  stopButton.addEventListener('click', async () => {
    stopButton.disabled = true;
    const result = await api('POST', '/api/chat/stop', {});
    if (!result.ok) formNote.textContent = result.down ? NO_ANSWER_TEXT : result.message;
    renderState();
  });

  newChatButton.addEventListener('click', async () => {
    newChatButton.disabled = true;
    const result = await api('POST', '/api/chat/new', {});
    newChatButton.disabled = false;
    formNote.textContent = result.ok ? '' : result.down ? NO_ANSWER_TEXT : result.message;
    loop();
  });

  fixCopy.addEventListener('click', async () => {
    const command = fixCode.textContent || '';
    const copied = await ctx.copyToClipboard(command);
    if (copied) {
      fixNote.textContent = FIX_COPIED_TEXT;
      return;
    }
    fixNote.textContent = FIX_BY_HAND_TEXT;
    try {
      const range = document.createRange();
      range.selectNodeContents(fixCode);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    } catch (error) {
      console.info('The command could not be selected', error);
    }
  });

  shared.chatControl = { open, close, poll: loop };
  renderState();
  loop();
}
