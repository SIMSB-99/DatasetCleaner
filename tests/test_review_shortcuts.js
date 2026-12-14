// Run with node tests/test_review_shortcuts.js. No packages or browser required.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '../review_shortcuts_component/index.html'), 'utf8');
const handlers = {}, local = {}, sent = [];
let sequence = 0, removalCheck;
const frame = {isConnected: true};
const parent = {document: {
  body: {},
  addEventListener: (name, fn) => handlers[name] = fn,
  removeEventListener: (name, fn) => { if (handlers[name] === fn) delete handlers[name]; }
}, postMessage: value => sent.push(value)};
const window = {frameElement: frame,
  addEventListener: (name, fn) => local[name] = fn,
  removeEventListener: (name, fn) => { if (local[name] === fn) delete local[name]; }};
vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], {
  parent, window, crypto: {randomUUID: () => String(++sequence)},
  MutationObserver: class {
    constructor(fn) { removalCheck = fn; }
    observe() {}
    disconnect() {}
  }
});
const events = () => sent.filter(x => x.type === 'streamlit:setComponentValue');
const render = (context, enabled = true) => local.message({source: parent,
  data: {type: 'streamlit:render', args: {context, enabled}}});
const target = (tagName = 'DIV', type = '') => ({tagName, type, closest: () => null});
const press = (key, extra = {}) => {
  const event = {key, target: target(), preventDefault() {}, ...extra};
  handlers.keydown(event);
};
render('image1');
press('k', {target: target('INPUT', 'text')});
press('u', {target: target('TEXTAREA') , isComposing: true});
press('d', {target: {...target(), isContentEditable: true}});
press('d', {target: {...target(), closest: () => ({})}});
press('k', {ctrlKey: true});
press('k', {altKey: true});
press('k', {metaKey: true});
press('K', {shiftKey: true});
press('k', {repeat: true});
assert.equal(events().length, 0);
press('k', {target: target('INPUT', 'radio')});
assert.equal(events().length, 1);
assert.equal(events()[0].value.decision, 'keep');
press('d'); // Busy: even a different key cannot submit during this save.
assert.equal(events().length, 1);
render('image2');
press('k'); // Still held: new image must not receive another decision.
assert.equal(events().length, 1);
handlers.keyup({key: 'k'});
press('U');
assert.equal(events().length, 2);
assert.equal(events()[1].value.decision, 'unsure');
assert.equal(events()[1].value.context, 'image2');
handlers.keyup({key: 'U'});
render('image3', false);
press('d');
assert.equal(events().length, 2);
render('image3');
press('d');
assert.equal(events().length, 3);
assert.equal(events()[2].value.decision, 'discard');
frame.isConnected = false;
removalCheck();
assert.equal(handlers.keydown, undefined);
assert.equal(local.keydown, undefined);
console.log('Keyboard guards passed: typing, modifiers, repeat/held keys, save lock, disabled state and unmount cleanup.');
