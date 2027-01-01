const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('src/ldi/theme.js','utf8').split('// Ein gemeinsames')[0];
let cookie = '';
function view(page, old) {
  const events = {};
  const register = (type, fn) => {events[type] = fn};
  const document = {
    get cookie(){return cookie}, set cookie(value){cookie=value},
    documentElement:{dataset:{}}, body:{dataset:{page}},
    getElementById:id=>id==='theme-toggle'?document.button:null,
    createElement:()=>({setAttribute(key,value){this[key]=value}}),
    querySelector:()=>({append:b=>{document.button=b}}),
    addEventListener:register
  };
  vm.runInNewContext(source,{
    document, location:{protocol:'https:'},
    window:{addEventListener:register,setInterval:fn=>register('tick',fn)},
    localStorage:{getItem:()=>old,setItem:()=>{}}
  });
  events.DOMContentLoaded();
  return {events, document};
}
const admin=view('admin','dark');
const ask=view('ask','light');
assert.match(cookie,/; Secure$/);
admin.events.focus();
assert.equal(admin.document.documentElement.dataset.theme,'light');
const ocr=view('ocr','dark');
assert.equal(ocr.document.button['aria-pressed'],'false');
ocr.document.button.onclick();
ask.events.visibilitychange();
admin.events.tick();
for(const tab of [admin,ask,ocr,view('taxonomy','light')]){
  assert.equal(tab.document.documentElement.dataset.theme,'dark');
  assert.equal(tab.document.button['aria-pressed'],'true');
}
console.log('Farbauswahl, Übernahme, neue und offene Ansichten geprüft.');
