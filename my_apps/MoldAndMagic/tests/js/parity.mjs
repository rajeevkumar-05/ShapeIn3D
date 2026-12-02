// Reads a JSON list of [kind, pack, text] cases on stdin and prints what the page's templates give for each one.
// The pytest wrapper compares this with studio_chat.copy_text and message_text.
import { loadAsset } from './load.mjs';

const studio = await loadAsset('studio.js');

let input = '';
for await (const chunk of process.stdin) input += chunk;
const cases = JSON.parse(input);

const shape = (made) => (made.ok ? { ok: true, text: made.text } : { ok: false, line: made.line });
const out = cases.map(([kind, pack, text]) => ({
  copy: shape(studio.copyText(kind, pack, text)),
  message: shape(studio.messageText(kind, pack, text)),
}));
process.stdout.write(JSON.stringify(out));
