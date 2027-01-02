// Inbox-Status und PDF-Upload in der Administration.
(()=>{
const el=id=>document.getElementById(id);
const session=()=>sessionStorage.getItem('ldi-admin-session')||'';
const reasons={
 unsupported_format:'Nur PDF-Dateien werden übernommen.',
 size_limit:'Die Datei ist zu groß.',
 invalid_encrypted_or_page_limit:'Die PDF ist beschädigt, mit einem Passwort geschützt oder hat zu viele Seiten.',
 domain_conflict:'Das Dokument ist bereits in einem anderen Bereich vorhanden.',
 path_not_allowed:'Verknüpfungen werden nicht übernommen.',
 not_regular_file:'Das ist keine gewöhnliche Datei.',
 permission_denied:'Die Rechte fehlen. Ordner und Datei müssen für UID 1000 les- und schreibbar sein.',
 disk_budget:'Auf dem Datenträger ist zu wenig Platz frei.',
 source_changed:'Die Datei wurde während der Übernahme geändert. Neuer Versuch folgt.',
 original_corrupt:'Das gespeicherte Original ist beschädigt. Datenträger und Sicherung prüfen.',
 read_failed:'Die Datei ließ sich nicht lesen oder verschieben. Neuer Versuch folgt.'
};
const reason=row=>(row.state==='move_failed'?'Übernommen, aber nicht nach „ingested“ verschoben. ':'')+(reasons[row.reason]||reasons[row.state]||'Abgewiesen.');
function node(tag,text){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n}
let loading=false,uploading=false;
async function load(){
 if(loading)return;loading=true;
 try{
  const r=await fetch('/backend/v1/admin/inbox',{headers:{'X-LDI-Review-Session':session()}});
  if(!r.ok)throw Error();
  const d=await r.json();
  el('inbox-path').textContent=d.source?`${d.source} (im Container ${d.path})`:`${d.path} (im Container)`;
  const access=d.readable&&d.writable?'lesbar und beschreibbar':d.readable?'nur lesbar: Dateien lassen sich nicht nach „ingested“ verschieben':'nicht lesbar';
  el('inbox-access').textContent=access;
  el('inbox-access').classList.toggle('error',!(d.readable&&d.writable));
  el('inbox-last').textContent=(d.last?new Date(d.last.time*1000).toLocaleString('de-DE'):'noch keiner')+(d.last?.error?': '+(reasons[d.last.error]||d.last.error):'');
  el('inbox-last').classList.toggle('error',Boolean(d.last?.error));
  el('inbox-paused').hidden=!d.paused;
  const list=el('inbox-rejected');list.replaceChildren();
  for(const row of d.rejected){const item=node('li');item.append(node('strong',row.name),node('span',' · '+new Date(row.time*1000).toLocaleString('de-DE')+' · '+reason(row)));list.append(item)}
  if(d.rejected_total>d.rejected.length)list.append(node('li',`${d.rejected_total-d.rejected.length} weitere`));
  el('inbox-rejected-box').hidden=!d.rejected.length;
  el('inbox-status').textContent='';
 }catch{el('inbox-status').textContent='Inbox-Status nicht abrufbar.'}
 finally{loading=false}
}
async function send(file){
 const r=await fetch('/backend/v1/admin/inbox/upload',{method:'POST',headers:{'Content-Type':'application/pdf','X-LDI-Review-Session':session(),'X-LDI-Filename':encodeURIComponent(file.name)},body:file});
 if(!r.ok)throw Error('Übertragung fehlgeschlagen ('+r.status+').');
 return r.json();
}
el('inbox-files').onchange=()=>{el('inbox-upload').disabled=uploading||!el('inbox-files').files.length};
el('inbox-upload').onclick=async()=>{
 const files=[...el('inbox-files').files],list=el('inbox-results');
 if(uploading||!files.length)return;
 uploading=true;el('inbox-upload').disabled=true;el('inbox-files').disabled=true;list.replaceChildren();
 for(const file of files){
  const item=node('li');item.append(node('strong',file.name));const state=node('span',' · wird übertragen …');item.append(state);list.append(item);
  try{
   const result=await send(file);
   if(result.state==='accepted')state.textContent=' · übernommen';
   else{state.textContent=' · nicht übernommen: '+reason(result);state.className='error'}
  }catch(e){state.textContent=' · '+(e.message||'Übertragung fehlgeschlagen.');state.className='error'}
 }
 uploading=false;el('inbox-files').disabled=false;el('inbox-files').value='';
 el('refresh').click();load();
};
load();setInterval(()=>{if(!document.hidden)load()},15000);
})();
