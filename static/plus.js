'use strict';
(()=>{
const $=s=>document.querySelector(s),menu=$('#menu'),accent=$('#accent');
document.querySelectorAll('.drawer').forEach(b=>b.onclick=()=>menu.open?menu.close():menu.showModal());
menu.onclick=e=>{if(e.clientX>menu.offsetWidth)menu.close()};
const prefs=(k,v)=>{try{if(v!==undefined)localStorage.setItem(k,v);return localStorage.getItem(k)}catch{return null}};
accent.value=prefs('accent')||'';
accent.onchange=()=>{document.documentElement.dataset.accent=accent.value;prefs('accent',accent.value)};
accent.onchange();
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
if(!$('#print'))return;
const note=$('.preview');
let size=Number(prefs('read-size'))||17;
function resize(n){
 size=Math.min(30,Math.max(14,size+n));note.style.fontSize=size+'px';prefs('read-size',size);
}
resize(0);
$('#small').onclick=()=>resize(-1);$('#big').onclick=()=>resize(1);
$('#focus-mode').onclick=e=>{e.target.textContent=document.body.classList.toggle('reading')?'Вернуться':'Режим чтения'};
$('#print').onclick=()=>{
 const hidden=[...note.querySelectorAll('details:not([open])')];
 hidden.forEach(x=>x.open=true);
 window.addEventListener('afterprint',()=>hidden.forEach(x=>x.open=false),{once:true});
 window.print();
};
const heads=[...note.querySelectorAll('.ink-blue,.topic-heading')].filter(el=>el.textContent.length<130);
if(heads.length){
 const d=document.createElement('details');d.innerHTML='<summary>Содержание</summary>';
 heads.forEach((h,i)=>{h.id='section-'+i;const a=document.createElement('a');a.textContent=h.textContent;a.href='#'+h.id;d.append(a)});
 $('#outline').append(d);
}
})();
