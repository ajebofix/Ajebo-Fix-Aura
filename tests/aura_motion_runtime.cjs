/* Execute the deployed client code in a minimal browser-shaped environment. */
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = fs.readFileSync('static/js/aura-signature-motion.js','utf8');
function fixture(reduce = false, hasObserver = true) {
  const listeners = {};
  const rootClasses = new Set();
  const arrived = new Set();
  const instrument = {matches: () => true,classList: {add: name => arrived.add(name)}};
  const surface = {matches: () => false,classList: {add: name => arrived.add(name)}};
  let observed = 0, unobserved = 0, disconnects = 0, callback;
  const preference = {matches: reduce, addEventListener: (_, fn) => listeners.preference = fn};
  const document = {
    hidden: false,
    documentElement: {classList: {toggle: (name, enabled) => enabled ? rootClasses.add(name) : rootClasses.delete(name)}},
    addEventListener: (name, fn) => listeners[name] = fn,
    querySelectorAll: () => [instrument,surface].filter((_,i) => !arrived.has(i === 0 ? "aura-instrument-arrived" : "aura-sequence-arrived")),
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
    enter: isIntersecting => callback([{target:instrument,isIntersecting},{target:surface,isIntersecting}]),
    counts: () => ({observed,unobserved,disconnects})};
}
let f=fixture();
assert.equal(f.counts().observed,2);
f.enter(false); assert.equal(f.arrived.size,0);
f.enter(true); assert(f.arrived.has('aura-instrument-arrived'));
assert(f.arrived.has("aura-sequence-arrived"));
assert.equal(f.counts().unobserved,2);
f.document.hidden=true; f.listeners.visibilitychange();
assert(f.rootClasses.has('aura-motion-paused'));
f.document.hidden=false; f.listeners.visibilitychange();
assert(!f.rootClasses.has('aura-motion-paused'));
assert.equal(f.counts().observed,2); // no replay on already-visible instrument
f=fixture(true);
assert.equal(f.counts().observed,0);
assert(f.rootClasses.has('aura-motion-paused'));
f.preference.matches=false; f.listeners.preference();
assert.equal(f.counts().observed,2);
assert(!f.rootClasses.has('aura-motion-paused'));
f=fixture(false,false);
assert.equal(f.counts().observed,0); // graceful static fallback
console.log('Aura motion runtime contract passed');

// Execute the original Rina state function against inert controls, no provider calls.
const rina = fs.readFileSync('templates/components/rina_chat.html','utf8');
const start = rina.indexOf('    function setChatEnabled(enabled)');
const end = rina.indexOf('    async function fetchJson', start);
assert(start !== -1 && end > start);
const ctx = {
  shell: {dataset:{}}, presenceStatusEl:{}, inputEl:{}, sendEl:{},
  vehicleSelectEl:null, vehicleSearchEl:null, vehicleSearchButtonEl:null, clearContextEl:null,
  selectedCarId:null, accountWelcome:'example', isProfessional:false, loading:false, responseReceived:false
};
vm.createContext(ctx);
vm.runInContext(rina.slice(start,end),ctx);
ctx.setChatEnabled(true);
assert.equal(ctx.shell.dataset.motionPhase,'ready');
ctx.loading=true;
ctx.setChatEnabled(true);
assert.equal(ctx.shell.dataset.motionPhase,'processing');
assert.equal(ctx.inputEl.disabled,true);
assert.equal(ctx.responseReceived,false);
ctx.loading=false;
ctx.responseReceived=true;
ctx.setChatEnabled(true);
assert.equal(ctx.shell.dataset.motionPhase,'response');
assert.equal(ctx.inputEl.disabled,false);
ctx.loading=true;
ctx.setChatEnabled(true);
assert.equal(ctx.responseReceived,false);
ctx.loading=false;
ctx.setChatEnabled(false);
assert.equal(ctx.shell.dataset.motionPhase,'unavailable');
assert.equal(ctx.inputEl.disabled,true);
console.log('Rina real-state presentation contract passed');
