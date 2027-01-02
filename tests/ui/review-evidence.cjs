const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const code=fs.readFileSync('src/ldi/review_ui.js','utf8');
function el(tag,text,cls){return {tag,text,cls,children:[],dataset:{},scrollTop:600,value:'',append(...items){this.children.push(...items)},replaceChildren(){this.children=[]},showModal(){this.open=true}}}
const nodes=Object.fromEntries(['source-list','source-filter','evidence-dialog-title','evidence'].map(id=>[id,el(id)]));
const sources=[{id:'a',page:1,text:'Alpha'},{id:'b',page:2,text:'Beta'},{id:'c',page:3,text:'Gamma'}];
const ctx={sources,draft:{evidence:{amount:['b'],title:['c']}},labels:{amount:'Betrag',title:'Titel'},evidenceSelection:new Set(),evidenceField:null,$:id=>nodes[id],element:el,document:{createElement:el},applyEvidence(){},goPage(){}};
vm.createContext(ctx);
vm.runInContext(code.slice(code.indexOf('function openEvidence('),code.indexOf('function applyEvidence(')),ctx);
ctx.openEvidence('amount');
let rows=nodes['source-list'].children.filter(n=>n.cls==='source');
assert.equal(rows[0].children[1].text,'Beta');
assert.equal(nodes['source-list'].scrollTop,0);
assert.equal(nodes.evidence.scrollTop,0);
assert.equal(rows[0].children[0].children[0].checked,true);
nodes['source-list'].scrollTop=500;ctx.openEvidence('title');
rows=nodes['source-list'].children.filter(n=>n.cls==='source');
assert.equal(rows[0].children[1].text,'Gamma');
assert.equal(nodes['source-list'].scrollTop,0);
assert.deepEqual(sources.map(s=>s.id),['a','b','c']);
nodes['source-filter'].value='Alpha';ctx.renderSources();
assert.equal(ctx.evidenceSelection.has('c'),true);
console.log('Belegsortierung, Feldwechsel, Scrollreset und gefilterte Auswahl geprüft.');
const proposal={conflicts:['title'],consolidation:{alternatives:{title:[
 {value:'First',source_ids:['a']},{value:'Second',source_ids:['b']},{value:'Expired',source_ids:['c']}
]}}};
Object.assign(ctx,{current:{proposal,proposal_current:true,generation:1},categories:[],valueLabel:(_,v)=>v,
 baseline:{},renderFields(){},dirty:false});
sources.forEach(s=>s.generation=s.id==='c'?0:1);
nodes.checked={checked:true};
ctx.draft.title='Manual';
vm.runInContext(code.slice(code.indexOf('function selectionKey('),code.indexOf('function renderFields(')),ctx);
const field=el('div');
ctx.renderAlternatives(field,'title','text');
const entries=field.children[0].children;
assert.deepEqual(entries.filter(x=>x.tag==='strong').map(x=>x.text),['First','Second']);
assert.equal(ctx.draft.title,'Manual');
entries.filter(x=>x.text==='Wert und Belege übernehmen')[1].onclick();
assert.equal(ctx.draft.title,'Second');
assert.equal(ctx.draft.evidence.title.join(','),'b');
assert.equal(nodes.checked.checked,false);
ctx.current.proposal_current=false;
const stale=el('div');
ctx.renderAlternatives(stale,'title','text');
assert.equal(stale.children.length,0);

ctx.current.proposal_current=true;
ctx.baseline=structuredClone(ctx.draft);
ctx.renderWarnings=()=>{};
ctx.refreshResolutions();
assert.equal(ctx.dirty,true); // selbst der vorausgewählte Wert zählt
assert.equal(ctx.isResolved(ctx.current,ctx.draft,sources,'title'),true);
const chosen=el('div');
ctx.renderAlternatives(chosen,'title','text');
assert.equal(chosen.children[0].open,false);
ctx.draft.evidence.title=['a'];
ctx.refreshResolutions();
ctx.draft.evidence.title=['b'];
assert.equal(ctx.isResolved(ctx.current,ctx.draft,sources,'title'),false);
