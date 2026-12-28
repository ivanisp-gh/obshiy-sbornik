'use strict';

MathfieldElement.fontsDirectory = '/static/katex/fonts';
MathfieldElement.soundsDirectory = null;
MathfieldElement.locale = 'ru';

const raw = document.querySelector('#note-text');
const statusLine = document.querySelector('#tool-status');
const bar = document.querySelector('#formula-actions');
const primeButton = document.querySelector('#primes');
const templates = {
    sum: '\\sum\\limits_{i=1}^{n} i',
    prod: '\\prod\\limits_{k=1}^{n} k',
    int: '\\int_{0}^{1} x^2\\,dx',
    frac: '\\frac{a}{b}',
    sqrt: '\\sqrt{x}',
    tex: ''
};
const colors = ['yellow','mint','blue','pink'];
const schema = new PM.Schema({
    nodes: {
        doc: {content:'inline*', whitespace:'pre'},
        text: {group:'inline'},
        embed: {
            inline:true,group:'inline',atom:true,attrs:{value:{}},
            parseDOM:[{tag:'span[data-embed]',getAttrs:d=>({value:d.dataset.embed})}],
            toDOM:n=>blockDOM(n.attrs.value)
        },
        formula: {
            inline:true, group:'inline', atom:true,
            attrs:{latex:{}, block:{default:true}},
            parseDOM:[{tag:'span[data-latex]', getAttrs:dom => ({
                latex:dom.dataset.latex, block:dom.classList.contains('equation-block')
            })}],
            toDOM:node => ['span',{'data-latex':node.attrs.latex,
                class:node.attrs.block ? 'equation-block' : 'equation-inline'},node.attrs.latex]
        }
    },
    marks:{
        box: {inclusive:false,parseDOM:[{tag:'.ink-box'}],toDOM:()=>['span',{class:'ink-box'},0]},
        marker: {
            inclusive:false,attrs:{color:{}},
            parseDOM:colors.map(color=>({tag:'.ink-'+color,attrs:{color}})),
            toDOM:mark=>['span',{class:'ink-'+mark.attrs.color},0]
        }
    }
});

function parseNote(value) {
    const host = document.createElement('div');
    renderNote(host,value);
    return PM.DOMParser.fromSchema(schema).parse(host,{preserveWhitespace:'full'});
}

// Keep the existing on-disk format so old drafts, OCR and the comparison page work.
function serialize(doc) {
    const chunks = [];
    let open = [];
    function closeTo(depth) {
        while (open.length>depth) chunks.push('[/' + open.pop() + ']');
    }
    doc.forEach(node=>{
        const marks=node.marks.map(m=>m.attrs.color || 'box');
        let common=0;
        while(common<open.length && open[common]===marks[common]) common++;
        closeTo(common);
        for(const name of marks.slice(common)) {
            chunks.push('['+name+']');
            open.push(name);
        }
        if(node.isText) chunks.push(node.text);
        else if(node.type.name==='embed') chunks.push(node.attrs.value);
        else if(node.attrs.latex) {
            chunks.push(node.attrs.block ? '$$'+node.attrs.latex+'$$' : '\\('+node.attrs.latex+'\\)');
        }
    });
    closeTo(0);
    return chunks.join('');
}

let active = null;
function editFormula(dom, nodeView, view, getPos) {
    if (active) active.done();
    const start = nodeView.node.attrs.latex;
    const field = new MathfieldElement();
    field.mathVirtualKeyboardPolicy = 'manual';
    field.setAttribute('aria-label','Математическая формула');
    field.value = start;
    dom.replaceChildren(field);
    field.menuItems = [];
    dom.classList.add('writing');
    bar.hidden = false;
    primeButton.hidden = !start.includes('\\prod');
    statusLine.textContent = '';

    function update() {
        const pos = getPos();
        if (pos == null) return;
        const latex = field.value;
        const node = nodeView.node;
        if (node.attrs.latex !== latex) {
            view.dispatch(view.state.tr.setNodeMarkup(pos, null, {...node.attrs,latex},node.marks));
        }
    }
    function done(remove=false, focus=false, before=false) {
        if (active?.field !== field) return;
        active = null;
        bar.hidden = true;
        dom.classList.remove('writing');
        const pos = getPos();
        if (pos == null) return;
        const drop = remove || !field.value.trim();
        if(drop) view.dispatch(view.state.tr.delete(pos,pos+1));
        else {
            update();
            nodeView.paint();
        }
        if (focus) {
            const tr = view.state.tr;
            const next = pos + (drop || before ? 0 : 1);
            view.dispatch(tr.setSelection(PM.TextSelection.create(tr.doc,next)).scrollIntoView());
            view.focus();
        }
    }
    active = {field,done,update};
    field.addEventListener('input',update);
    field.addEventListener('keydown',event=>{
        if (event.key==='Enter'||event.key==='Escape') {
            event.preventDefault();
            event.stopPropagation();
            done(false,true);
        }
    },true);
    field.addEventListener('move-out',event=>{
        event.preventDefault();
        done(false,true,['backward','upward'].includes(event.detail.direction));
    });
    field.addEventListener('blur',()=>setTimeout(()=> {
        if (!field.matches(':focus-within') && !bar.contains(document.activeElement)) done();
    },0));
    field.focus();
    field.executeCommand('moveToMathfieldEnd');
}

function formulaView(node,view,getPos) {
    const dom=document.createElement('span');
    dom.contentEditable='false';
    dom.className=node.attrs.block?'equation-block':'equation-inline';
    dom.title='Нажмите, чтобы изменить формулу';
    const item = {
        node, dom,
        paint() {
            dom.replaceChildren();
            const {latex,block}=item.node.attrs;
            if(!typeset(dom,latex,block)) dom.textContent=latex || 'Введите формулу';
        },
        update(next) {
            if(next.type!==node.type) return false;
            item.node=next;
            if(!dom.classList.contains('writing')) item.paint();
            return true;
        },
        stopEvent:()=>true,
        ignoreMutation:()=>true,
        destroy() {
            if(active && dom.contains(active.field)) {
                active=null;
                bar.hidden=true;
            }
        }
    };
    item.paint();
    dom.addEventListener('mousedown',event=>{
        if(!dom.classList.contains('writing')) event.preventDefault();
    });
    dom.addEventListener('click',()=>{
        if(!dom.classList.contains('writing')) editFormula(dom,item,view,getPos);
    });
    return item;
}

function newline(state,dispatch) {
    dispatch(state.tr.insertText('\n').scrollIntoView());
    return true;
}
const editor = new PM.EditorView(document.querySelector('#composition'),{
    state:PM.EditorState.create({
        doc:parseNote(raw.value),
        plugins:[PM.history(),PM.keymap({
            Enter:newline,'Shift-Enter':newline,'Mod-z':PM.undo,'Mod-y':PM.redo,'Shift-Mod-z':PM.redo
        })]
    }),
    attributes:{class:'rich-note',role:'textbox','aria-multiline':'true','aria-labelledby':'note-label'},
    nodeViews:{formula:formulaView},
    handlePaste(view,event) {
        const image=event.clipboardData?.files[0];
        if(image){insertFile(image);return true;}
        const data = event.clipboardData?.getData('text/plain');
        if(!data) return true;
        const fragment=parseNote(data.replace(/\r\n?/g,'\n')).content;
        view.dispatch(view.state.tr.replaceSelection(new PM.Slice(fragment,0,0)).scrollIntoView());
        return true;
    },
    clipboardTextSerializer:slice=>serialize(slice.content),
    dispatchTransaction(tr) {
        this.updateState(this.state.apply(tr));
        if(tr.docChanged) {
            raw.value=serialize(this.state.doc);
            statusLine.textContent=raw.value.length>raw.maxLength?'Сократите текст до 100 000 символов.':'';
        }
    }
});
raw.required=false;
raw.hidden=true;
document.querySelector('#note-label').onclick=event=>{event.preventDefault();editor.focus();};
for(const button of document.querySelectorAll('.notebook button')) {
    button.addEventListener('mousedown',event=>event.preventDefault());
}
for(const button of document.querySelectorAll('[data-op]')) {
    button.onclick=()=>{
        const op=button.dataset.op;
        if(active) {
            active.field.focus();
            active.field.insert(templates[op]);
            active.update();
            return;
        }
        const {from,to}=editor.state.selection;
        const selected=editor.state.doc.textBetween(from,to);
        let latex=templates[op];
        if(selected) {
            const term=selected.replace(/[{}\\$%#&_]/g,'');
            const value=/[а-яё ]/i.test(term) ? '\\text{'+term+'}' : term;
            if(op==='tex') latex=selected;
            if(op==='sqrt') latex='\\sqrt{'+value+'}';
            if(op==='frac') latex='\\frac{'+value+'}{b}';
            if(op==='sum' || op==='prod') latex=latex.slice(0,-1)+value;
            if(op==='int') latex='\\int_{0}^{1} '+value+'\\,dx';
        }
        const node=schema.nodes.formula.create({latex,block:!['frac','sqrt','tex'].includes(op)});
        const tr=editor.state.tr.replaceWith(from,to,node);
        editor.dispatch(tr.setSelection(PM.TextSelection.create(tr.doc,from+1)).scrollIntoView());
        editor.nodeDOM(from).click();
    };
}
for(const button of document.querySelectorAll('[data-wrap]')) {
    button.onclick=()=>{
        if(active) active.done();
        const {from,to}=editor.state.selection;
        const kind=button.dataset.wrap;
        if(from===to) {
            statusLine.textContent='Выделите фразу или несколько строк в конспекте.';
        } else {
            const tr=editor.state.tr;
            if(kind==='clear') tr.removeMark(from,to);
            else if(kind==='box') {
                PM.toggleMark(schema.marks.box)(editor.state,editor.dispatch);
                editor.focus();
                return;
            } else tr.addMark(from,to,schema.marks.marker.create({color:kind}));
            editor.dispatch(tr);
        }
        editor.focus();
    };
}
document.querySelector('#infinite').onclick=()=>{
    if(!active)return;
    active.field.insert('\\infty');
    active.update();
    active.field.focus();
};
primeButton.onclick=()=>{
    if(!active) return;
    active.field.value='\\prod\\limits_{p\\text{ — простое}}^{p\\le n} p';
    active.update();
    active.field.focus();
};
document.querySelector('#delete-math').onclick=()=>active?.done(true,true);
document.querySelector('#finish-math').onclick=()=>active?.done(false,true);
raw.form.addEventListener('submit',event=>{
    if(active) active.done();
    if(event.submitter?.value==='ocr') return;
    let invalid=false;
    let count=0;
    editor.state.doc.forEach(node=>{
        if(node.type.name!=='formula') return;
        count++;
        if(!typeset(document.createElement('span'),node.attrs.latex,node.attrs.block)) invalid=true;
    });
    if(invalid || count>200 || !raw.value.trim() || raw.value.length>raw.maxLength) {
        event.preventDefault();
        statusLine.textContent=invalid ? 'Проверьте формулу и заполните пропуски.' :
            count>200 ? 'В одном конспекте можно сохранить до 200 формул.' :
            'Введите текст конспекта длиной до 100 000 символов.';
        statusLine.scrollIntoView({block:'center'});
    }
});

// Work with atomic inline blocks so formatting survives a round trip through SQLite.
const extras=document.createElement('div');
extras.className='insert';
raw.closest('.notebook').before(extras);
function control(host,text,fn){
 const b=document.createElement('button');b.type='button';b.textContent=text;
 b.onmousedown=e=>e.preventDefault();b.onclick=fn;host.append(b);return b;
}
function insertBlock(type,text,range=editor.state.selection){
 const value=pack(type,text);
 const tr=editor.state.tr.replaceWith(range.from,range.to,schema.nodes.embed.create({value}));
 if(serialize(tr.doc).length>raw.maxLength){statusLine.textContent='Не хватает места. Уменьшите изображение или сократите текст.';return false}
 editor.dispatch(tr.scrollIntoView());editor.focus();return true;
}
function workshop(title){
 const d=document.createElement('dialog');d.className='workshop';
 const h=document.createElement('strong');h.textContent=title;d.append(h);
 document.body.append(d);d.onclose=()=>d.remove();d.showModal();return d;
}
const widgets={heading:['Заголовок','Название раздела'],table:['Таблица','Показатель;Значение\nА;1\nБ;2'],graph:['График','sin(x) + x/3'],code:['Код','for i in range(5):\n    print(i)'],spoiler:['Спойлер','Решение задачи']};
function widget(type,initial,range=editor.state.selection){
 const d=workshop(widgets[type][0]),t=document.createElement('textarea'),sample=document.createElement('div');
 t.value=initial??(editor.state.doc.textBetween(range.from,range.to)||widgets[type][1]);
 if(type==='table')d.append('Строки отделяйте переносом, ячейки — точкой с запятой или табуляцией. До 100 строк и 30 столбцов.');
 if(type==='graph')d.append('Введите функцию от x. Примеры: x^2, 2*x, sin(x), sqrt(x), log(x).');
 d.append(t,sample);
 const save=control(d,'Вставить',()=>{if(insertBlock(type,t.value,range))d.close()});
 control(d,'Отмена',()=>d.close());
 t.oninput=()=>{
  save.disabled=!t.value.trim();
  if(type==='table'&&(t.value.split('\n').length>100||t.value.split('\n').some(x=>x.split(/[;\t]/).length>30))){sample.textContent='Таблица слишком велика';save.disabled=true;return}
  if(type==='graph'){try{expression(t.value)}catch{save.disabled=true;sample.textContent='Проверьте формулу';return}}
  sample.replaceChildren(blockDOM(pack(type,t.value)));
 };t.oninput();t.focus();t.select();
}
for(const type of Object.keys(widgets))control(extras,widgets[type][0],()=>widget(type));
editor.dom.addEventListener('dblclick',e=>{
 const node=e.target.closest('.embed');if(!node)return;
 const [type,text]=unpack(node.dataset.embed);
 const pos=editor.posAtDOM(node.parentNode,[...node.parentNode.childNodes].indexOf(node));
 if(Object.hasOwn(widgets,type))widget(type,text,{from:pos,to:pos+1});
});
function pickFile(callback){
 const input=document.createElement('input');input.type='file';input.accept='image/png,image/jpeg,image/webp';input.onchange=()=>callback(input.files[0]);input.click();
}
async function picture(file){
 if(!file||file.size>10485760||!['image/png','image/jpeg','image/webp'].includes(file.type))throw Error();
 const img=await createImageBitmap(file),c=document.createElement('canvas'),s=Math.min(1,1100/Math.max(img.height,img.width));
 c.width=Math.max(1,img.width*s);c.height=Math.max(1,img.height*s);
 c.getContext('2d').drawImage(img,0,0,c.width,c.height);img.close();return c;
}
function compressed(c){
 for(let i=0;i<6;i++){
  const data=c.toDataURL('image/webp',.81-i*.07);
  if(data.length<48000)return data;
  const next=document.createElement('canvas');next.width=c.width*.8;next.height=c.height*.8;
  next.getContext('2d').drawImage(c,0,0,next.width,next.height);c=next;
 }
 return c.toDataURL('image/webp',.4);
}
async function insertFile(file){
 try{insertBlock('image',compressed(await picture(file)))}catch{statusLine.textContent='Выберите JPG, PNG или WebP до 10 МБ.'}
}
control(extras,'Фото',()=>pickFile(insertFile));
for(const event of ['dragover','drop'])editor.dom.addEventListener(event,e=>{
 if(!e.dataTransfer.types.includes('Files'))return;
 e.preventDefault();e.stopImmediatePropagation();
 if(event==='drop')insertFile(e.dataTransfer.files[0]);
},true);

// Local shape matching for isolated handwritten symbols in a single row.
function glyphs(canvas){
 const {width:w,height:h}=canvas,data=canvas.getContext('2d').getImageData(0,0,w,h).data;
 const ink=(x,y)=>{const i=(y*w+x)*4;return data[i+3]>100&&data[i]+data[i+1]+data[i+2]<440};
 const result=[];
 let left=-1,top=h,bottom=0;
 for(let x=0;x<=w;x++){
  let found=false;
  for(let y=0;x<w&&y<h;y++)if(ink(x,y)){found=true;top=Math.min(top,y);bottom=Math.max(bottom,y)}
  if(found&&left<0)left=x;
  if(!found&&left>=0){
   const dx=x-left,dy=bottom-top+1;
   if(dx*dy>=24){
    const small=document.createElement('canvas');small.width=small.height=20;
    const c=small.getContext('2d');c.fillStyle='white';c.fillRect(0,0,20,20);
    c.drawImage(canvas,left,top,dx,dy,0,0,20,20);
    const pix=c.getImageData(0,0,20,20).data;
    result.push([Math.log(dx/dy),Array.from({length:400},(_,i)=>pix[4*i]/255)]);
    Object.assign(result.at(-1),{top,bottom,right:x});
   }
   left=-1;top=h;bottom=0;
    if(result.length>48)break;
  }
 }
 return result;
}
const glyphKey='math-samples:'+document.body.dataset.user;
function samples(){
 try{return JSON.parse(localStorage.getItem(glyphKey)||'[]')}catch{return []}
}
let mathModel;
// Only a single standalone fraction with a bar spanning most of the ink width.
function fractionParts(canvas){
 const {width:w,height:h}=canvas,p=canvas.getContext('2d').getImageData(0,0,w,h).data;
 let left=w,right=-1,top=h,bottom=-1,longest=0,bar=-1;
 const runs=[];
 for(let y=0;y<h;y++){
  let run=0; runs[y]=0;
  for(let x=0;x<w;x++){
   const k=4*(y*w+x);
   if(p[k+3]>100&&p[k]+p[k+1]+p[k+2]<440){
    left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=y;
    runs[y]=Math.max(runs[y],++run);
   }else run=0;
  }
  if(runs[y]>longest){longest=runs[y];bar=y}
 }
 const height=bottom-top+1;
 if(longest<32||longest<.72*(right-left+1)||height<38)return;
 let a=bar,b=bar;
 while(runs[a-1]>.22*longest)a--;
 while(runs[b+1]>.22*longest)b++;
 if(a-top<.25*height||bottom-b<.25*height||b-a>.16*height)return;
 if(runs[a-2]||runs[b+2])return;
 function crop(y,dy){
  const c=document.createElement('canvas');c.width=w;c.height=dy;
  c.getContext('2d').drawImage(canvas,0,y,w,dy,0,0,w,dy);
  return c;
 }
 return [crop(0,a-1),crop(b+2,h-b-2)];
}
let operatorModel;
function specialGlyph(shape){
 const [ratio,pix]=shape;
 let best=Infinity,letter='';
 for(const [ch,templates] of Object.entries(operatorModel)){
  for(const sample of templates){
   let score=(ratio*3-sample[400])**2;
   for(let i=0;i<400;i++)score+=(1-pix[i]-sample[i])**2;
   if(score<best){best=score;letter=ch}
  }
 }
 return [letter,best];
}
function inkBands(canvas){
 const {width:w,height:h}=canvas,p=canvas.getContext('2d').getImageData(0,0,w,h).data;
 let bands=[];
 for(let y=0;y<h;y++){
  let left=w,right=-1;
  for(let x=0;x<w;x++){
   const k=4*(y*w+x);
   if(p[k+3]>100&&p[k]+p[k+1]+p[k+2]<440){left=Math.min(left,x);right=x}
  }
  if(right-left<1)continue;
  const last=bands.at(-1);
  if(last&&y-last.b<=3){last.b=y;last.l=Math.min(last.l,left);last.r=Math.max(last.r,right)}
  else bands.push({a:y,b:y,l:left,r:right});
 }
 return bands.filter(b=>b.b>b.a);
}
function portion(c,l,t,w,h){
 const result=document.createElement('canvas');
 result.width=Math.max(1,w);result.height=Math.max(1,h);
 result.getContext('2d').drawImage(c,l,t,w,h,0,0,w,h);return result;
}
async function largeOperator(c){
 const bands=inkBands(c);
 if(bands.length<3||bands.length>7)return;
 const middle=bands.slice(1,-1).sort((a,b)=>(b.b-b.a)-(a.b-a.a))[0];
 const row=portion(c,0,middle.a,c.width,middle.b-middle.a+1);
 const first=glyphs(row)[0];
 if(!first||first.bottom-first.top<20)return;
 const [sign,score]=specialGlyph(first);
 if(!['∑','∏'].includes(sign)||score>105)return;
 const top=portion(c,0,0,c.width,middle.a);
 const low=portion(c,0,middle.b+1,c.width,c.height-middle.b-1);
 const tail=portion(row,first.right,0,row.width-first.right,row.height);
 const upper=await recognizeMath(top,false,true),lower=await recognizeMath(low,false,true);
 if(!upper||!lower)return;
 const term=await recognizeMath(tail,false,true);
 return (sign==='∑'?'\\sum':'\\prod')+'\\limits_{'+lower+'}^{'+upper+'} '+term;
}
async function recognizeMath(canvas,allowFraction=true,indexMode=false){
 if(!operatorModel){
  const res=await fetch('/static/operators.json');
  if(!res.ok)throw Error();
  operatorModel=await res.json();
 }
 if(allowFraction){
  const multi=await largeOperator(canvas);
  if(multi)return multi;
 }
 const fraction=allowFraction&&fractionParts(canvas);
 if(fraction){
  const numerator=await recognizeMath(fraction[0],false);
  const denominator=await recognizeMath(fraction[1],false);
  if(numerator&&denominator)return '\\frac{'+numerator+'}{'+denominator+'}';
 }

 if(!mathModel){
  const res=await fetch('/static/math-weights.json');
  if(!res.ok)throw Error();
  mathModel=await res.json();
 }
 const {labels,layers}=mathModel;
 const personal=samples(),parts=glyphs(canvas);
 if(parts.length>48)throw new RangeError();
 const symbols=parts.map(([ratio,pix])=>{
  let best=Infinity,custom='';
  for(const [ch,r,p] of personal){
   const distance=50*(ratio-r)**2+p.reduce((s,v,i)=>s+(v-pix[i])**2,0);
   if(distance<best){best=distance;custom=ch}
  }
  if(best<14)return custom;
  let input=pix.map(p=>1-p).concat(4*ratio);
  for(const [w,b] of layers){
   input=w.map((row,i)=>{
    let v=b[i];
    for(let j=0;j<input.length;j++)v+=row[j]*input[j];
    return w.length===labels.length?v:Math.max(0,v);
   });
  }
  const predicted=labels[input.indexOf(Math.max(...input))];
  const [ch,score]=specialGlyph([ratio,pix]);
  if(indexMode){
   const lines=Array.from({length:20},(_,y)=>Math.min(...pix.slice(y*20,y*20+20)));
   if(ratio<-.85&&lines.slice(2,9).some(v=>v>.9))return 'i';
   const foot=pix.slice(17*20);
   if(ratio>-.9&&ratio<.35&&['0','n','∏'].includes(ch)&&
      foot.some((v,i)=>i%20<6&&v<.5)&&foot.some((v,i)=>i%20>13&&v<.5)&&
      foot.every((v,i)=>i%20<8||i%20>11||v>.62))return 'n';
  }
  if(ch==='∞'&&ratio>.23&&score<82)return '\\infty ';
  if(parts.length===1&&!indexMode&&['∑','∏'].includes(ch)&&score<62&&ratio>-.85)return ch==='∑'?'\\sum ':'\\prod ';
  if(indexMode&&'inkp'.includes(ch)&&score<79)return ch;
  return predicted;
 });
 let text='',exponent=false,base=null;
 for(let i=0;i<parts.length;i++){
  const ch=symbols[i],{top,bottom}=parts[i],h=bottom-top;
  if(base&&/^[0-9]$/.test(ch)&&h<base.height*.82&&bottom<base.bottom-base.height*.32){
   text+=(exponent?'':'^{')+ch;
   exponent=true;
  }else{
   if(exponent)text+='}';
   exponent=false;text+=ch;
   base=/^[0-9xy)]$/.test(ch)?{height:h,bottom}:null;
  }
 }
 return text+(exponent?'}':'');
}
// Remove uneven paper lighting before splitting a photographed line into symbols.
function prepareLine(src){
 const w=src.width,h=src.height,ctx=src.getContext('2d');
 const pixels=ctx.getImageData(0,0,w,h),data=pixels.data;
 const lum=new Uint8Array(w*h),sums=new Uint32Array((w+1)*(h+1));
 const idx=(x,y)=>y*(w+1)+x;
 for(let y=0;y<h;y++){
  let sum=0;
  for(let x=0;x<w;x++){
   const k=y*w+x,i=k*4;
   lum[k]=255-(255-(data[i]+data[i+1]+data[i+2])/3)*data[i+3]/255;
   sum+=lum[k];sums[idx(x+1,y+1)]=sum+sums[idx(x+1,y)];
  }
 }
 const radius=Math.max(16,Math.floor(h/5));
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
  const l=Math.max(0,x-radius),r=Math.min(w,x+radius+1),t=Math.max(0,y-radius),b=Math.min(h,y+radius+1);
  const mean=(sums[idx(r,b)]-sums[idx(r,t)]-sums[idx(l,b)]+sums[idx(l,t)])/((r-l)*(b-t));
  const k=y*w+x,i=k*4;
  data[i]=data[i+1]=data[i+2]=255-Math.max(0,mean-lum[k]-13)*4;
  data[i+3]=255;
 }
 ctx.putImageData(pixels,0,0);
}
function draw(math){
 const d=workshop(math?'Формула от руки · Экспериментально':'Рисунок');
 const c=document.createElement('canvas');c.width=1000;c.height=460;const ctx=c.getContext('2d');
 function clear(){ctx.fillStyle='white';ctx.fillRect(0,0,c.width,c.height)}
 clear();
 if(math)d.append('Для ∑ и ∏ напишите пределы над и под знаком с зазорами. Выражение разместите справа на средней строке. Можно написать одну дробь или строку со степенью. Для точного ввода используйте «Пределы и наборы».');
 d.append(c);
 const point=e=>{const r=c.getBoundingClientRect();return [(e.clientX-r.left)*c.width/r.width,(e.clientY-r.top)*c.height/r.height]};
 c.onpointerdown=e=>{c.setPointerCapture(e.pointerId);ctx.lineWidth=6;ctx.lineCap='round';ctx.beginPath();ctx.moveTo(...point(e))};
 c.onpointermove=e=>{if(c.hasPointerCapture(e.pointerId)){ctx.lineTo(...point(e));ctx.stroke()}};
 control(d,'Очистить',()=>{clear();const input=d.querySelector('input');if(input){input.value='';input.oninput();d.querySelector('small').textContent=''}});
 if(math){
  const t=document.createElement('input');t.placeholder='Исправьте результат перед вставкой';
  control(d,'Загрузить фото строки',()=>pickFile(async file=>{
   try{const img=await picture(file),s=Math.min(c.width/img.width,c.height/img.height);clear();prepareLine(img);ctx.drawImage(img,0,0,img.width*s,img.height*s);t.value="";t.oninput()}
   catch{t.placeholder='Проверьте формат и размер фото'}
  }));
  const preview=document.createElement('div');
  t.oninput=()=>{
   preview.replaceChildren();
   if(t.value&&!typeset(preview,t.value,true))preview.textContent='Проверьте формулу';
  };
  const read=control(d,'Распознать',async()=>{
   read.disabled=true;
   feedback.textContent='Распознаём…';
   try{
    t.value=await recognizeMath(c);
    feedback.textContent=t.value?'Проверьте знаки и исправьте ошибки перед вставкой.':'Не вижу символов. Напишите темнее и крупнее.';
    t.oninput();t.focus();
   }catch(err){
    feedback.textContent=err instanceof RangeError?'Слишком много фрагментов. Обрежьте снимок до одной короткой строки.':'Модель не загрузилась. Обновите страницу и проверьте соединение с сайтом.';
   }finally{read.disabled=false}
  });d.append(t,preview);
  const feedback=document.createElement('small');d.append(feedback);
  control(d,'Запомнить исправленные знаки',()=>{
   if(fractionParts(c)){feedback.textContent='Для запоминания знаков используйте одну строку без дробной черты.';return}
   const shapes=glyphs(c),label=t.value.replace(/[\s^{}]/g,'');
   if(!/^[0123456789+x=y()\/-]+$/.test(label)||label.length!==shapes.length){
    feedback.textContent='Число знаков должно совпадать с числом отдельных символов на рисунке.';return;
   }
   try{
    const data=samples().concat(shapes.map((g,i)=>[label[i],...g])).slice(-120);
    localStorage.setItem(glyphKey,JSON.stringify(data));feedback.textContent='Образцы сохранены только в этом браузере.';
   }catch{feedback.textContent='Нет места для образцов.'}
  });
  control(d,'Забыть образцы',()=>{localStorage.removeItem(glyphKey);feedback.textContent='Образцы удалены.'});
  control(d,'Вставить формулу',()=>{
   if(!t.value.trim()||!typeset(document.createElement('span'),t.value,true)){t.focus();return}
   editor.dispatch(editor.state.tr.replaceSelectionWith(schema.nodes.formula.create({latex:t.value,block:true})));d.close();
  });
 }else control(d,'Вставить',()=>{if(insertBlock('image',compressed(c)))d.close()});
 control(d,'Отмена',()=>d.close());
}
control(extras,'Рисунок',()=>draw(false));const handButton=control(extras,'Формула от руки',()=>draw(true));
const badge=document.createElement('small');badge.className='beta-ocr';badge.textContent='Экспериментально';handButton.append(badge);
function operatorBuilder(){
 const panel=workshop('Суммы и произведения');
 const tools=document.createElement('div');tools.className='insert';panel.append(tools);
 const fields=document.createElement('div');fields.className='bound-grid';panel.append(fields);
 function field(title){
  const label=document.createElement('label'),input=document.createElement('input');
  label.append(title,input);fields.append(label);input.maxLength=280;return input;
 }
 const low=field('Нижний предел или условие'),high=field('Верхний предел'),expr=field('Выражение');
 const preview=document.createElement('div');preview.className='equation-block';panel.append(preview);
 let op,latex;
 function update(){
  const clean=s=>s.trim().replaceAll('∞','\\infty ').replaceAll('≤','\\le ').replaceAll('∈','\\in ');
  latex=op+'\\limits'+(low.value.trim()?'_{'+clean(low.value)+'}':'')+(high.value.trim()?'^{'+clean(high.value)+'}':'')+' '+clean(expr.value);
  const ok=typeset(preview,latex,true);
  insert.disabled=!ok||!expr.value.trim();
  if(!ok)preview.textContent='Проверьте формулу';
 }
 const presets=[
  ['∑ до ∞','\\sum','i=1','∞','\\frac{1}{i^2}'],
  ['∏ до n','\\prod','k=1','n','k'],
  ['∏ по простым','\\prod','p≤n,\\;p\\text{ простое}','','p'],
  ['∏ по набору','\\prod','k∈\\{2,4,6\\}','','k'],
  ['∑ по набору','\\sum','k∈\\{1,3,5\\}','','k^2']
 ];
 function loadPreset([name,s,a,b,f]){
  op=s;low.value=a;high.value=b;expr.value=f;
  for(const btn of tools.children)btn.setAttribute('aria-pressed',String(btn.textContent===name));
  update();
 }
 for(const preset of presets)control(tools,preset[0],()=>loadPreset(preset));
 panel.append('Все поля можно менять. Вводите числа, ∞ или формулы LaTeX.');
 const insert=control(panel,'Вставить в конспект',()=>{
  editor.dispatch(editor.state.tr.replaceSelectionWith(schema.nodes.formula.create({latex,block:true})).scrollIntoView());
  panel.close();editor.focus();
 });
 control(panel,'Отмена',()=>panel.close());
 fields.oninput=update;loadPreset(presets[0]);
}
control(extras,'∑ ∏ Пределы и наборы',operatorBuilder);

const formFields=raw.form.elements;
if(formFields.subject_id)control(extras,'Определить предмет',async()=>{
 const fd=new FormData();fd.set('csrf',formFields.csrf.value);fd.set('text',formFields.title.value+' '+raw.value);
 try{
  const result=await (await fetch('/classify',{method:'POST',body:fd})).json();
  statusLine.textContent=result.id?'Предложен предмет «'+result.name+'». Проверьте выбор перед публикацией.':'Нужно больше текста для определения предмета.';
  if(result.id)formFields.subject_id.value=result.id;
 }catch{statusLine.textContent='Не удалось определить предмет.'}
});
const draftKey='draft:'+document.body.dataset.user+':'+raw.form.getAttribute('action')+':'+(formFields.draft_id?.value||'');
const info=document.createElement('small');extras.after(info);
function snapshot(){
 return JSON.stringify(Object.fromEntries(['title','subject_id','kind','content','base'].filter(k=>formFields[k]).map(k=>[k,formFields[k].value])));
}
let previous=snapshot();
try{
 const stored=localStorage.getItem(draftKey);
 if(stored&&stored!==previous){
  const saved=JSON.parse(stored);
  const restore=control(extras,'Восстановить черновик',()=>{
   for(const k of ['title','subject_id','kind'])if(formFields[k]&&saved[k])formFields[k].value=saved[k];
   editor.dispatch(editor.state.tr.replaceWith(0,editor.state.doc.content.size,parseNote(saved.content).content));
   if(saved.base&&saved.base!==formFields.base?.value)statusLine.textContent='Источник изменился. Сверьте текст перед сохранением.';
   restore.remove();
  });
 }
 control(extras,'Удалить автокопию',()=>{localStorage.removeItem(draftKey);previous=snapshot();info.textContent='Автокопия удалена';for(const b of extras.children)if(b.textContent==='Восстановить черновик')b.remove()});
 function saveDraft(){
  const data=snapshot();if(data===previous)return;
  try{localStorage.setItem(draftKey,data);previous=data;info.textContent='Черновик сохранён в этом браузере · без файла вложения'}
  catch{info.textContent='Недостаточно места для автокопии'}
 }
 setInterval(saveDraft,1500);window.addEventListener('pagehide',saveDraft);
}catch{info.textContent='Браузер заблокировал автосохранение'}
