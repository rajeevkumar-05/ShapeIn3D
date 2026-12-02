import assert from 'node:assert/strict';
import { test } from 'node:test';

import { loadAsset } from './load.mjs';

const chat = await loadAsset('studio-chat.js');

const READY = { phase: 'ready', available: true, line: 'Kiro chat is ready.', spinner: false, offer: { send: true, stop: false, newChat: 'New chat' }, fix: null };

const SNAPSHOT = {
  conversation: 'c41f9a0b2d7e',
  next: 58,
  state: { ...READY, phase: 'in_turn', offer: { send: false, stop: true, newChat: null } },
  snapshot: {
    messages: [
      { id: 1, role: 'studio', text: 'New chat: Kiro knows your objects from their files, not from the earlier chat.' },
      { id: 3, role: 'person', text: '/design-interview' },
      { id: 4, role: 'kiro', text: 'What would you like to make?', status: 'complete', note: null, credits: '0.04 credits' },
      { id: 6, role: 'action', allowed: false, text: 'Kiro asked to run: git push. Mold & Magic refused.' },
      { id: 7, role: 'kiro', text: "I'll use the AA battery size from catalogue/EV1", status: 'streaming', note: null, credits: null },
    ],
  },
  events: [],
};

test('a snapshot rebuilds the transcript and sets the cursor', () => {
  const t = chat.emptyTranscript();
  assert.deepEqual(chat.pollBody(t), {});
  const applied = chat.applyAnswer(t, SNAPSHOT);
  assert.equal(applied.reset, true);
  assert.equal(t.messages.length, 5);
  assert.equal(t.conversation, 'c41f9a0b2d7e');
  assert.equal(t.cursor, 57);
  assert.deepEqual(chat.pollBody(t), { conversation: 'c41f9a0b2d7e', after: 57 });
  assert.equal(t.messages[3].allowed, false);
});

test('chunks append in order and done ends the reply with its credits', () => {
  const t = chat.emptyTranscript();
  chat.applyAnswer(t, SNAPSHOT);
  const answer = {
    conversation: 'c41f9a0b2d7e',
    next: 61,
    state: READY,
    snapshot: null,
    events: [
      { seq: 57, type: 'chunk', message: 7, text: '_aa_battery.json: ' },
      { seq: 58, type: 'chunk', message: 7, text: 'done.' },
      { seq: 59, type: 'done', message: 7, status: 'complete', note: null, credits: '0.07 credits' },
      { seq: 60, type: 'state', state: READY },
    ],
  };
  const applied = chat.applyAnswer(t, answer);
  const reply = t.messages.find((m) => m.id === 7);
  assert.equal(reply.text, "I'll use the AA battery size from catalogue/EV1_aa_battery.json: done.");
  assert.equal(reply.status, 'complete');
  assert.equal(reply.credits, '0.07 credits');
  assert.equal(applied.replied, true);
  assert.deepEqual(applied.ids, [7]);
  assert.equal(t.state.phase, 'ready');
  assert.equal(t.cursor, 60);
});

test('actions and new messages are added once, and a stopped reply is not announced', () => {
  const t = chat.emptyTranscript();
  chat.applyAnswer(t, SNAPSHOT);
  const applied = chat.applyAnswer(t, {
    conversation: 'c41f9a0b2d7e',
    next: 62,
    state: READY,
    snapshot: null,
    events: [
      { seq: 58, type: 'action', message: 8, allowed: true, text: 'Kiro saves packs/OB3_aa_holder/design.json' },
      { seq: 59, type: 'message', message: { id: 9, role: 'person', text: 'thanks' } },
      { seq: 60, type: 'message', message: { id: 9, role: 'person', text: 'thanks' } },
      { seq: 61, type: 'done', message: 7, status: 'stopped', note: 'Stopped', credits: 'credits not reported' },
    ],
  });
  assert.equal(t.messages.filter((m) => m.id === 9).length, 1);
  assert.equal(t.messages.find((m) => m.id === 8).allowed, true);
  assert.equal(applied.replied, false);
  assert.equal(t.messages.find((m) => m.id === 7).note, 'Stopped');
});

test('a new conversation clears the transcript', () => {
  const t = chat.emptyTranscript();
  chat.applyAnswer(t, SNAPSHOT);
  const applied = chat.applyAnswer(t, {
    conversation: 'ffff',
    next: 3,
    state: READY,
    snapshot: null,
    events: [{ seq: 1, type: 'conversation', id: 'ffff' }, { seq: 2, type: 'message', message: { id: 1, role: 'studio', text: 'New chat' } }],
  });
  assert.equal(applied.reset, true);
  assert.equal(t.conversation, 'ffff');
  assert.deepEqual(t.messages.map((m) => m.id), [1]);
});

test('unknown events and chunks for unknown messages change nothing', () => {
  const t = chat.emptyTranscript();
  chat.applyAnswer(t, SNAPSHOT);
  const before = JSON.stringify(t.messages);
  chat.applyAnswer(t, {
    conversation: 'c41f9a0b2d7e',
    next: 60,
    state: READY,
    snapshot: null,
    events: [{ seq: 58, type: 'mystery' }, { seq: 59, type: 'chunk', message: 99, text: 'lost' }, null],
  });
  assert.equal(JSON.stringify(t.messages), before);
});

test('the credits line shows only under an ended reply', () => {
  assert.equal(chat.messageView({ role: 'kiro', text: 'hi', status: 'streaming', credits: '0.01 credits' }).credits, null);
  assert.equal(chat.messageView({ role: 'kiro', text: 'hi', status: 'complete', credits: '0.01 credits' }).credits, '0.01 credits');
  assert.equal(chat.messageView({ role: 'kiro', text: '', status: 'streaming' }).shown, false);
  assert.equal(chat.messageView({ role: 'person', text: 'x' }).who, 'You');
  assert.equal(chat.messageView({ role: 'studio', text: 'x' }).className, 'studio');
});

test('the header says the chat state in words', () => {
  assert.equal(chat.headerLabel(null, false), 'Chat with Kiro (starting\u2026)');
  assert.equal(chat.headerLabel({ phase: 'ready' }, false), 'Chat with Kiro (ready)');
  assert.equal(chat.headerLabel({ phase: 'signed_out' }, true), 'Chat with Kiro (sign-in needed), new reply');
  assert.equal(chat.phaseWords('in_turn'), 'answering');
  assert.equal(chat.fixLabel({ kind: 'login', command: 'kiro-cli login' }), 'Run this in a terminal:');
  assert.equal(chat.actionWords({ allowed: false, text: 'x' }), 'Refused: x');
  assert.equal(chat.charCounter(5), '5 / 2000');
});
