/* Regression: quotation POST is native, not a technician assignment request.
 * Lightweight DOM/event harness executes the actual shared management script.
 */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

function form(classes, dataset = {}) {
  const handlers = [];
  return {
    classes: new Set(classes.split(" ")),
    dataset,
    handlers,
    querySelector() { return {}; },
    closest() { return { querySelector() { return {}; } }; },
    addEventListener(type, callback) { if (type === "submit") handlers.push(callback); },
    reportValidity() { return false; },
  };
}

test("only the assignment form is intercepted; customer quotation retains native POST", async () => {
  const assignment = form("assignment-form", { assignmentUrl: "/assign" });
  // Simulate an unrelated form still using the shared visual CSS class.
  const sharedStyle = form("assignment-form");
  const quotation = form("customer-estimate-form");
  const correction = form("assignment-form estimate-category-form", { url: "/correct-categories" });
  const approval = form("assignment-form estimate-approve-form", { url: "/approve" });
  const forms = [assignment, sharedStyle, quotation, correction, approval];
  const document = {
    querySelector(selector) {
      return selector.startsWith("meta") ? { getAttribute() { return "test-csrf"; } } : null;
    },
    querySelectorAll(selector) {
      return forms.filter(node => selector.split(",").some(raw => {
        const rule = raw.trim();
        const classNames = [...rule.matchAll(/\.([\w-]+)/g)].map(match => match[1]);
        if (!classNames.every(name => node.classes.has(name))) return false;
        if (rule.includes("[data-assignment-url]") && !node.dataset.assignmentUrl) return false;
        return classNames.length > 0;
      }));
    },
  };
  const script = fs.readFileSync(path.join(__dirname, "../static/js/prince_management.js"), "utf8");
  vm.runInNewContext(script, { document, console });
  assert.equal(assignment.handlers.length, 1, "assignment handler must still work");
  assert.equal(sharedStyle.handlers.length, 0, "visual class cannot opt into assignment handler");
  assert.equal(quotation.handlers.length, 0, "native quotation submit must not be cancelled");
  assert.equal(correction.handlers.length, 1, "correction must have only its own handler");
  assert.equal(approval.handlers.length, 1, "approval must have only its own handler");
  for (const [node, shouldCancel] of [[assignment, true], [quotation, false], [sharedStyle, false]]) {
    let cancelled = false;
    for (const handler of node.handlers) await handler({ preventDefault() { cancelled = true; } });
    assert.equal(cancelled, shouldCancel);
  }
});
