/* Execute the deployed client code in a minimal browser-shaped environment. */
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = fs.readFileSync('static/js/aura-signature-motion.js','utf8');
function fixture(reduce = false, hasObserver = true) {
  const listeners = {};
  const rootClasses = new Set();
  const arrived = new Set();
  const instrument = {classList: {add: name => arrived.add(name)}};
  let observed = 0, unobserved = 0, disconnects = 0, callback;
  const preference = {matches: reduce, addEventListener: (_, fn) => listeners.preference = fn};
  const document = {
    hidden: false,
    documentElement: {classList: {toggle: (name, enabled) => enabled ? rootClasses.add(name) : rootClasses.delete(name)}},
    addEventListener: (name, fn) => listeners[name] = fn,
    querySelectorAll: () => arrived.size ? [] : [instrument],
  };
  const window = {matchMedia: () => preference};
  class IO {
    constructor(fn) {callback = fn}
    observe() {observed++}
    unobserve() {unobserved++}
    disconnect() {disconnects++}
  }
  if (hasObserver) window.IntersectionObserver = IO;
  vm.runInNewContext(source,{window,document,IntersectionObserver: IO});
  return {listeners, rootClasses, arrived, instrument, preference, document,
    enter: isIntersecting => callback([{target:instrument,isIntersecting}]),
    counts: () => ({observed,unobserved,disconnects})};
}
let f=fixture();
assert.equal(f.counts().observed,1);
f.enter(false); assert.equal(f.arrived.size,0);
f.enter(true); assert(f.arrived.has('aura-instrument-arrived'));
assert.equal(f.counts().unobserved,1);
f.document.hidden=true; f.listeners.visibilitychange();
assert(f.rootClasses.has('aura-motion-paused'));
f.document.hidden=false; f.listeners.visibilitychange();
assert(!f.rootClasses.has('aura-motion-paused'));
assert.equal(f.counts().observed,1); // no replay on already-visible instrument
f=fixture(true);
assert.equal(f.counts().observed,0);
assert(f.rootClasses.has('aura-motion-paused'));
f.preference.matches=false; f.listeners.preference();
assert.equal(f.counts().observed,1);
assert(!f.rootClasses.has('aura-motion-paused'));
f=fixture(false,false);
assert.equal(f.counts().observed,0); // graceful static fallback
console.log('Aura motion runtime contract passed');
