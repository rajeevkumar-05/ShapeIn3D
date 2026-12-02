// Loads a file of Assets/ as an ES module under a temporary .mjs name, so the tests run on any Node.js version
// (the page's files are .js and Mold & Magic folder has no package.json).
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
export const assetsDir = join(here, '..', '..', 'Assets');

export async function loadAsset(name) {
  const dir = mkdtempSync(join(tmpdir(), 'studio-js-'));
  const target = join(dir, name.replace(/\.js$/, '.mjs'));
  writeFileSync(target, readFileSync(join(assetsDir, name)));
  return import(pathToFileURL(target).href);
}

/** A tiny stand-in for the DOM: enough for `el()`. Assigning innerHTML or outerHTML throws. */
export function installFakeDocument() {
  const makeNode = (tag) => {
    const node = {
      tag,
      children: [],
      attrs: {},
      listeners: {},
      className: '',
      _text: '',
      append(...items) {
        for (const item of items) node.children.push(item);
      },
      setAttribute(name, value) {
        node.attrs[name] = value;
      },
      getAttribute(name) {
        return node.attrs[name] ?? null;
      },
      addEventListener(type, handler) {
        (node.listeners[type] ||= []).push(handler);
      },
    };
    Object.defineProperty(node, 'textContent', {
      get: () => node._text,
      set: (value) => {
        node._text = String(value);
        node.children = [];
      },
    });
    for (const name of ['innerHTML', 'outerHTML']) {
      Object.defineProperty(node, name, {
        get: () => '',
        set: () => {
          throw new Error(`${name} must not be used`);
        },
      });
    }
    return node;
  };
  globalThis.document = {
    createElement: makeNode,
    createTextNode: (text) => ({ tag: '#text', text: String(text) }),
  };
  return makeNode;
}
