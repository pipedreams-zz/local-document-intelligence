'use strict';
const $=id=>document.getElementById(id);
const fragment=new URLSearchParams(location.hash.slice(1));
let token=fragment.get('session')||sessionStorage.getItem('ldi-admin-session');
if(fragment.has('session')){sessionStorage.setItem('ldi-admin-session',token);history.replaceState(null,'',location.pathname)}
let data=null,busy=false,loading=false,documentPage=0;
const documentPageSize=50;
const labels={pending:'Wartet',running:'Läuft',retry_wait:'Wartet auf Wiederholung',succeeded:'Abgeschlossen',failed:'Fehlgeschlagen',needs_review:'Prüfung nötig',superseded:'Ersetzt',extract:'Texterkennung',classify:'KI-Auswertung',archive:'Archivierung',approved:'Freigegeben',rejected:'Abgelehnt'};
const errors={context_budget:'Text überschreitet das Kontextbudget.',invalid_model_output:'Modell lieferte keine gültige Antwort.',classification_deadline:'Zeitlimit der KI-Auswertung erreicht.',docling_failed:'Texterkennung fehlgeschlagen.',embedding_passages_too_long:'Einzelne Abschnitte sind zu lang für den Embedding-Server und nur über die Wortsuche auffindbar. Nach Vergrößern des Serverkontexts wiederholen.',EmbeddingUnavailable:'Embedding-Server nicht erreichbar.',EmbeddingUnauthorized:'Embedding-Server verweigert den Zugang. Token prüfen.',EmbeddingRejected:'Embedding-Server lehnt die Anfrage ab. Modell-ID und Dienst prüfen.',outcome_unknown:'Uploadausgang unklar. Abgleich erforderlich; kein blinder Neu-Upload.',worker_stop_timeout:'Worker hat noch nicht beendet. Kein zweiter Worker wurde gestartet.',worker_restart_failed:'Neustart fehlgeschlagen. Worker-Protokoll prüfen.'};
function node(tag,text){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n}
function notice(text,error=false){$('notice').textContent=text;$('notice').classList.toggle('error',error)}
async function api(path,method='GET'){const r=await fetch('/backend/v1'+path,{method,headers:{'X-LDI-Review-Session':token||''}});if(!r.ok){if(r.status===401){location.assign('/login');$('main').hidden=true;throw Error('Privaten Admin-Sitzungslink aus dem Terminal öffnen.')}throw Error(r.status===409?'Zustand hat sich geändert. Bitte aktualisieren.':'Aktion fehlgeschlagen ('+r.status+').')}return r.json()}
async function action(path,message){if(busy||!confirm(message))return;busy=true;render();try{await api(path,'POST');notice('Aktion angenommen.');await load()}catch(e){notice(e.message,true)}finally{busy=false;render()}}
async function load(){if(loading)return;loading=true;try{data=await api('/admin/status');$('main').hidden=false;render()}catch(e){notice(e.message,true)}finally{loading=false}}
function render(){if(!data)return;$('processing').textContent=data.paused?'Pausiert':'Aktiv';$('pause').textContent=data.paused?'Fortsetzen':'Pausieren';$('pause').disabled=busy;const w=data.worker;$('worker').textContent=({running:'Läuft',stopped:'Gestoppt',restarting:'Neustart läuft – aktuelle Arbeit abschließen',unmanaged:'Extern verwaltet · Status nicht überwacht'})[w.state]||w.state;$('worker-note').textContent=w.error?(errors[w.error]||w.error):w.state==='unmanaged'?'Neustart erfordert Start der Admin-Seite mit --manage-worker. Externen LDI-Worker vorher beenden.':'Dieser Worker wird von der Admin-Seite verwaltet. Beim Beenden des Admin-Dienstes wird auch der Worker geordnet beendet.';$('restart').disabled=busy||['unmanaged','restarting'].includes(w.state);const jobs=data.documents.flatMap(d=>d.jobs);$('queue').textContent=`${jobs.filter(j=>['pending','retry_wait'].includes(j.state)).length} wartend · ${jobs.filter(j=>j.state==='running').length} laufend · ${jobs.filter(j=>['failed','needs_review'].includes(j.state)).length} mit Prüfbedarf`;
renderPaperless();renderDocuments()}
function renderPaperless(){
 let card=$('paperless-card');
 if(!card){card=node('article');card.id='paperless-card';document.querySelector('.cards').append(card)}
 const active=data.paperless.enabled;
 const note=node('p',active?'Freigegebene Angaben überträgt der Worker. Übertragungen stehen unten in der Dokumentliste. Die Verbindung wird hier nicht geprüft.':'LDI arbeitet ohne Archivanbindung. Freigaben bleiben in LDI.');note.className='note';
 card.replaceChildren(node('h2','Paperless'),node('p',active?'Angebunden: '+data.paperless.base:'Nicht angebunden'),note);
}
function localDay(timestamp){if(!timestamp)return '';const d=new Date(timestamp*1000);return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`}
function documentDay(d){return $('date-basis').value==='created'?localDay(d.created):(d.document_date||'').slice(0,10)}
function retryableJobs(documents){
 return documents.flatMap(d=>d.jobs.filter(j=>
   ['failed','needs_review'].includes(j.state)&&
   (['extract','classify','classify:joint','ocr:docling'].includes(j.stage)||j.stage.startsWith('embed:'))&&
   !/reconcile|unknown_outcome|outbox|configuration_changed/.test(j.error||'')));
}
async function retryFiltered(jobs){
 if(busy||!jobs.length||!confirm(jobs.length+' lokale Aufträge aus allen gefilterten Seiten erneut starten? Archiv und Übertragung bleiben unverändert.'))return;
 busy=true;render();
 let done=0;
 try{
   for(const job of jobs){
     try{await api('/jobs/'+job.id+'/retry','POST');done++}
     catch{break}
   }
   await load();
   notice(done+' von '+jobs.length+' Aufträgen angenommen.'+(done<jobs.length?' Unterbrochen. Status vor dem nächsten Versuch prüfen.':''),done<jobs.length);
 }finally{busy=false;render()}
}
function renderDocuments(){
 const root=$('documents');root.replaceChildren();
 const query=$('document-search').value.trim().toLocaleLowerCase('de-DE'),filter=$('filter').value,from=$('date-from').value,to=$('date-to').value;
 const invalid=from&&to&&from>to;
 const documents=data.documents.filter(d=>{const day=documentDay(d);return !invalid&&(!query||`${d.label} ${d.id}`.toLocaleLowerCase('de-DE').includes(query))&&(!from||(day&&day>=from))&&(!to||(day&&day<=to))&&(filter!=='errors'||d.jobs.some(j=>['failed','needs_review'].includes(j.state)))&&(filter!=='active'||d.jobs.some(j=>['pending','running','retry_wait'].includes(j.state)))&&(!['approved','pending'].includes(filter)||d.review_status===filter)});
 const jobs=retryableJobs(documents);
 let retryAll=$('retry-filtered');
 if(!retryAll){retryAll=node('button');retryAll.type='button';retryAll.id='retry-filtered';$('document-count').after(retryAll)}
 retryAll.hidden=!jobs.length;retryAll.disabled=busy;
 retryAll.textContent='Fehlgeschlagene lokale Aufträge wiederholen ('+jobs.length+')';
 retryAll.onclick=()=>retryFiltered(jobs);
 const pages=Math.max(1,Math.ceil(documents.length/documentPageSize));documentPage=Math.min(documentPage,pages-1);
 $('document-count').textContent=invalid?'„Von“ muss vor oder auf „Bis“ liegen.':`${documents.length} von ${data.documents.length} Dokumenten · neueste Erfassung zuerst`;
 $('document-page').textContent=`Seite ${documentPage+1} von ${pages}`;$('documents-prev').disabled=documentPage===0;$('documents-next').disabled=documentPage>=pages-1;
 const table=node('table');table.className='document-table';const caption=node('caption','Dokumente und aktuelle Verarbeitungsaufträge');caption.className='visually-hidden';table.append(caption);
 const head=node('thead'),hr=node('tr');for(const label of ['Dokument','Datum','Prüfung','OCR','KI','Archiv','Übertragung','Aktionen']){const th=node('th',label);th.scope='col';hr.append(th)}head.append(hr);table.append(head);const body=node('tbody');
 for(const d of documents.slice(documentPage*documentPageSize,(documentPage+1)*documentPageSize)){
  const row=node('tr'),name=node('td');const title=node('span',d.label);title.className='document-name';title.title=`${d.label} · ${d.id} · Verarbeitung ${d.generation}`;name.append(title);row.append(name);
  const date=node('td');const day=documentDay(d);date.textContent=day?day.split('-').reverse().join('.'):'—';date.title=$('date-basis').selectedOptions[0].textContent;row.append(date);
  row.append(node('td',d.review_status==='pending'?'Ungeprüft':labels[d.review_status]||d.review_status));
  for(const stage of ['extract','classify','archive','sync']){const td=node('td'),matches=d.jobs.filter(j=>stage==='sync'?j.stage.startsWith('sync:'):j.stage===stage);const job=matches.at(-1);if(job){const status=node('span',job.state==='succeeded'?'✓':labels[job.state]||job.state);status.className='stage-state state-'+job.state;status.title=(labels[job.state]||job.state)+(job.error?' · '+(job.hint||errors[job.error]||'Auftrag prüfen'):'');status.setAttribute('aria-label',status.title);td.append(status)}else{td.textContent='—';td.title='Kein Auftrag in dieser Verarbeitung'}row.append(td)}
  const actions=node('td');actions.className='document-actions';const b=node('button','Neu erkennen');b.disabled=busy||d.jobs.some(j=>['pending','running','retry_wait'].includes(j.state));b.onclick=()=>action('/documents/'+d.id+'/reindex','„'+d.label+'“ erneut erkennen? OCR und KI-Auswertung werden neu ausgeführt.');actions.append(b);
  const failed=d.jobs.filter(j=>['failed','needs_review','retry_wait'].includes(j.state));if(failed.length){const details=node('details'),summary=node('summary',`Fehler (${failed.length})`);details.append(summary);for(const j of failed){details.append(node('p',(labels[j.stage]||(j.stage.startsWith('embed:')?'Suchindex':j.stage))+': '+('Versuche: '+j.attempts+' · '+(j.hint||labels[j.state]))));if(j.state==='retry_wait')continue;const retry=node('button','Auftrag wiederholen');retry.disabled=busy;retry.onclick=()=>action('/jobs/'+j.id+'/retry','Diesen fehlgeschlagenen Auftrag erneut versuchen?');details.append(retry)}actions.append(details)}row.append(actions);body.append(row)
 }
 if(!documents.length){const row=node('tr'),cell=node('td',invalid?'Zeitraum korrigieren.':'Keine passenden Dokumente.');cell.colSpan=8;row.append(cell);body.append(row)}table.append(body);root.append(table)
}
for(const id of ['document-search','date-from','date-to'])$(id).oninput=()=>{documentPage=0;render()};
for(const id of ['filter','date-basis'])$(id).onchange=()=>{documentPage=0;render()};
$('filters-reset').onclick=()=>{for(const id of ['document-search','date-from','date-to'])$(id).value='';$('filter').value='all';$('date-basis').value='created';documentPage=0;render()};
$('documents-prev').onclick=()=>{documentPage=Math.max(0,documentPage-1);render()};$('documents-next').onclick=()=>{documentPage++;render()};
$('refresh').onclick=load;$('pause').onclick=()=>action('/control/'+(data.paused?'resume':'pause'),data.paused?'Verarbeitung fortsetzen?':'Neue Aufträge und Inbox-Scans pausieren?');$('restart').onclick=()=>action('/admin/worker/restart','Verwalteten LDI-Worker geordnet neu starten? Laufende Arbeit darf abschließen.');load();setInterval(()=>{if(!document.hidden&&!busy)load()},5000);

errors.docling_models_missing='Docling-Modelle fehlen. Siehe Administration, OCR-Pipeline.';
errors.docling_models_not_configured='Kein Ordner für Docling-Modelle konfiguriert.';
let ocrProfiles=[];
function showMissingModels(models){
 const missing=models.required&&!models.ready,status=$('ocr-profile-status');
 status.classList.toggle('error',missing);
 status.textContent=missing?'Die Docling-Modelle fehlen. Ohne sie wird kein Dokument erkannt. In der Containerkonsole „ldi docling-models“ ausführen: Der Befehl nennt Quelle und Größe und lädt erst nach Zustimmung. Danach „Verfügbarkeit prüfen“.':'';
}
async function loadOCRProfiles(){
 try{
  const result=await api('/admin/ocr-profiles');ocrProfiles=result.profiles;showMissingModels(result.docling_models);
  const select=$('ocr-profile');select.replaceChildren();
  const configured=node('option','Bisherige Konfiguration ('+result.current_mode+')');configured.value='';configured.disabled=true;select.append(configured);
  for(const profile of ocrProfiles){const option=node('option',profile.label+(profile.experimental?' · experimentell':'')+(!profile.available?' · nicht eingerichtet':''));option.value=profile.id;option.disabled=!profile.available;select.append(option)}
  select.value=result.selected||'';updateOCRProfile();
 }catch(e){$('ocr-profile-status').textContent=e.message}
}
function updateOCRProfile(){
 const profile=ocrProfiles.find(p=>p.id===$('ocr-profile').value);
 $('ocr-profile-note').textContent=profile?.message||'Der bisherige Standard bleibt aktiv, bis du ausdrücklich ein Profil speicherst.';
 $('ocr-profile-save').disabled=!profile?.available||busy;
}
$('ocr-profile').onchange=updateOCRProfile;
$('ocr-profile-refresh').onclick=loadOCRProfiles;
$('ocr-profile-save').onclick=async()=>{
 if(busy)return;
 busy=true;updateOCRProfile();
 try{
  const response=await fetch('/backend/v1/admin/ocr-default',{method:'POST',headers:{'Content-Type':'application/json','X-LDI-Review-Session':token||''},body:JSON.stringify({profile:$('ocr-profile').value})});
  if(!response.ok){const result=await response.json();throw Error(typeof result.detail==='string'?result.detail:'OCR-Standard konnte nicht gespeichert werden.')}
  $('ocr-profile-status').textContent='OCR-Standard gespeichert. Verarbeitung fortsetzen; bestehende Dokumente bei Bedarf gezielt neu erkennen.';
 }catch(e){$('ocr-profile-status').textContent=e.message}
 finally{busy=false;updateOCRProfile()}
};
loadOCRProfiles();

function releaseLink(item){
 const link=node('a',item.tag+' ↗');
 link.href=item.url;
 link.target='_blank';
 link.rel='noopener noreferrer';
 return link;
}

function renderUpdates(state){
 const date=value=>value?new Date(value).toLocaleString('de-DE'):'noch nie';
 $('updates-enabled').checked=state.enabled;
 $('updates-status').textContent=(state.enabled?'':'Externe Prüfung aus. ')+
  'Letzte Prüfung · '+date(state.checked)+' · Zuletzt vollständig erfolgreich · '+date(state.successful);
 const rows=$('update-rows'),notes=$('update-notes');
 rows.replaceChildren();
 notes.replaceChildren();
 for(const entry of state.rows){
  const row=node('tr');
  row.append(node('td',entry.runtime),node('td',entry.name.replace(/^Mac · /,'')),node('td',entry.installed||'Unbekannt'));
  for(const key of ['stable','preview']){
   const cell=node('td'),item=entry.channels[key];
   if(item)cell.append(releaseLink(item));else cell.textContent='—';
   row.append(cell);
   if(!entry.updates.includes(key))continue;
   const details=node('details');
   details.append(node('summary',entry.name+' · '+item.tag+(key==='preview'?' · Vorabversion':'')));
   let found=false;
   for(const [group,title] of [['migration','Kompatibilität und Migration'],['features','Neue Funktionen'],['fixes','Fehlerbehebungen']]){
    if(!item.notes[group].length)continue;
    found=true;
    const list=node('ul');
    for(const text of item.notes[group])list.append(node('li',text));
    details.append(node('h3',title),list);
   }
   if(!found)details.append(node('p','Keine zugeordneten Hinweise verfügbar.'));
   details.append('Vollständige Release-Hinweise · ',releaseLink(item));
   notes.append(details);
  }
  row.append(node('td',entry.status));
  rows.append(row);
 }
}

async function updateRequest(action){
 const toggle=$('updates-enabled'),button=$('updates-check');
 toggle.disabled=button.disabled=true;
 if(action==='check')$('updates-status').textContent='Versionsquellen werden geprüft …';
 try{
  const state=await api('/admin/updates'+(action?'/'+action:''),action?'POST':'GET');
  renderUpdates(state);
  button.disabled=!state.enabled;
 }catch(error){
  if(action==='enable'||action==='disable')toggle.checked=!toggle.checked;
  $('updates-status').textContent='Versionsprüfung fehlgeschlagen. '+error.message;
  button.disabled=!toggle.checked;
 }finally{toggle.disabled=false}
}
$('updates-enabled').onchange=event=>updateRequest(event.target.checked?'enable':'disable');
$('updates-check').onclick=()=>updateRequest('check');
updateRequest();
