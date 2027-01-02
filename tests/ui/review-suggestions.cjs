const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const code=fs.readFileSync('src/ldi/review_ui.js','utf8');
const ctx={};vm.createContext(ctx);
vm.runInContext(code.slice(code.indexOf('function emptyValue('),code.indexOf('function valueLabel('))+code.slice(code.indexOf('function visibleIssues('),code.indexOf("$('fill-suggestions').onclick")),ctx);
const proposal={fields:{title:'Neu',amount:'119.00',net:'90',tax:'19',additional_expenses:'10',currency:'EUR',evidence:{title:['a'],amount:['a'],net:['a'],tax:['old'],additional_expenses:['a'],currency:['fake']}},conflicts:['net'],validation_issues:[]};
const draft={title:'Manuell',amount:'119',additional_expenses:'10',evidence:{additional_expenses:['existing']}};
const before=JSON.stringify(draft);
const result=ctx.suggestedAdditions(proposal,draft,[{id:'a',generation:2},{id:'old',generation:1}],2);
assert.deepEqual(Object.keys(result),['amount']); // same value, missing evidence only
assert.equal(JSON.stringify(draft),before);
proposal.conflicts=[];proposal.validation_issues=[{field:'net'}];
assert(!ctx.suggestedAdditions(proposal,draft,[{id:'a',generation:2}],2).net);
proposal.validation_issues=[];
assert.equal(ctx.suggestedAdditions(proposal,draft,[{id:'a',generation:2}],2).net.value,'90');
console.log('Manuelle Werte, vorhandene Belege, Konflikte, ungültige und alte Quellen geschützt.');
const discarded={fields:{tax:null,additional_expenses:null},validation_issues:[
 {field:'tax',code:'unsupported_claim'},{field:'additional_expenses',code:'unsupported_claim'},
 {field:'amount',code:'unsupported_claim'},{field:'tax',code:'invalid_field_value'}
]};
assert.equal(ctx.visibleIssues(discarded).map(x=>x.code).join(','),'unsupported_claim,invalid_field_value');
const examples=[
 ['Rechnung','amount','139.00','139.00',true],
 ['Vertrag','document_date','2030-03-04','17',false],
 ['Bescheid','due_date','2030-05-04','4.5.2030',true],
 ['Scan','invoice_number','0032','32',false],
 ['Tabelle','net','120.00','1120.00',false]
];
for(const [name,key,value,token,expected] of examples){
 for(const engine of ['apple_only','paddle_only'])
  assert.equal(ctx.numericDifference(key,value,{[engine]:[token]}),expected,name);
}
