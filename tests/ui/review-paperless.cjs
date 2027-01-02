const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const code=fs.readFileSync('src/ldi/review_ui.js','utf8').replace(/\r\n/g,'\n');
const part=(from,to)=>code.slice(code.indexOf(from),code.indexOf(to,code.indexOf(from)));
function make(tag,text){return {tag,text,children:[],append(...n){this.children.push(...n)},replaceChildren(...n){this.children=n}}}
const nodes={'paperless-status':make('div'),'paperless-note':{hidden:true},warnings:make('div')};
const ctx={$:id=>nodes[id],element:make,draft:{},sources:[],labels:{},current:null};vm.createContext(ctx);
vm.runInContext(part('function paperlessActive(','function renderPaperless(')+part('function renderPaperless(','\n}\n')+'\n}\n'+part('function emptyValue(','function valueLabel(')+part('function visibleIssues(',"$('fill-suggestions').onclick")+part('function renderWarnings(','function showPrevious('),ctx);
const text=n=>(n.text||'')+(n.children||[]).map(text).join(' ');
function show(paperless){ctx.current={paperless,proposal:{fields:{title:null}},fields:{},generation:1};ctx.renderPaperless();ctx.renderWarnings();return text(nodes['paperless-status'])+text(nodes.warnings)}
let shown=show({state:'disabled',error:null,fields:[],url:'https://archive.example.test/documents/1/details'});
assert.doesNotMatch(shown,/Paperless/);assert.match(shown,/Ein Titel fehlt\./);assert(nodes['paperless-note'].hidden);
shown=show({state:'waiting_review',error:null,fields:[],url:null});
assert.match(shown,/Metadatenübertragung wartet auf deine Freigabe/);assert.match(shown,/keine Titeländerung nach Paperless/);assert(!nodes['paperless-note'].hidden);
// Sichtbarer Ausgangstext darf ohne Anbindung nichts versprechen.
const html=fs.readFileSync('src/ldi/review_ui.html','utf8').replace(/<span id="paperless-note" hidden>.*?<\/span>/,'');
assert.doesNotMatch(html.replace('id="paperless-status"',''),/Paperless|Übertragung/);
console.log('Paperless-Hinweise nur mit aktiver Anbindung.');
