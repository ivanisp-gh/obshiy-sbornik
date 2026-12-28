'use strict';
function pack(type,text){
 const data=encodeURIComponent(JSON.stringify([type,text])).replace(/%([0-9A-F]{2})/g,(_,n)=>String.fromCharCode(parseInt(n,16)));
 return '[embed:'+btoa(data)+']';
}
function unpack(s){
 return JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(s.slice(7,-1)),c=>c.charCodeAt(0))));
}
// Recursive descent with an explicit operation set. No JS evaluation.
function expression(input){
 const str=input.replace(/\s/g,'').replace(/π/g,'pi').replace(/²/g,'^2').replace(/×/g,'*').toLowerCase();
 const t=str.match(/(?:\d+\.?\d*|\.\d+)|[a-z]+|[-+*\/^()]/g)||[];
 if(t.join('')!==str||t.length>80)throw Error();
 let j=0;
 function parse(min=0){
  let s=t[j++],f;
  if(s==='x')f=x=>x;
  else if(s==='pi')f=()=>Math.PI;
  else if(s==='e')f=()=>Math.E;
  else if(s==='-'){const child=parse(3);f=x=>-child(x)}
  else if(!isNaN(Number(s)))f=()=>Number(s);
  else{
   if(s!=='('&&(!['sin','cos','tan','abs','sqrt','log','exp'].includes(s)||t[j++]!=='('))throw Error();
   const child=parse();
   if(t[j++]!==')')throw Error();
   f=s==='('?child:x=>Math[s](child(x));
  }
  while(j<t.length){
   const op=t[j],p={'+':1,'-':1,'*':2,'/':2,'^':3}[op];
   if(!Number.isInteger(p)||p<min)break;
   j++;const left=f,right=parse(p+(op==='^'?0:1));
   f=x=>{const a=left(x),b=right(x);return op==='+'?a+b:op==='-'?a-b:op==='*'?a*b:op==='/'?a/b:a**b};
  }
  return f;
 }
 const result=parse();if(j!==t.length)throw Error();return result;
}
function plot(text){
 const f=expression(text),canvas=document.createElement('canvas'),c=canvas.getContext('2d');
 canvas.width=840;canvas.height=440;canvas.style.maxWidth='100%';
 c.fillStyle='#fff';c.fillRect(0,0,840,440);c.font='15px Arial';
 for(let i=-10;i<=10;i++){
  const p=420+i*40,q=220+i*40;
  c.strokeStyle=i?'#dce4ec':'#172e43';c.beginPath();c.moveTo(p,0);c.lineTo(p,440);c.moveTo(0,q);c.lineTo(840,q);c.stroke();
  c.fillStyle='#172e43';if(i%2===0)c.fillText(i,p+4,238);if(i)c.fillText(-i,426,q-4);
 }
 c.beginPath();c.lineWidth=3;c.strokeStyle='#c14522';
 let prev=NaN;
 for(let p=0;p<=840;p++){
  const y=220-f((p-420)/40)*40;
  if(Number.isFinite(y)&&Math.abs(y)<5000){
   if(Math.abs(y-prev)<430)c.lineTo(p,y);else c.moveTo(p,y);
  }
  prev=y;
 }
 c.stroke();return canvas;
}
function blockDOM(value){
 const node=document.createElement('span');
 node.className='embed';node.dataset.embed=value;
 try{
  const [type,text]=unpack(value);
  if(typeof text!=='string')throw Error();
  if(type==='image'&&/^data:image\/webp;base64,[A-Za-z0-9+/=]+$/.test(text)){
   const image=document.createElement('img');image.alt='Иллюстрация к теме';image.src=text;node.append(image);
  }else if(type==='graph'){
   node.append('y = '+text,document.createElement('br'),plot(text));
  }else if(type==='table'){
   const table=document.createElement('table');
   for(const [i,line] of text.split('\n').slice(0,100).entries()){
    const tr=table.insertRow();
    for(const cell of line.split(/[;\t]/).slice(0,30)){
     const td=document.createElement(i?'td':'th');td.textContent=cell.trim();tr.append(td);
    }
   }
   node.append(table);
  }else if(type==='spoiler'){
   const d=document.createElement('details'),s=document.createElement('summary');s.textContent='Показать решение';d.append(s,text);node.append(d);
  }else if(type==='code'){
   const pre=document.createElement('pre');
   for(const word of text.split(/(#[^\n]*|"[^"\n]*"|'[^'\n]*'|\b(?:import|from|as|def|class|if|else|elif|for|in|while|return|print|True|False|None|function|const|let|var|int|void|try|except|break|continue|\d+)\b)/g)){
    const el=document.createElement(/^['"#]/.test(word)?'em':/^\w+$/.test(word)?'b':'span');el.textContent=word;pre.append(el);
   }
   node.append(pre);
  }else if(type==='heading'){
   node.classList.add('topic-heading');node.textContent=text;
  }else throw Error();
 }catch{node.textContent='Не удалось отобразить вставку.'}
 return node;
}
