// Die drei Oberflächen teilen den Host, aber nicht den lokalen Browserspeicher.
(()=>{
 const key='ldi-theme';
 const valid=value=>value==='light'||value==='dark';
 function shared(){
  try{
   const value=document.cookie.split(';').map(part=>part.trim()).find(part=>part.startsWith(key+'='))?.slice(key.length+1);
   return valid(value)?value:null;
  }catch{return null}
 }
 function local(){
  try{const value=localStorage.getItem(key);return valid(value)?value:null}catch{return null}
 }
 function save(){
  try{document.cookie=key+'='+mode+'; Path=/; Max-Age=31536000; SameSite=Lax'+(location.protocol==='https:'?'; Secure':'')}catch{}
  try{localStorage.setItem(key,mode)}catch{}
 }
 let mode=shared()||local()||'dark';
 function apply(){
  document.documentElement.dataset.theme=mode;
  const b=document.getElementById('theme-toggle');
  if(!b)return;
  b.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'+(mode==='dark'?'<circle cx="12" cy="12" r="3.5"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42"/>':'<path d="M20.5 14.2A8.6 8.6 0 0 1 9.8 3.5a8.6 8.6 0 1 0 10.7 10.7Z"/>')+'</svg>';const label=mode==='dark'?'Helles Design aktivieren':'Dunkles Design aktivieren';b.setAttribute('aria-label',label);b.title=label;b.setAttribute('aria-pressed',String(mode==='dark'))
 }
 function sync(){
  const value=shared();
  if(value && value!==mode){mode=value;apply()}
 }
 apply();
 document.addEventListener('DOMContentLoaded',()=>{
  // Erst die bisherige Auswahl der Prüfoberfläche übernehmen, auch wenn Admin zuerst geöffnet wurde.
  if(!shared() && (document.getElementById('document-sidebar')||['ask','taxonomy'].includes(document.body.dataset.page)))save();
  const b=document.createElement('button');
  b.id='theme-toggle';
  b.type='button';
  b.onclick=()=>{
   sync();
   mode=mode==='dark'?'light':'dark';
   save();
   apply();
  };
  (document.querySelector('.app-header .title-actions')||document.querySelector('header')||document.body).append(b);
  sync();
  apply();
 });
 window.addEventListener('pageshow',sync);
 window.addEventListener('focus',sync);
 document.addEventListener('visibilitychange',sync);
 // Auch nebeneinander sichtbare Fenster ohne Cookie-Store-API aktualisieren.
 if(window.cookieStore)window.cookieStore.addEventListener('change',sync);
 else window.setInterval(()=>{if(!document.hidden)sync()},1500);
})();

// Ein gemeinsames, tastaturbedienbares Menü für schmale Ansichten.
document.addEventListener('DOMContentLoaded',()=>{
 const header=document.querySelector('.app-header'),button=document.getElementById('navigation-toggle'),nav=document.getElementById('global-navigation');
 if(!header||!button||!nav)return;
 const setOpen=open=>{header.dataset.navOpen=String(open);button.setAttribute('aria-expanded',String(open));};
 header.classList.add('navigation-ready');setOpen(false);
 button.addEventListener('click',()=>setOpen(button.getAttribute('aria-expanded')!=='true'));
 header.addEventListener('keydown',event=>{if(event.key==='Escape'&&header.dataset.navOpen==='true'){setOpen(false);button.focus();}});
 nav.addEventListener('click',event=>{if(event.target.closest('a'))setOpen(false);});
 document.addEventListener('click',event=>{if(!header.contains(event.target))setOpen(false);});
});

// Passkreuze aus tatsächlichen Rahmenkoordinaten, auch nach Resize und Scroll.
// Nur das Seitenraster: keine Formulareingaben, Tabellenzellen oder PDF-Inhalte.
document.addEventListener('DOMContentLoaded',()=>{
 if(!document.querySelector('body>.app-header'))return;
 const ns='http://www.w3.org/2000/svg',overlay=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');
 overlay.id='layout-junctions';overlay.setAttribute('aria-hidden','true');overlay.append(path);document.body.append(overlay);
 const selector=['body','.app-header','.global-navigation','.global-navigation>a','.page-actions','.workspace>aside','.aside-heading','.doc-card','.catalogue-list','#entries>.entry-row','.workspace>main','#review-status','.document-heading','#paperless-status','.warnings','.review-grid>.panel','.panel-heading','.view-switch','.page-controls','.metadata .field','.review-decision-bar','.work-heading','.work-block','#retrieval-status','#message','#locked','.taxonomy-grid','#list-count','.cards','.cards>article','body>main>section','body>.controls','body>#granite-options','body>#status','body>#preview','body>#preview>summary','#results>.panel','.lab-controls'].join(',');
 let scheduled=false;
 const draw=()=>{
  scheduled=false;
  const horizontal=[],vertical=[],height=window.innerHeight,width=document.documentElement.clientWidth;
  for(const el of document.querySelectorAll(selector)){
   const r=el.getBoundingClientRect(),s=getComputedStyle(el);
   if(!r.width||!r.height||s.visibility==='hidden'||s.display==='none')continue;
   let clipTop=0,clipBottom=height,clipLeft=0,clipRight=width;
   for(let parent=el.parentElement;parent&&parent!==document.body;parent=parent.parentElement){
    const cs=getComputedStyle(parent),cr=parent.getBoundingClientRect();
    if(/auto|scroll|hidden|clip/.test(cs.overflowY)){clipTop=Math.max(clipTop,cr.top);clipBottom=Math.min(clipBottom,cr.bottom);}
    if(/auto|scroll|hidden|clip/.test(cs.overflowX)){clipLeft=Math.max(clipLeft,cr.left);clipRight=Math.min(clipRight,cr.right);}
   }
   const edges=[['Top',r.top,true],['Bottom',r.bottom,false],['Left',r.left,true],['Right',r.right,false]];
   for(const [side,edge,inward]of edges){
    const thickness=parseFloat(s['border'+side+'Width']);
    if(!thickness||s['border'+side+'Style']==='none'||s['border'+side+'Color']==='rgba(0, 0, 0, 0)')continue;
    const center=edge+(inward?1:-1)*thickness/2;
    if(side==='Top'||side==='Bottom'){
     if(center>=clipTop&&center<=clipBottom)horizontal.push({p:center,a:Math.max(r.left,clipLeft),b:Math.min(r.right,clipRight)});
    }else if(center>=clipLeft&&center<=clipRight&&r.bottom>=clipTop&&r.top<=clipBottom)vertical.push({p:center,a:Math.max(r.top,clipTop),b:Math.min(r.bottom,clipBottom)});
   }
  }
  // Die verschiebbaren Spaltentrenner sind ein 1px-Hintergrund statt Border.
  for(const el of document.querySelectorAll('#sidebar-resizer,#taxonomy-resizer')){
   const r=el.getBoundingClientRect();if(r.width&&r.height&&getComputedStyle(el).display!=='none')vertical.push({p:r.left+r.width/2,a:r.top,b:r.bottom});
  }
  const nodes=new Map();
  const decision=document.querySelector(".review-decision-bar");
  const cover=decision?.getBoundingClientRect();
  for(const h of horizontal)for(const v of vertical){
   if(v.p<h.a-1||v.p>h.b+1||h.p<v.a-1||h.p>v.b+1)continue;
   // Pixelmitten halten die 1px-Striche scharf; gleiche Knoten deduplizieren.
   const x=Math.floor(v.p)+.5,y=Math.floor(h.p)+.5;
   if(x<0||x>width)continue;
   // Verdeckte Feldlinien dürfen nicht durch die sticky Freigabeleiste scheinen.
   if(cover&&x>=cover.left-1&&x<=cover.right+1&&y>cover.top+1&&y<cover.bottom-1)continue;
   nodes.set(`${x},${y}`,`M${x-4},${y}h8M${x},${y-4}v8`);
  }
  const d=[...nodes.values()].join('');if(path.getAttribute('d')!==d)path.setAttribute('d',d);
 };
 const schedule=()=>{if(!scheduled){scheduled=true;requestAnimationFrame(draw);}};
 new ResizeObserver(schedule).observe(document.body);
 new MutationObserver(records=>{if(records.some(r=>r.target!==overlay&&!overlay.contains(r.target)))schedule();}).observe(document.body,{subtree:true,childList:true,attributes:true,characterData:true});
 window.addEventListener('resize',schedule);document.addEventListener('scroll',schedule,true);document.addEventListener('toggle',schedule,true);
 schedule();
});
