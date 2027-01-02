const fs=require('fs'),vm=require('vm'),assert=require('assert');
const script=fs.readFileSync('src/ldi/review_ui.js','utf8').split('// Status lesen, niemals Formularwerte')[1].split('// Nur explizit angeforderte Ergänzungen')[0];
const nodes={'processing-status':{textContent:''},'load-results':{hidden:true}};
const original={id:'a',generation:1,revision:0,jobs:[{id:'j',stage:'ocr:docling',state:'pending'}]};
let reply;
const ctx={current:original,loadVersion:1,busy:false,document:{visibilityState:'visible'},$:id=>nodes[id],setInterval:()=>{},api:async()=>({json:async()=>reply})};vm.createContext(ctx);vm.runInContext('// Status lesen, niemals Formularwerte'+script,ctx);
(async()=>{
 reply={...original,jobs:[{id:'j',stage:'ocr:docling',state:'running'}]};await ctx.pollProcessing();assert.match(nodes['processing-status'].textContent,/läuft/);assert(nodes['load-results'].hidden);
 reply={...original,jobs:[{id:'j',stage:'ocr:docling',state:'succeeded'}]};await ctx.pollProcessing();assert.match(nodes['processing-status'].textContent,/Neue Ergebnisse/);assert(!nodes['load-results'].hidden);assert.strictEqual(ctx.current,original);
 ctx.api=async()=>{ctx.current={id:'b'};ctx.loadVersion++;return {json:async()=>reply}};nodes['processing-status'].textContent='anderes Dokument';await ctx.pollProcessing();assert.equal(nodes['processing-status'].textContent,'anderes Dokument');
 console.log('Statuswechsel, Formularerhalt und veraltete Antworten geprüft.');
})().catch(e=>{console.error(e);process.exit(1)});

const admin=fs.readFileSync('src/ldi/admin_ui.js','utf8');
vm.runInContext(admin.slice(admin.indexOf('function retryableJobs('),admin.indexOf('function renderDocuments(')),ctx);
const eligible=ctx.retryableJobs([{jobs:[
 {stage:'extract',state:'failed'},
 {stage:'classify',state:'needs_review'},
 {stage:'classify',state:'retry_wait'},
 {stage:'extract',state:'needs_review',error:'NeedsReview:apple_ocr_unknown_outcome_reconcile_required'},
 {stage:'archive',state:'failed'},
 {stage:'sync:1',state:'failed'}
]}]);
assert.equal(eligible.map(j=>j.stage).join(','),'extract,classify');
ctx.renderProcessing({jobs:[{stage:'classify',state:'failed',hint:'Modell prüfen',attempts:2}]},true);
assert.match(nodes['processing-status'].textContent,/Feldauswertung.*Modell prüfen.*Versuche: 2/);
