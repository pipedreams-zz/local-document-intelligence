'use strict';
const $=id=>document.getElementById(id);
const sessionKey='ldi-review-session';
const fragment=new URLSearchParams(location.hash.slice(1));
if(fragment.has('session')){sessionStorage.setItem(sessionKey,fragment.get('session'));history.replaceState(null,'',location.pathname)}
let session=sessionStorage.getItem(sessionKey)||'';
let imageURL=null,pageCount=1,currentPage=1,pageRequest=0;
let savedReason='';
let current=null,sources=[],options={},draft={},baseline={},documentRows=[],pdfURL=null,dirty=false,busy=false,evidenceField=null,evidenceSelection=new Set(),loadVersion=0;
const labels={title:'Titel',type:'Dokumenttyp',correspondent:'Absender / Korrespondent',document_date:'Dokumentdatum',received_date:'Eingangsdatum',due_date:'Fälligkeitsdatum',language:'Sprache',domain:'Zugriffsbereich',tags:'Schlagwörter',summary:'Zusammenfassung',amount:'Gesamtbetrag',net:'Nettobetrag',tax:'Steuerbetrag',additional_expenses:'Zusätzliche Auslagen',currency:'Währung',invoice_number:'Rechnungsnummer',contract_reference:'Vertragsreferenz'};
Object.assign(labels,{classification_domain:'Fachliche Domain',organisation:'Eigene Organisation',project:'Projekt / Produkt',property:'Immobilie',subjects:'Sachgebiete',sender_name:'Absender (laut Dokument)',recipient_name:'Empfänger (laut Dokument)',customer_number:'Kundennummer',order_number:'Bestellnummer',delivery_date:'Lieferdatum',contract_start:'Vertragsbeginn',contract_end:'Vertragsende',notice_period:'Kündigungsfrist (Wortlaut)',renewal_terms:'Verlängerungsregel',payment_interval:'Zahlungsintervall',contract_parties:'Vertragsparteien'});
const categories=['types','correspondents','tags','classification_domains','organisations','projects','properties','subjects'];
const multi=kind=>['tags','subjects'].includes(kind);
const definitions=[['title','text'],['type','types'],['correspondent','correspondents'],['document_date','date'],['received_date','date'],['due_date','date'],['amount','decimal'],['net','decimal'],['tax','decimal'],['additional_expenses','decimal'],['currency','text'],['invoice_number','text'],['contract_reference','text'],['language','text'],['tags','tags'],['summary','textarea']];
definitions.push(['classification_domain','classification_domains'],['organisation','organisations'],['project','projects'],['property','properties'],['subjects','subjects'],['sender_name','text'],['recipient_name','text'],['customer_number','text'],['order_number','text'],['delivery_date','date'],['contract_start','date'],['contract_end','date'],['notice_period','textarea'],['renewal_terms','textarea'],['payment_interval','text'],['contract_parties','textarea']);
const jobLabels={extract:'Texterkennung',classify:'Inhaltsanalyse','classify:joint':'Gemeinsame OCR-Auswertung',archive:'Archivierung','ocr:docling':'Docling-Nachprüfung'};
const statusLabels={pending:'Zu prüfen',approved:'Freigegeben',rejected:'Abgelehnt'};
const errorMessages={review_session_required:'Die Sitzung ist nicht mehr gültig. Öffne den aktuellen Sitzungslink aus dem Terminal.',revision_or_generation_conflict:'Das Dokument wurde inzwischen neu verarbeitet oder von jemand anderem geändert. Lade es erneut, bevor du speicherst.',inconsistent_amounts:'Die Beträge passen nicht zusammen: Gesamtbetrag muss Netto + Steuer + zusätzliche Auslagen ergeben. Auslagen nur eintragen, wenn sie nicht bereits im Nettobetrag enthalten sind. Deine Eingaben bleiben erhalten.',invalid_values:'Ein Wert ist ungültig. Prüfe Datumsangaben, Währung und die Summe aus Netto- und Steuerbetrag.',invalid_request:'Die Eingabe ist unvollständig oder ungültig.',needs_review:'Die Angaben können noch nicht freigegeben werden. Prüfe fehlende Belege, Widersprüche und den Dokumenttyp.',not_found_or_forbidden:'Dokument nicht gefunden oder nicht für dein Review-Konto freigegeben.',rate_limit:'Zu viele Anfragen. Bitte eine Minute warten.',service_unavailable:'Der Dienst ist momentan nicht verfügbar.'};
function notice(text,error=false){$('notice').textContent=text;$('notice').classList.toggle('error',error)}
function locked(){ $('locked').hidden=false;$('workspace').hidden=true; }
async function api(path,init={}){const r=await fetch('/backend/v1'+path,{...init,headers:{'X-LDI-Review-Session':session,...(init.body?{'Content-Type':'application/json'}:{}),...init.headers}});if(!r.ok){let data={};try{data=await r.json()}catch{}if(r.status===401){location.assign('/login');locked();}const code=data.error||data.detail;throw Object.assign(Error(errorMessages[code]||`Anfrage fehlgeschlagen (${r.status}).`),{field:data.field,code})}return r}
function element(tag,text,className){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(className)el.className=className;return el}
function emptyValue(value){return value===null||value===undefined||value===''||(Array.isArray(value)&&!value.length)||(value==='unclassified'||value==='UNASSIGNED')}
function valueLabel(key,value){if(emptyValue(value))return 'Nicht erkannt';const cat={type:'types',correspondent:'correspondents',tags:'tags',subjects:'subjects',classification_domain:'classification_domains',organisation:'organisations',project:'projects',property:'properties'}[key];if(Array.isArray(value))return value.map(v=>options[cat]?.[v]?.label||v).join(', ');return options[cat]?.[value]?.label||String(value)}
async function loadList(){const r=await api('/reviews?status='+$('filter').value);documentRows=await r.json();$('count').textContent=documentRows.length;$('documents').replaceChildren();for(const row of documentRows){const card=element('button',undefined,'doc-card');card.type='button';card.dataset.doc=row.id;card.append(element('strong',row.label||'Dokument'));const info=[row.document_date,row.amount?[row.amount,row.currency].filter(Boolean).join(' '):null].filter(Boolean);card.append(element('small',info.join(' · ')||'Angaben noch unvollständig'));card.onclick=()=>selectDocument(row);$('documents').append(card)}if(!documentRows.length)$('documents').append(element('p','Keine Dokumente in dieser Ansicht.','muted'));highlight()}
function highlight(){for(const card of $('documents').children)card.classList.toggle('selected',card.dataset.doc===current?.id)}
function canLeave(){return !(dirty||$('reason').value!==savedReason)||confirm('Nicht gespeicherte Änderungen verwerfen?')}
function clearDocument(){renderProcessing(null,false);savedReason='';$('reason').value='';loadVersion++;current=null;dirty=false;$('ocr-text').replaceChildren();$('ocr-count').textContent='';$('document').hidden=true;$('empty').hidden=false;$('original').removeAttribute('src');pageRequest++;if(imageURL){URL.revokeObjectURL(imageURL);imageURL=null}if(pdfURL){URL.revokeObjectURL(pdfURL);pdfURL=null}}
async function selectDocument(row){if(busy||!canLeave())return;const version=++loadVersion;notice('Dokument wird geladen …');$('processing-status').textContent='Dokumentstatus wird geladen …';$('load-results').hidden=true;dirty=false;$('checked').checked=false;$('document').hidden=true;try{const [detail,sourceResponse,pdfResponse]=await Promise.all([api('/reviews/'+row.id),api('/documents/'+row.id+'/sources'),api('/documents/'+row.id+'/original')]);const [data,src,pdf]=await Promise.all([detail.json(),sourceResponse.json(),pdfResponse.blob()]);if(version!==loadVersion)return;current=data;sources=src;restoreResolutions();renderOCR();draft=structuredClone(data.draft?data.draft.fields:data.review_status==='pending'?(data.proposal_current?({...data.proposal.fields,...data.fields}):(data.fields||{})):(data.fields||{}));draft.domain=data.domain;draft.classification_domain=draft.classification_domain||'UNASSIGNED';draft.evidence=draft.evidence||{};baseline=structuredClone(draft);if(pdfURL)URL.revokeObjectURL(pdfURL);pdfURL=URL.createObjectURL(pdf);await showPage(1);$('open-original').href=pdfURL;$('page-hint').textContent='Seite 1';$('doc-title').textContent=row.label||'Dokument';$('review-state').textContent=statusLabels[data.review_status];$('reason').value=data.draft?.reason||'';savedReason=$('reason').value;$('draft-status').textContent=data.draft?'Zwischenstand gespeichert · noch nicht freigegeben.':'Noch kein Zwischenstand gespeichert.';$('empty').hidden=true;$('document').hidden=false;renderPaperless();renderWarnings();renderFields();showPrevious();highlight();notice('');renderProcessing(current,false)}catch(e){if(version===loadVersion){clearDocument();notice(e.message,true)}}}
function renderWarnings(){const box=$('warnings');box.replaceChildren();
 if(current.proposal_current&&current.proposal.ocr_pages_without_text?.length)box.append(element('p','Apple Vision: kein Text auf Seite(n) '+current.proposal.ocr_pages_without_text.join(', ')+'. Bitte am Original prüfen, ob diese Seiten leer sind oder Inhalt fehlt.'));
 const comparison=current.proposal_current?current.proposal.ocr_comparison:null;
 if(comparison){box.append(element('p',comparison.status==='completed'?'Apple + Paddle: Gegenprüfung abgeschlossen. Übereinstimmung ist keine automatische Freigabe.':'Apple-Text vorhanden; Paddle-Gegenprüfung unvollständig.'));
 const paddleReasons={paddle_repetition_loop:'Wiederholungsschleife im Paddle-Modell erkannt. Mehr Wartezeit hilft hier nicht.',paddle_output_truncated:'Paddle hat das Tokenlimit erreicht.',paddle_block_timeout:'Paddle hat das Zeitlimit erreicht.',paddle_models_missing:'Lokale Paddle-Modellgewichte fehlen.',paddle_mlx_start_failed:'Die lokale MLX-Laufzeit konnte nicht starten.',paddle_empty_page:'Paddle hat eine leere Seite geliefert.'};
 if(comparison.status!=='completed'&&paddleReasons[comparison.error])box.append(element('p',paddleReasons[comparison.error]+' Apple-Ergebnis und manuelle Angaben bleiben erhalten.'));

 if(comparison.differences?.length){const details=element('details');details.append(element('summary',`Zahlenabweichungen auf ${comparison.differences.length} Seite(n) anzeigen`));const fields=current.proposal.fields||{};
 const affected=Object.keys(fields).filter(key=>comparison.differences.some(diff=>
   numericDifference(key,fields[key],diff)&&sources.some(row=>row.page===diff.page&&fields.evidence?.[key]?.includes(row.id))));
 details.append(element('p',affected.length?'Einseitig erkannte Vorschlagswerte: '+affected.map(k=>labels[k]||k).join(', '):'Der Seitenvergleich allein zeigt keinen Feldkonflikt.'));
 for(const diff of comparison.differences)details.append(element('p',`Seite ${diff.page} · nur Apple: ${diff.apple_only.join(', ')||'–'} · nur Paddle: ${diff.paddle_only.join(', ')||'–'}`));box.append(details);}}
if(current.docling_check?.status==='incomplete')box.append(element('p','Docling-Text vorhanden; zusätzliche Feldauswertung unvollständig.'));for(const issue of visibleIssues(current.proposal)){box.append(element('p',(labels[issue.field]||issue.field)+': '+({document_date_may_be_start:'Datum entspricht dem Vertragsbeginn; Dokumentdatum bitte separat prüfen',incomplete_extraction:'Ein Teil der Auswertung fehlt; vollständig am Original prüfen',invoice_direction_unknown:'Rechnungsrichtung ohne eigene Organisation nicht bestimmbar',unknown_catalogue_value:'Noch keinem Stammdateneintrag zugeordnet',invalid_field_value:'Ungültiger Wert wurde nicht übernommen',inconsistent_amounts:'Beträge oder Währung widersprüchlich',unsupported_claim:'Automatischer Vorschlag ohne passenden Beleg verworfen',too_many_subjects:'Mehr als fünf Sachgebiete'}[issue.code]||'Prüfung erforderlich')+(issue.candidate?' – Vorschlag: '+issue.candidate:'')))}if(current.proposal.ocr_field_check?.status==='incomplete')box.append(element('p','Die zusätzliche Paddle-Feldauswertung ist unvollständig. Apple-Vorschläge bleiben erhalten.'));const conflicts=current.proposal_current?(current.proposal.conflicts||[]).filter(key=>!isResolved(current,draft,sources,key)):[];if(conflicts.length)box.append(element('p','Abweichende Vorschläge zur Prüfung: '+conflicts.map(k=>labels[k]||k).join(', ')+'. Bitte die richtigen Werte am Original prüfen.'));for(const j of current.jobs||[]){if(j.state==='needs_review'||j.state==='failed'){let detail=j.error?.includes('no_supported_fields')?'Das Modell hat keine verwertbaren Angaben geliefert.':j.error?.includes('empty_extraction')?'Es wurde kein nutzbarer Text erkannt.':'Verarbeitung benötigt Prüfung.';box.append(element('p',(jobLabels[j.stage]||j.stage)+': '+detail))}else if(['pending','running','retry_wait'].includes(j.state))box.append(element('p',(jobLabels[j.stage]||j.stage)+': noch in Verarbeitung. Bitte vor der Freigabe aktualisieren.'))}if((!current.proposal_current||!current.proposal.fields)&&current.review_status==='pending')box.append(element('p','Noch kein Vorschlag vorhanden. Du kannst Angaben manuell ergänzen und belegen.'));if(!draft.title)box.append(element('p','Ein Titel fehlt.'+(paperlessActive()?' Ohne Titel wird keine Titeländerung nach Paperless übertragen.':'')))}
function showPrevious(){const has=Object.keys(current.fields||{}).some(k=>k!=='evidence'&&!emptyValue(current.fields[k]));$('previous').hidden=!has||current.review_status!=='pending';$('previous-values').textContent=Object.entries(current.fields||{}).filter(([k,v])=>k!=='evidence'&&!emptyValue(v)).map(([k,v])=>(labels[k]||k)+': '+valueLabel(k,v)).join('\n')}
function selectionKey(values,key){
 return JSON.stringify([values[key],[...(values.evidence?.[key]||[])].sort()]);
}
function isResolved(doc,values,rows,key){
 if(!doc?.proposal_current||!doc.proposal.conflicts?.includes(key))return false;
 const mark=doc.resolutions?.[key];
 if(!mark||mark.generation!==doc.generation||mark.selection!==selectionKey(values,key))return false;
 const ids=values.evidence?.[key]||[];
 return ids.length>0&&ids.every(id=>rows.some(s=>s.id===id&&s.generation===doc.generation));
}
function restoreResolutions(){
 current.resolutions={};
 for(const key of current.draft?.resolved||[]){
  current.resolutions[key]={generation:current.generation,selection:selectionKey(current.draft.fields,key)};
 }
}
function refreshResolutions(){
 if(!current)return;
 for(const key of Object.keys(current.resolutions||{})){
  if(isResolved(current,draft,sources,key))continue;
  delete current.resolutions[key];
  const box=$('variants-'+key);
  if(box){box.dataset.resolved='false';box.open=true;box.querySelector('summary').textContent='Abweichende Vorschläge mit Belegen'}
 }
 const resolved=Object.keys(current.resolutions||{}).sort();
 dirty=JSON.stringify(draft)!==JSON.stringify(baseline)||JSON.stringify(resolved)!==JSON.stringify(current.draft?.resolved||[]);
 renderWarnings();
}
function renderAlternatives(field,key,kind){
 if(!current.proposal_current)return;
 const proposal=current.proposal;
 const info=proposal.consolidation;
 const conflict=proposal.conflicts?.includes(key);
 const variants=info?.alternatives?.[key]||[];
 const totals=key==='amount'?info?.totals||[]:[];
 if(!variants.length&&!totals.length){
  if(conflict)field.append(element('p','Abweichende Vorschläge. Der frühere Prüfstand enthält keine Vergleichswerte. Für Details erneut verarbeiten.','field-note'));
  return;
 }
 const details=element('details');
 details.className='review-variants';
 details.id='variants-'+key;
 const resolved=isResolved(current,draft,sources,key);
 details.open=!!conflict&&!resolved;
 details.dataset.resolved=String(resolved);
 details.append(element('summary',resolved?'✓ Geklärt · Auswahl prüfen':conflict?'Abweichende Vorschläge mit Belegen':'KI bewertet die Formulierungen als gleichwertig · vergleichen'));
 const available=new Map(sources.filter(s=>s.generation===current.generation).map(s=>[s.id,s]));
 for(const item of [...variants,...totals]){
  const refs=item.source_ids.map(id=>available.get(id)).filter(Boolean);
  if(!refs.length){details.append(element('p','Keine aktuelle Belegstelle verfügbar.','field-note'));continue;}
  const isTotal=totals.includes(item);
  details.append(element('strong',(isTotal?'Summenzeile · ':'')+valueLabel(key,item.value)));
  for(const s of refs){
   const line=element('p',s.text,'field-note');
   const link=element('button','Seite '+s.page+' · '+(s.engine||'OCR'));
   link.type='button';
   link.onclick=()=>goPage(s.page);
   details.append(line,link);
  }
  if(!isTotal&&refs.length===item.source_ids.length&&(!categories.includes(kind)||Object.hasOwn(options[kind]||{},item.value))){
   const take=element('button','Wert und Belege übernehmen');
   take.type='button';
   take.onclick=()=>{
    draft[key]=item.value;
    draft.evidence[key]=[...item.source_ids];
    if(conflict){
     current.resolutions??={};
     current.resolutions[key]={generation:current.generation,selection:selectionKey(draft,key)};
    }
    dirty=JSON.stringify(draft)!==JSON.stringify(baseline);
    $('checked').checked=false;
    renderFields();
   };
   details.append(take);
  }
 }
 field.append(details);
}

function renderFields(){const joint=current.proposal.joint_ocr;$('joint-status').textContent=joint?'Gemeinsam ausgewertet: '+joint.engines.join(', ')+(joint.status==='incomplete'?' · teilweise unvollständig':' · Belege automatisch zugeordnet'):'';const root=$('fields');root.replaceChildren();for(const [key,kind] of definitions){const field=element('div',undefined,'field');const head=element('div',undefined,'field-head');const label=element('label',labels[key],'field-label');label.htmlFor='field-'+key;const ev=element('button',undefined,'evidence-button');ev.id='evidence-'+key;ev.type='button';ev.onclick=()=>openEvidence(key);head.append(label,ev);field.append(head);renderAlternatives(field,key,kind);let input;if(categories.includes(kind)){input=document.createElement('select');if(multi(kind))input.multiple=true;else{const option=element('option',kind==='types'?'Nicht zugeordnet':'Nicht erkannt');option.value=kind==='types'?'unclassified':kind==='classification_domains'?'UNASSIGNED':'';input.append(option)}for(const [id,item] of Object.entries(options[kind]||{})){if(id==='unclassified'||id==='UNASSIGNED')continue;const retained=multi(kind)?(draft[key]||[]).includes(id):draft[key]===id;if(item.archived&&!retained)continue;const option=element('option',(item.label||id)+(item.archived?' · archiviert':''));option.value=id;option.selected=multi(kind)?(draft[key]||[]).includes(id):draft[key]===id;input.append(option)}if(!Object.keys(options[kind]||{}).length){input.disabled=true;field.append(element('p','Noch keine Auswahlmöglichkeiten eingerichtet.','field-note'))}}else{input=document.createElement(kind==='textarea'?'textarea':'input');if(kind==='textarea')input.rows=3;else input.type=kind==='date'?'date':'text';if(kind==='decimal')input.inputMode='decimal';input.placeholder='Nicht erkannt';input.value=draft[key]??''}input.id='field-'+key;if(categories.includes(kind)&&!multi(kind))input.value=draft[key]||(kind==='types'?'unclassified':kind==='classification_domains'?'UNASSIGNED':'');input.oninput=()=>{clearProblem(input);const value=multi(kind)?Array.from(input.selectedOptions).map(o=>o.value):input.value.trim();draft[key]=value===''?null:(kind==='decimal'?value.replace(',','.'):value);if(key==='currency'&&draft[key])draft[key]=currencyCode(draft[key]);if(emptyValue(draft[key]))delete draft.evidence[key];dirty=JSON.stringify(draft)!==JSON.stringify(baseline);updateEvidence(key);updateActions()};if(multi(kind)){
 const box=element('div','','multi-box');
 box.append(input);field.append(box);
}else if(kind==='date'){
 input.lang='de';
 const box=element('div','','date-box'), display=element('span','');
 display.setAttribute('aria-hidden','true');
 const syncDate=()=>{display.textContent=input.value?input.value.split('-').reverse().join('.'):'TT.MM.JJJJ'};
 input.addEventListener('input',syncDate);
 input.addEventListener('blur',syncDate);
 syncDate();box.append(input,display);field.append(box);
}else field.append(input);
const primary=current.proposal_current?current.proposal.fields?.[key]:undefined;
if(!emptyValue(primary)&&JSON.stringify(primary)!==JSON.stringify(draft[key])){
 field.append(element('p',(current.proposal.joint_ocr?'Gemeinsamer Vorschlag: ':'Hauptvorschlag: ')+valueLabel(key,primary),'field-note'));
 const takePrimary=element('button','Hauptvorschlag übernehmen');takePrimary.type='button';
 takePrimary.onclick=()=>{draft[key]=structuredClone(primary);draft.evidence[key]=structuredClone(current.proposal.fields.evidence?.[key]||[]);dirty=JSON.stringify(draft)!==JSON.stringify(baseline);$('checked').checked=false;renderFields();};field.append(takePrimary);
}
for(const [name,check] of [['Paddle',current.proposal_current?current.proposal.ocr_field_check:null],['Docling',current.proposal.joint_ocr?null:current.docling_check]]){
 const alternative=check?.secondary?.fields?.[key];
 if(check?.secondary&&(check.differences?.includes(key)||JSON.stringify(alternative??null)!==JSON.stringify(draft[key]??null))){
  field.append(element('p',name+'-Gegenvorschlag: '+valueLabel(key,alternative),'field-note'));
  if(!emptyValue(alternative)){
   const take=element('button',name+'-Vorschlag übernehmen');take.type='button';
   take.onclick=()=>{draft[key]=structuredClone(alternative);draft.evidence[key]=structuredClone(check.secondary.fields.evidence?.[key]||[]);dirty=JSON.stringify(draft)!==JSON.stringify(baseline);$('checked').checked=false;renderFields();};field.append(take);
  }
 }
}
if(['correspondent','project','property','tags'].includes(key)){const add=element('button',labels[key]+' · Neu anlegen');add.type='button';add.className='new-correspondent-button';add.onclick=()=>openCorrespondent(key,kind);field.append(add)}if(key==='additional_expenses')field.append(element('p','Nur gesonderte Auslagen außerhalb von Netto und Steuer. Bereits im Netto enthaltene Kosten nicht erneut eintragen.','field-note'));if(key==='invoice_number')field.append(element('p','Nur eine als Rechnungsnummer bezeichnete Angabe übernehmen, keine Kunden- oder Abonnement-ID.','field-note'));root.append(field);updateEvidence(key)}updateActions()}
function updateEvidence(key){const ids=draft.evidence[key]||[];const missing=!emptyValue(draft[key])&&!ids.length;const b=$('evidence-'+key);if(b){b.textContent=missing?'Beleg fehlt':ids.length?`Belege (${ids.length})`:'Belege auswählen';b.classList.toggle('missing',missing)}}
function updateActions(){refreshResolutions();$('review-inputs').disabled=busy;const has=definitions.some(([k])=>!emptyValue(draft[k]));const processing=(current?.jobs||[]).some(j=>['extract','classify','classify:joint'].includes(j.stage)&&['pending','running','retry_wait'].includes(j.state));$('approve').disabled=busy||!$('checked').checked||!has||processing;for(const id of ['save-draft','save-draft-top'])$(id).disabled=busy||!current;$('reprocess').disabled=busy||!current||processing;$('docling-check').disabled=busy||!current||processing;$('joint-check').disabled=busy||!current||processing;$('fill-suggestions').disabled=busy||!current||processing;$('reject').disabled=busy;$('reset').disabled=busy;$('approve').textContent=dirty?'Korrigiert freigeben':'Freigeben'}
async function showPage(page){if(!current)return;const request=++pageRequest;const id=current.id;$('original-error').hidden=true;try{const r=await api('/documents/'+id+'/pages/'+page);const blob=await r.blob();if(request!==pageRequest||current?.id!==id)return;pageCount=Number(r.headers.get('X-PDF-Pages')||1);currentPage=page;if(imageURL)URL.revokeObjectURL(imageURL);imageURL=URL.createObjectURL(blob);$('original').src=imageURL;$('original').alt='Original-PDF, Seite '+page;$('page-number').value=page;$('page-number').max=pageCount;$('page-total').textContent='von '+pageCount;$('page-hint').textContent='Seite '+page;$('prev-page').disabled=page<=1;$('next-page').disabled=page>=pageCount;$('open-original').href=pdfURL+'#page='+page}catch(e){if(request===pageRequest){$('original-error').hidden=false;notice(e.message,true)}}}
function goPage(page){setDocumentView('pdf');showPage(page);$('evidence').close();$('original').scrollIntoView({behavior:'smooth',block:'center'})}
$('prev-page').onclick=()=>showPage(Math.max(1,currentPage-1));$('next-page').onclick=()=>showPage(Math.min(pageCount,currentPage+1));$('page-number').onchange=()=>showPage(Math.max(1,Math.min(pageCount,Number($('page-number').value)||1)));$('zoom').onchange=()=>{$('original').style.width=$('zoom').value+'%'};
function openEvidence(key){evidenceField=key;evidenceSelection=new Set(draft.evidence[key]||[]);$('evidence-dialog-title').textContent='Belege: '+labels[key];$('source-filter').value='';renderSources();$('evidence').showModal();$('source-list').scrollTop=0;$('evidence').scrollTop=0}
function renderSources(){const root=$('source-list');root.replaceChildren();const q=$('source-filter').value.toLocaleLowerCase();const matching=sources.filter(s=>!q||s.text.toLocaleLowerCase().includes(q));const assigned=new Set(draft.evidence[evidenceField]||[]);const ordered=[...matching.filter(s=>assigned.has(s.id)),...matching.filter(s=>!assigned.has(s.id))];let previousGroup=null;for(const source of ordered){const group=assigned.has(source.id)?'Zugeordnete Belege':'Weitere Textstellen';if(group!==previousGroup){root.append(element('h3',group,'source-group-heading'));previousGroup=group}const row=element('div',undefined,'source');const label=element('label');const check=document.createElement('input');check.type='checkbox';check.checked=evidenceSelection.has(source.id);check.onchange=()=>{if(check.checked)evidenceSelection.add(source.id);else evidenceSelection.delete(source.id)};label.append(check,element('strong','Seite '+source.page+' · '+(source.engine||'Docling')));const jump=element('button','Im Original ansehen');jump.type='button';jump.onclick=()=>{applyEvidence();goPage(source.page)};row.append(label,element('p',source.text,'source-text'),jump);root.append(row)}if(!root.children.length)root.append(element('p','Keine passenden Textstellen vorhanden.'))}
function applyEvidence(){draft.evidence[evidenceField]=Array.from(evidenceSelection);if(!evidenceSelection.size)delete draft.evidence[evidenceField];dirty=JSON.stringify(draft)!==JSON.stringify(baseline);updateEvidence(evidenceField);updateActions()}
$('source-filter').oninput=()=>{renderSources();$('source-list').scrollTop=0};$('close-evidence').onclick=()=>$('evidence').close();$('save-evidence').onclick=()=>{applyEvidence();$('evidence').close()};$('checked').onchange=updateActions;
$('reset').onclick=()=>{if(!canLeave())return;draft=structuredClone(baseline);restoreResolutions();$('reason').value=savedReason;dirty=false;$('checked').checked=false;renderFields()};
function currencyCode(value){
 const upper=value.trim().toUpperCase();
 return ({'€':'EUR',EURO:'EUR',EUROS:'EUR','US$':'USD'})[upper]||upper;
}
function reviewProblems(values){
 const problems=new Map();
 const money=['amount','net','tax','additional_expenses'];
 if(money.some(k=>!emptyValue(values[k]))&&!values.currency)
   problems.set('currency','Für Beträge eine Währung angeben, z. B. EUR.');
 if(values.currency&&!/^[A-Z]{3}$/.test(currencyCode(values.currency)))
   problems.set('currency','Dreistelligen Währungscode eingeben, z. B. EUR.');
 for(const [key,kind] of definitions){
   const value=values[key],input=$('field-'+key);
   if(kind==='date'&&(input?.validity?.badInput||(!emptyValue(value)&&!input?.value)))
     problems.set(key,'Ein vollständiges gültiges Datum eingeben.');
   if(emptyValue(value))continue;
   if(kind==='decimal'&&!Number.isFinite(Number(value)))problems.set(key,'Eine gültige Zahl eingeben.');
   if(!problems.has(key)&&!values.evidence?.[key]?.length)problems.set(key,'Für jedes ausgefüllte Feld einen Beleg auswählen.');
 }
 return problems;
}
function clearProblem(input){
 input.removeAttribute('aria-invalid');
 input.removeAttribute('aria-errormessage');
 $(input.id+'-error')?.remove();
}
function showProblems(problems){
 const messages=[];
 let first;
 for(const [key,reason] of problems){
   const input=$('field-'+key);
   if(!input)continue;
   clearProblem(input);
   const field=input.closest('.field');
   field.hidden=false;
   const message=element('p',reason,'review-error');
   message.id=input.id+'-error';
   field.append(message);
   input.setAttribute('aria-invalid','true');
   input.setAttribute('aria-errormessage',message.id);
   messages.push(labels[key]+': '+reason);
   first??=input;
 }
 if(first){
   notice(messages.join(' · '),true);
   first.focus({preventScroll:true});
   first.scrollIntoView({block:'center'});
 }
}
function serverProblem(error){
 const key=error.field;
 if(!definitions.some(([k])=>k===key))return null;
 const hints={
   inconsistent_amounts:'Gesamtbetrag muss Netto plus Steuer und zusätzliche Auslagen ergeben.',
   missing_currency:'Für Beträge eine Währung angeben.',
   missing_evidence:'Bitte einen passenden Beleg auswählen.',
   invalid_date:'Ein gültiges Datum eingeben.',
   invalid_choice:'Bitte einen gültigen Katalogeintrag auswählen.'
 };
 return new Map([[key,hints[error.code]||'Eingabe und zulässige Länge prüfen.']]);
}
async function submit(action){
 if(!current||busy)return;
 let problems;
 if(action!=='reject'){
   for(const input of $('review-inputs').querySelectorAll('[aria-invalid="true"]'))clearProblem(input);
   if(draft.currency)$('field-currency').value=draft.currency=currencyCode(draft.currency);
   const errors=reviewProblems(draft);
   if(errors.size){showProblems(errors);return}
 }
 const id=current.id;busy=true;updateActions();try{const body={revision:current.revision,generation:current.generation,action,reason:$('reason').value.trim()||(action==='reject'?'Im Browser abgelehnt':'Angaben und Belege am Original geprüft')};if(action==='correct')body.fields=draft;await api('/reviews/'+id,{method:'POST',body:JSON.stringify(body)});dirty=false;clearDocument();await loadList();notice(action==='reject'?'Dokument abgelehnt. Es wurde nicht gelöscht.':'Prüfung gespeichert. Du findest das Dokument unter „Freigegeben“.')}catch(e){problems=serverProblem(e);if(!problems)notice(e.message,true)}finally{busy=false;updateActions();if(problems)showProblems(problems)}}
$('review-form').noValidate=true;
$('review-form').onsubmit=e=>{e.preventDefault();if(!$('checked').checked)return;submit(dirty||!!current.draft||Object.keys(current.fields||{}).length>0||(current.proposal.conflicts||[]).length>0||(current.proposal.validation_issues||[]).length>0||!current.proposal_current||!current.proposal.fields||current.review_status!=='pending'?'correct':'accept')};
$('reject').onclick=()=>{if(confirm('Dieses Dokument ablehnen? Die Datei bleibt erhalten.'))submit('reject')};
$('refresh').onclick=async()=>{if(busy||!canLeave())return;dirty=false;const selected=current?.id;try{await loadList();if(selected){const row=documentRows.find(d=>d.id===selected);if(row)await selectDocument(row);else clearDocument()}}catch(e){notice(e.message,true)}};
$('filter').onchange=async()=>{if(busy)return;if(!canLeave()){$('filter').value=current?.review_status||'pending';return}clearDocument();try{await loadList()}catch(e){notice(e.message,true)}};
window.addEventListener('beforeunload',e=>{if(dirty||$('reason').value!==savedReason){e.preventDefault();e.returnValue=''}});
(async()=>{try{options=await(await api('/review-options')).json();await loadList();if(documentRows.length)await selectDocument(documentRows[0])}catch(e){notice(e.message,true)}})();

function setDocumentView(view){const isOCR=view==='ocr';$('pdf-view').hidden=isOCR;$('ocr-view').hidden=!isOCR;$('view-pdf').setAttribute('aria-pressed',String(!isOCR));$('view-ocr').setAttribute('aria-pressed',String(isOCR))}
$('view-pdf').onclick=()=>setDocumentView('pdf');
$('view-ocr').onclick=()=>setDocumentView('ocr');
function renderOCR(){
 setOCRMode(false);
 const root=$('ocr-text');root.replaceChildren();
 const active=sources.filter(source=>source.generation===current.generation&&(!$('ocr-engine').value||source.engine===$('ocr-engine').value));
 const pages=new Map();let characters=0;
 for(const source of active){if(!pages.has(source.page))pages.set(source.page,[]);pages.get(source.page).push(source);characters+=source.text.length}
 $('ocr-count').textContent=`${pages.size} Seiten mit Text · ${active.length} Textblöcke · ${characters.toLocaleString('de-DE')} Zeichen`;
 if(!active.length){root.append(element('p','Für die aktuelle Verarbeitung ist noch kein OCR-Text vorhanden.','viewer-note'));return}
 for(const [page,texts] of [...pages.entries()].sort((a,b)=>a[0]-b[0])){
  const section=element('section',undefined,'ocr-page');
  const heading=element('div',undefined,'ocr-page-heading');heading.append(element('h4','Seite '+page));
  const open=element('button','Originalseite ansehen');open.type='button';open.onclick=()=>{setDocumentView('pdf');showPage(page)};heading.append(open);
  section.append(heading);for(const source of texts){section.append(element('small',source.engine||'Docling','viewer-note'));section.append(renderOCRSource(source));}root.append(section);
 }
}

function renderOCRSource(source){
 const fallback=()=>element('pre',source.text,'ocr-content');
 const data=source.table;
 if(!data?.table_cells?.length||source.text.startsWith('Mehrseitige Tabelle;'))return fallback();
 const cells=data.table_cells;
 const occupied=new Set();let rows=0,cols=0;
 for(const c of cells){
  const v=[c.start_row_offset_idx,c.end_row_offset_idx,c.start_col_offset_idx,c.end_col_offset_idx];
  if(!v.every(Number.isInteger)||v[0]<0||v[2]<0||v[1]<=v[0]||v[3]<=v[2]||v[1]>10000||v[3]>200)return fallback();
  rows=Math.max(rows,v[1]);cols=Math.max(cols,v[3]);
  for(let r=v[0];r<v[1];r++)for(let k=v[2];k<v[3];k++){const key=r+':'+k;if(occupied.has(key))return fallback();occupied.add(key)}
 }
 const wrapper=element('div',undefined,'ocr-table-wrap'),table=element('table',undefined,'ocr-table');
 const starts=new Map(cells.map(c=>[c.start_row_offset_idx+':'+c.start_col_offset_idx,c]));
 for(let r=0;r<rows;r++){
  const row=element('tr');
  for(let col=0;col<cols;col++){
   const cell=starts.get(r+':'+col);
   if(cell){const td=element(cell.column_header?'th':'td',cell.text||'');td.rowSpan=cell.end_row_offset_idx-r;td.colSpan=cell.end_col_offset_idx-col;row.append(td)}
   else if(!occupied.has(r+':'+col))row.append(element('td',''));
  }table.append(row);
 }
 wrapper.append(table);const raw=element('details');raw.append(element('summary','Unveränderten Rohtext anzeigen'),fallback());wrapper.append(raw);return wrapper;
}

let markdownRequest=0;
function setOCRMode(markdown){
 markdownRequest++;$('markdown-preview').hidden=!markdown;$('ocr-source-view').hidden=markdown;
 $('ocr-source').setAttribute('aria-pressed',String(!markdown));$('ocr-markdown').setAttribute('aria-pressed',String(markdown));
 if(!markdown)$('markdown-preview').replaceChildren();
}
$('ocr-source').onclick=()=>setOCRMode(false);
$('ocr-markdown').onclick=async()=>{
 if(!current)return;setOCRMode(true);const request=markdownRequest,id=current.id,generation=current.generation;
 const panel=$('markdown-preview');panel.textContent='Markdown wird geladen …';
 try{const r=await api('/documents/'+id+'/markdown'+($('ocr-engine').value?'?engine='+encodeURIComponent($('ocr-engine').value):''));const data=await r.json();
 if(request!==markdownRequest||current?.id!==id)return;
 if(data.generation!==generation)throw Error('Dokument wurde neu verarbeitet. Bitte aktualisieren.');
 panel.innerHTML=data.html;
 }catch(e){if(request===markdownRequest)panel.textContent='Markdown-Vorschau nicht verfügbar. '+e.message}
};

let correspondentContext=null;
function chooseCorrespondent(id){
 if(!current||current.id!==correspondentContext.id||current.generation!==correspondentContext.generation)return;
 const key=correspondentContext.key;
 draft[key]=key==='tags'?[...new Set([...(draft[key]||[]),id])]:id;delete draft.evidence[key];dirty=JSON.stringify(draft)!==JSON.stringify(baseline);
 $('checked').checked=false;renderFields();$('new-correspondent').close();notice('Katalogeintrag ausgewählt. Bitte einen passenden Beleg zuordnen und anschließend freigeben.');
}
async function openCorrespondent(key,category){
 correspondentContext={id:current.id,generation:current.generation,key,category};
 $('catalogue-heading').textContent=labels[key]+' · Neu anlegen';
 $('correspondent-name').value=key==='correspondent'?(draft.sender_name||''):'';$('correspondent-aliases').value='';$('correspondent-message').textContent='';
 $('new-correspondent').showModal();
 try{options=await(await api('/review-options')).json();similarCorrespondents()}catch(e){$('correspondent-message').textContent=e.message}
}
function correspondentMatches(matches){
 const root=$('correspondent-similar');root.replaceChildren();
 if(matches.length)root.append(element('p','Vorhandene Einträge prüfen:'));
 for(const [id,item] of matches){const b=element('button','Vorhandenen Eintrag verwenden: '+(item.label||id));b.type='button';b.onclick=()=>{if(!$('correspondent-save').disabled)chooseCorrespondent(id)};root.append(b);const alias=element('button','Eingabe als Alias zu „'+(item.label||id)+'“ speichern');alias.type='button';alias.onclick=()=>saveCatalogue(id);root.append(alias)}
}
function similarCorrespondents(){
 const norm=s=>s.toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim();
 const queries=[$('correspondent-name').value,...$('correspondent-aliases').value.split('\n')].map(norm).filter(Boolean);
 correspondentMatches(Object.entries(options[correspondentContext.category]||{}).filter(([id,item])=>[id,item.label,...(item.aliases||[]),...(item.synonyms||[])].filter(Boolean).map(norm).some(name=>queries.some(q=>name===q||(q.length>=3&&(name.includes(q)||q.includes(name)))))).slice(0,8));
}
$('correspondent-name').oninput=similarCorrespondents;$('correspondent-aliases').oninput=similarCorrespondents;
$('correspondent-close').onclick=()=>{if(!$('correspondent-save').disabled)$('new-correspondent').close()};
$('new-correspondent').addEventListener('cancel',e=>{if($('correspondent-save').disabled)e.preventDefault()});
$('correspondent-form').onsubmit=e=>{e.preventDefault();saveCatalogue()};
async function saveCatalogue(existingId=null){
 if(!correspondentContext||$('correspondent-save').disabled)return;
 const button=$('correspondent-save');button.disabled=true;$('correspondent-close').disabled=true;
 try{
  const r=await fetch('/backend/v1/documents/'+correspondentContext.id+'/catalogue/'+correspondentContext.category,{method:'POST',headers:{'X-LDI-Review-Session':session,'Content-Type':'application/json'},body:JSON.stringify({generation:correspondentContext.generation,existing_id:existingId,label:$('correspondent-name').value.trim(),aliases:$('correspondent-aliases').value.split('\n').map(s=>s.trim()).filter(Boolean)})});
  const result=await r.json();
  if(r.status===409&&result.detail?.code==='correspondent_exists'){
   for(const item of result.detail.matches)options[correspondentContext.category][item.id]=item;
   correspondentMatches(result.detail.matches.map(item=>[item.id,item]));$('correspondent-message').textContent='Name oder Alias ist bereits vergeben. Bitte den vorhandenen Eintrag auswählen oder die Eingabe ändern.';return;
  }
  if(!r.ok)throw Error(typeof result.detail==='string'?result.detail:(errorMessages[result.error]||'Eintrag konnte nicht gespeichert werden. Bitte Sitzung und Dokumentstatus prüfen.'));
  options[correspondentContext.category]=options[correspondentContext.category]||{};options[correspondentContext.category][result.id]=result.entry;
  chooseCorrespondent(result.id);
 }catch(error){$('correspondent-message').textContent=error.message}finally{button.disabled=false;$('correspondent-close').disabled=false}
};

// Ohne aktive Anbindung steht der Status nur in der Administration.
function paperlessActive(){return Boolean(current?.paperless&&current.paperless.state!=='disabled')}
function renderPaperless(){
 const root=$('paperless-status');root.replaceChildren();const sync=current.paperless;
 $('paperless-note').hidden=!paperlessActive();
 if(!paperlessActive())return;
 const names={waiting_review:'Metadatenübertragung wartet auf deine Freigabe',rejected:'Abgelehnt · keine Metadatenübertragung',waiting_archive:'Freigegeben · wartet auf Archivierung',pending:'Metadatenübertragung ausstehend',synced:'Metadaten synchronisiert',conflict:'Konflikt · Angaben wurden auch in Paperless geändert',error:'Übertragung benötigt Prüfung in der Administration'};
 root.append(element('span','Paperless · '+(sync.error?.includes('paperless_permission_denied')?'Übertragung blockiert · dem LDI-Konto fehlen Paperless-Berechtigungen':(names[sync.state]||sync.state))));
 if(sync.state==='synced'&&sync.fields.length){const names={title:'Titel',correspondent:'Korrespondent',document_type:'Dokumenttyp',created:'Dokumentdatum',tags:'Schlagwörter',custom_fields:'LDI-Zusatzfelder'};root.append(element('small','Übertragen: '+sync.fields.map(k=>names[k]||k).join(', ')))}
 if(sync.url){const link=element('a','In Paperless öffnen ↗');link.href=sync.url;link.target='_blank';link.rel='noreferrer';root.append(link)}
}

// Nur lokale Darstellungspräferenzen; keine Dokumentdaten speichern.
(()=>{
 const workspace=document.getElementById('workspace'), sidebar=document.getElementById('document-sidebar');
 const toggle=document.getElementById('sidebar-toggle'), handle=document.getElementById('sidebar-resizer');
 let width=260, collapsed=false;
 try{const saved=JSON.parse(localStorage.getItem('ldi-review-sidebar')||'{}');if(Number.isFinite(saved.width))width=Math.max(200,Math.min(520,saved.width));collapsed=saved.collapsed===true}catch{}
 const save=()=>{try{localStorage.setItem('ldi-review-sidebar',JSON.stringify({width,collapsed}))}catch{}};
 function render(){workspace.style.setProperty('--sidebar-width',width+'px');workspace.classList.toggle('sidebar-collapsed',collapsed);sidebar.hidden=collapsed;handle.hidden=collapsed;toggle.setAttribute('aria-expanded',String(!collapsed));toggle.textContent=collapsed?'Dokumentliste einblenden':'Dokumentliste ausblenden';handle.setAttribute('aria-valuenow',String(Math.round(width)))}
 function resize(value){width=Math.max(200,Math.min(520,value));render();save()}
 toggle.addEventListener('click',()=>{collapsed=!collapsed;render();save()});
 let drag=null;
 handle.addEventListener('pointerdown',e=>{if(e.button!==0)return;drag={x:e.clientX,width};handle.setPointerCapture(e.pointerId);document.body.classList.add('sidebar-dragging');e.preventDefault()});
 handle.addEventListener('pointermove',e=>{if(drag)resize(drag.width+e.clientX-drag.x)});
 const stop=()=>{drag=null;document.body.classList.remove('sidebar-dragging')};
 handle.addEventListener('pointerup',stop);handle.addEventListener('pointercancel',stop);handle.addEventListener('lostpointercapture',stop);
 handle.addEventListener('keydown',e=>{const value={ArrowLeft:width-20,ArrowRight:width+20,Home:200,End:520}[e.key];if(value!==undefined){e.preventDefault();resize(value)}});
 handle.addEventListener('dblclick',()=>resize(260));render();
})();

$('ocr-engine').onchange=()=>{const markdown=!$('markdown-preview').hidden;renderOCR();if(markdown)$('ocr-markdown').click();};
$('docling-check').onclick=async()=>{
 if(!current||busy)return;
 const id=current.id,generation=current.generation;
 $('docling-check').disabled=true;
 try{const r=await api('/documents/'+id+'/ocr/docling',{method:'POST',body:JSON.stringify({generation})});const data=await r.json();if(current?.id!==id||current.generation!==generation)return;pollProcessing();notice(data.state==='succeeded'?'Docling-Belege sind vorhanden. Bitte aktualisieren.':'Docling-Nachprüfung beauftragt. Nach Abschluss aktualisieren; ungespeicherte Eingaben vorher sichern.');}
 catch(e){notice(e.message,true)}finally{$('docling-check').disabled=false}
};

async function persistDraft(){
 const resolved=Object.keys(current.resolutions||{}).filter(k=>isResolved(current,draft,sources,k));
 const fields=structuredClone(draft),reason=$('reason').value;
 const data=await(await api('/reviews/'+current.id+'/draft',{method:'PUT',body:JSON.stringify({revision:current.revision,generation:current.generation,fields,reason,resolved})})).json();
 current.revision=data.revision;current.review_status='pending';current.draft={fields,reason,resolved:data.resolved||[]};restoreResolutions();
 baseline=fields;savedReason=reason;dirty=JSON.stringify(draft)!==JSON.stringify(baseline);
 $('checked').checked=false;$('review-state').textContent=statusLabels.pending;
 $('draft-status').textContent='Zwischenstand gespeichert · noch nicht freigegeben.';
}
async function saveDraft(){
 if(!current||busy)return;busy=true;updateActions();
 try{await persistDraft();$('filter').value='pending';await loadList();notice('Zwischenstand gespeichert. Es wurde nichts freigegeben'+(paperlessActive()?' oder an Paperless übertragen.':'.'));}
 catch(e){notice(e.message,true)}finally{busy=false;updateActions()}
}
$('save-draft').onclick=saveDraft;$('save-draft-top').onclick=saveDraft;
$('reprocess').onclick=async()=>{
 if(!current||busy)return;busy=true;updateActions();const id=current.id;
 try{
  if(dirty||$('reason').value!==savedReason)await persistDraft();
  await api('/reviews/'+id+'/reprocess',{method:'POST',body:JSON.stringify({generation:current.generation,revision:current.revision})});
  dirty=false;$('filter').value='pending';await loadList();busy=false;
  await selectDocument(documentRows.find(d=>d.id===id)||{id,label:$('doc-title').textContent});
  notice('Erneute Verarbeitung mit der aktuellen Pipeline gestartet. Zwischenstand und bestätigte Werte bleiben erhalten. Nach Abschluss aktualisieren.');
 }catch(e){notice(e.message,true)}finally{busy=false;updateActions()}
};


// Status lesen, niemals Formularwerte oder Belege im Hintergrund ersetzen.
let processingPollBusy=false;
function processingJobs(data){return (data?.jobs||[]).filter(j=>['extract','classify','classify:joint','ocr:docling'].includes(j.stage));}
function processingSignature(data){return JSON.stringify([data?.generation,data?.revision,processingJobs(data).map(j=>[j.id,j.stage,j.state]).sort()]);}
function renderProcessing(data,changed){
 const target=$('processing-status'),button=$('load-results');button.hidden=true;
 if(!data){target.textContent='Wähle ein Dokument, um den Verarbeitungsstand zu sehen.';return;}
 const jobs=processingJobs(data),active=jobs.filter(j=>['pending','running','retry_wait'].includes(j.state));
 const names={extract:'Texterkennung',classify:'Feldauswertung','classify:joint':'Gemeinsame OCR-Auswertung','ocr:docling':'Docling-Nachprüfung'};
 const states={pending:'wartet',running:'läuft',retry_wait:'wartet auf Wiederholung'};
 if(active.length){target.textContent=active.map(j=>(names[j.stage]||j.stage)+': '+states[j.state]).join(' · ')+'. Status wird alle 5 Sekunden geprüft. Noch nicht neu laden.';return;}
 const failed=jobs.filter(j=>['failed','needs_review'].includes(j.state));
 if(failed.length){target.textContent=failed.map(j=>(names[j.stage]||j.stage)+': Prüfung nötig').join(' · ')+'. Verarbeitung beendet; Details nach Aktualisierung prüfen.';button.hidden=!changed;return;}
 if(changed){target.textContent='Verarbeitung abgeschlossen. Neue Ergebnisse sind verfügbar. Ungespeicherte Angaben vorher zwischenspeichern.';button.hidden=false;}
 else target.textContent=jobs.length?'Verarbeitung abgeschlossen · angezeigte Ergebnisse sind geladen.':'Noch keine Erkennung beauftragt.';
}
async function pollProcessing(){
 if(processingPollBusy||busy||!current||document.visibilityState==='hidden')return;
 const id=current.id,version=loadVersion;processingPollBusy=true;
 try{
  const latest=await(await api('/reviews/'+id)).json();
  if(current?.id!==id||version!==loadVersion)return;
  renderProcessing(latest,processingSignature(latest)!==processingSignature(current));
 }catch(error){if(current?.id===id&&version===loadVersion)$('processing-status').textContent='Status konnte nicht geprüft werden. Erneuter Versuch in 5 Sekunden; bei Bedarf Aktualisieren verwenden.';}
 finally{processingPollBusy=false;}
}
$('load-results').onclick=()=>{if(!busy)$('refresh').click();};
setInterval(pollProcessing,5000);

// Nur explizit angeforderte Ergänzungen; vorhandene abweichende Werte bleiben erhalten.
function visibleIssues(proposal){
 const unique=new Map();
 for(const issue of proposal.validation_issues||[]){
  if(issue.code==='unsupported_claim'&&['tax','additional_expenses'].includes(issue.field)&&emptyValue(proposal.fields?.[issue.field]))continue;
  if(issue.code==='unsupported_claim'&&proposal.fields?.evidence?.[issue.field]?.length)continue;
  if(!unique.has(issue.field)||issue.code==='inconsistent_amounts')unique.set(issue.field,issue);
 }
 return [...unique.values()];
}
function numericDifference(key,value,diff){
 const raw=String(value??'').trim();
 if(!raw)return false;
 const tokens=[...(diff.apple_only||[]),...(diff.paddle_only||[])];
 if(key.endsWith('_date')||['contract_start','contract_end'].includes(key)){
   return tokens.some(t=>{
     const m=String(t).match(/^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$/);
     return raw===(m?m[3]+'-'+m[2].padStart(2,'0')+'-'+m[1].padStart(2,'0'):t);
   });
 }
 if(['amount','net','tax','additional_expenses'].includes(key))
   return tokens.some(t=>/^\d+(?:\.\d+)?$/.test(t)&&Number(t)===Math.abs(Number(raw)));
 return key.endsWith('_number')&&tokens.includes(raw);
}
function suggestedAdditions(proposal, values, availableSources, generation){
 const ids=new Set(availableSources.filter(s=>s.generation===generation).map(s=>s.id));
 const blocked=new Set([...(proposal.conflicts||[]),...visibleIssues(proposal).map(i=>i.field)]);
 const changes={};
 for(const [key,value] of Object.entries(proposal.fields||{})){
  if(key==='evidence'||key==='domain'||emptyValue(value)||blocked.has(key))continue;
  const evidence=proposal.fields.evidence?.[key]||[];
  if(!evidence.length||!evidence.every(id=>ids.has(id)))continue;
  let same=JSON.stringify(value)===JSON.stringify(values[key]);
  if(['amount','net','tax','additional_expenses'].includes(key)&&!emptyValue(values[key]))
   same=Number.isFinite(Number(value))&&Number(value)===Number(String(values[key]).replace(',','.'));
  if(emptyValue(values[key])||(same&&!(values.evidence?.[key]||[]).length))changes[key]={value,evidence};
 }
 return changes;
}
$('fill-suggestions').onclick=()=>{
 if(!current||busy||!current.proposal_current)return;
 const additions=suggestedAdditions(current.proposal,draft,sources,current.generation);
 for(const [key,item] of Object.entries(additions)){
  if(emptyValue(draft[key]))draft[key]=structuredClone(item.value);
  draft.evidence[key]=structuredClone(item.evidence);
 }
 dirty=JSON.stringify(draft)!==JSON.stringify(baseline);$('checked').checked=false;renderFields();
 notice(Object.keys(additions).length+' Angaben bzw. Belegzuordnungen ergänzt. Bestehende abweichende Werte bleiben erhalten. Bitte prüfen und zwischenspeichern.');
};
$('joint-check').onclick=async()=>{
 if(!current||busy)return;busy=true;updateActions();
 try{
  if(dirty||$('reason').value!==savedReason)await persistDraft();
  await api('/documents/'+current.id+'/ocr/joint',{method:'POST',body:JSON.stringify({generation:current.generation})});
  notice('Gemeinsame Auswertung beauftragt. Vorhandene OCR-Texte werden verwendet; dein Zwischenstand bleibt erhalten.');
  const job=(current.jobs||[]).find(j=>j.stage==='classify:joint');
  if(job)job.state='pending';else current.jobs.push({id:'requested-joint',stage:'classify:joint',state:'pending'});
  renderProcessing(current,false);
 }catch(e){notice(e.message,true)}finally{busy=false;updateActions()}
};
