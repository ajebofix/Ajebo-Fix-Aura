const assert = require("node:assert/strict");
const test = require("node:test");
const vm = require("node:vm");
const fs = require("node:fs");
const source = fs.readFileSync(require("node:path").join(__dirname, "../static/js/prince_pilot_operator.js"), "utf8");

test("intake validates notice, preserves draft on expired session, retries with renewed CSRF", async () => {
  const data = new Map(Object.entries({full_name:"Synthetic client", privacy_notice_version:"notice",
    participation_confirmed:"on", vehicle_brand:"Mercedes-Benz", vehicle_model:"S-Class", vin:"WDD2211561A123456"}));
  const feedback = {}, submit = {}, signIn = {hidden:true};
  let handler, resets = 0, requests = [], authorized = false, navigated = false;
  const form = {dataset:{intakeUrl:"/intake",sessionUrl:"/session"}, reportValidity:()=>true,
    querySelector:()=>signIn, querySelectorAll:()=>[], elements:{namedItem:()=>({focus(){}})},
    addEventListener:(_,fn)=>handler=fn, reset(){resets++}};
  const document = {
    getElementById:id=>({"prince-intake-form":form,"submit-intake":submit,"intake-message":feedback}[id] || null),
    querySelector:()=>({getAttribute:()=>"old-token"}), querySelectorAll:()=>[]
  };
  const fetch = async (url, options) => {
    requests.push({url,options});
    return url==="/session"
      ? {status:authorized?200:401,ok:authorized,json:async()=>({csrf_token:"fresh-token"})}
      : {ok:true,status:201};
  };
  vm.runInNewContext(source, {document,fetch, FormData:class {get(key){return data.get(key)}}, URL,
    window:{location:{href:"https://example.test/operator",replace(){navigated=true}}}});
  const event = {preventDefault(){}};
  await handler(event);
  assert.equal(requests.length,0);
  assert.match(feedback.textContent,/confirm the vehicle-details notice/);
  data.set("vehicle_details_confirmed","on");
  await handler(event);
  assert.deepEqual(requests.map(r=>r.url),["/session"]);
  assert.equal(signIn.hidden,false);
  assert.equal(resets,0);
  assert.equal(submit.disabled,false);
  authorized=true;
  await handler(event);
  assert.deepEqual(requests.map(r=>r.url),["/session","/session","/intake"]);
  assert.equal(requests[2].options.headers["X-CSRF-Token"],"fresh-token");
  assert.equal(JSON.parse(requests[2].options.body).vehicle_details_confirmed,true);
  assert.equal(resets,1);
  assert.equal(navigated,true);
});
