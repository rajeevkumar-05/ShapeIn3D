// The pure parts of the printer settings, the saving card and the shelf row (Assets/workshop.js): what "Add this
// printer" does with the placeholder, that an empty printer list is not sent, the estimated grams per hour of a listed
// printer, which settings the saving card names, and which buttons a shelf row leads with. Offline: no DOM, no network.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  ADD_PRINTER_TEXT,
  CHOOSE_PRINTER_TEXT,
  listedPrinterRow,
  printersSaveProblem,
  savingMissing,
  shelfRowPlan,
} from '../../Assets/workshop.js';

const list = [
  { id: 'prusa-mk4s', maker: 'Prusa', model: 'Original Prusa MK4S', bed: [250, 210, 220], nozzle: 0.4, gramsPerHour: 15 },
  { id: 'plain', maker: '', model: 'Plain', bed: [200, 200, 200], nozzle: 0.4, gramsPerHour: null },
];

test('the placeholder or an unknown choice gives the choose-a-printer message and no row', () => {
  assert.equal(CHOOSE_PRINTER_TEXT, 'Choose a printer from the list first.');
  for (const id of ['', undefined, 'nope']) {
    const result = listedPrinterRow(list, id);
    assert.equal(result.problem, CHOOSE_PRINTER_TEXT);
    assert.equal(result.row, null);
  }
  assert.equal(listedPrinterRow([], 'prusa-mk4s').problem, CHOOSE_PRINTER_TEXT);
});

test('a listed printer is added with its estimated grams per hour and says it is an estimate', () => {
  const result = listedPrinterRow(list, 'prusa-mk4s');
  assert.equal(result.problem, null);
  assert.deepEqual(result.row, { name: 'Original Prusa MK4S', bed: [250, 210, 220], nozzle: 0.4, gramsPerHour: 15, from: 'prusa-mk4s' });
  assert.match(result.note, /estimate/);
  assert.match(result.note, /15/);
  const bare = listedPrinterRow(list, 'plain');
  assert.equal(bare.row.gramsPerHour, null);
  assert.equal(bare.note, '');
});

test('an empty printer list is refused before it is sent', () => {
  assert.equal(ADD_PRINTER_TEXT, 'Add at least one printer.');
  assert.equal(printersSaveProblem(0), 'Add at least one printer.');
  assert.equal(printersSaveProblem(1), null);
});

test('the saving card names the missing settings only when costs are left out', () => {
  const missingSettings = [{ item: 'machine', text: 'Machine cost per hour', link: '#/settings' }];
  assert.deepEqual(savingMissing({ missingSettings, leftOutMissingCost: 2, covered: 1 }), missingSettings);
  assert.deepEqual(savingMissing({ missingSettings, leftOutMissingCost: 0, covered: 0 }), missingSettings);
  assert.deepEqual(savingMissing({ missingSettings, leftOutMissingCost: 0, covered: 3 }), []);
  assert.deepEqual(savingMissing({ missingSettings: [], leftOutMissingCost: 2, covered: 0 }), []);
  assert.deepEqual(savingMissing(null), []);
});

test('a part with no design leads with Design it, a designed one with Reprint', () => {
  assert.equal(shelfRowPlan({ state: 'no_design', inStock: 2 }, true).primary, 'design');
  assert.equal(shelfRowPlan({ state: 'passes', inStock: 2 }, true).primary, 'reprint');
  assert.equal(shelfRowPlan({ state: 'fails', inStock: 2 }, true).primary, 'reprint');
  assert.equal(shelfRowPlan({ state: 'passes', inStock: 2 }, false).primary, null);
  assert.equal(shelfRowPlan({ state: 'no_design', inStock: 2, safetyCritical: true }, true).primary, 'replacement');
});

test('Take one is off at 0 in stock', () => {
  assert.equal(shelfRowPlan({ state: 'passes', inStock: 0 }, true).canTake, false);
  assert.equal(shelfRowPlan({ state: 'passes', inStock: 1 }, true).canTake, true);
});
