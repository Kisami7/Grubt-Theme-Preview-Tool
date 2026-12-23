#!/usr/bin/env python3
# Usage: python3 grub-preview.py /path/to/themes
import json, os, sys, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

PAGE = r'''<!doctype html>
<meta charset="utf-8">
<title>GRUB theme preview</title>
<meta name="claude:search" content="Preview GRUB2 boot menu themes in the browser without a virtual machine. Pick a themes folder to see each theme drawn on screen and check for theme.txt errors that stop it loading.">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<style>
:root{color-scheme:light;--bg:#e9ebee;--fg:#17191d;--bad:#b3261e;--warn:#7a5300;box-sizing:border-box;padding:env(safe-area-inset-top,0) 0 env(safe-area-inset-bottom,0)}
@media(prefers-color-scheme:dark){:root:not([data-theme=light]){color-scheme:dark;--bg:#181a1f;--fg:#e6e7ea;--bad:#ff8a80;--warn:#f0c36a}}
:root[data-theme=dark]{color-scheme:dark;--bg:#181a1f;--fg:#e6e7ea;--bad:#ff8a80;--warn:#f0c36a}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
main{max-width:1100px;margin:auto;padding:16px}
h1{font-size:20px;margin:0 0 12px}
.bar{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:12px}
canvas#s{width:100%;background:#000;display:block;outline-offset:3px}
li{margin:4px 0;overflow-wrap:anywhere}.bad{color:var(--bad)}.warn{color:var(--warn)}
canvas:fullscreen{object-fit:contain}pre{overflow-x:auto}
</style>
<main>
<h1>GRUB theme preview</h1>
<div class="bar">
<button id="open">Open folder</button><input type="file" id="dir" webkitdirectory hidden><button id="ref" disabled>Refresh (R)</button><label><input type="checkbox" id="auto"> Auto-refresh</label>
<select id="pick" aria-label="Theme"></select>
<select id="res" aria-label="Resolution"><option>1920x1080<option>1366x768<option>1280x720<option>1024x768<option>800x600<option>640x480<option>2560x1440</select><button id="full">Full screen (F)</button><button id="shot">Save screenshot</button><label>Seconds left <input type="range" id="time" min="0" max="10" value="5"></label>
</div>
<canvas id="s" tabindex="0" width="1920" height="1080" aria-label="Boot menu preview, arrow keys move the selection"></canvas>
<p id="verdict">Drag your themes folder (or one theme) onto the page, or click Open folder.</p>
<ul id="log"></ul><pre id="code"></pre><details><summary>Menu entries</summary><p>One per line: name | icon name</p><textarea id="ents" rows="7" cols="42"></textarea></details>
</main>
<script>
const $=i=>document.getElementById(i),cv=$('s'),cx=cv.getContext('2d');
let ENTRIES=[['Ubuntu','ubuntu'],['Advanced options for Ubuntu','submenu'],['Windows Boot Manager','windows'],['Arch Linux','arch'],['UEFI Firmware Settings','uefi-firmware']];
let files=new Map,T=null,sel=0,job=0,source=null,last='',busy=false;

function color(v){
 v=v.trim();let m;
 if(/^#([\da-f]{3}|[\da-f]{6}|[\da-f]{8})$/i.test(v))return v;
 if(m=v.match(/^(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*(\d+))?$/))return `rgba(${m[1]},${m[2]},${m[3]},${(m[4]??255)/255})`;
 return /^[a-z]+$/i.test(v)&&CSS.supports('color',v)?v:null;
}
// "50%-240" style values
function spec(v){
 let p=0,a=0,s=v;
 while(s){const m=s.match(/^([+-]*)\s*(0x[\da-f]+|\d+)(%?)/i);if(!m)return null;
  const n=Number(m[2])*((m[1].split('-').length-1)%2?-1:1);m[3]?p+=n/100:a+=n;s=s.slice(m[0].length)}
 return{p,a};
}
const join=(d,p)=>{const o=[];for(const x of (d+p).split('/'))x==='..'?o.pop():x&&x!=='.'&&o.push(x);return o.join('/')};

const KNOWN={label:'text font color align visible',image:'file',progress_bar:'fg_color bg_color border_color bar_style highlight_style highlight_overlay text text_color font show_text visible',circular_progress:'center_bitmap tick_bitmap num_ticks ticks_disappear start_angle visible',boot_menu:'item_font selected_item_font item_color selected_item_color icon_width icon_height item_height item_padding item_icon_space item_spacing menu_pixmap_style item_pixmap_style selected_item_pixmap_style scrollbar scrollbar_frame scrollbar_thumb scrollbar_thumb_overlay scrollbar_width scrollbar_slice scrollbar_left_pad scrollbar_right_pad scrollbar_top_pad scrollbar_bottom_pad max_items_shown visible'};
// Mirrors grub-core/gfxmenu/theme_loader.c
function parse(src){
 let i=0;const g={},root={type:'canvas',p:{},kids:[]},notes=[];
 const line=()=>src.slice(0,i).split('\n').length;
 const die=m=>{throw Error(`theme.txt line ${line()}: ${m}`)};
 const ws=()=>{while(' \t\r\n\f'.includes(src[i]??'x'))i++};
 const eol=()=>{const n=src.indexOf('\n',i);i=n<0?src.length:n+1};
 const id=()=>{ws();const m=/[\w-]*/y;m.lastIndex=i;const s=m.exec(src)[0];i+=s.length;return s};
 const expr=()=>{ws();let s=i,e;
  if(src[i]==='"'){e=src.indexOf('"',++s);if(e<0){notes.push(`line ${line()}: a quote is never closed, so it swallows the rest of the file`);e=src.length}i=e+1;return src.slice(s,e)}
  if(src[i]==='('){e=src.indexOf(')',i);i=e<0?src.length:e+1;return src.slice(s,i)}
  if(i>=src.length)die('a value is expected');
  while(i<src.length&&!' \t\r\n\f'.includes(src[i]))i++;return src.slice(s,i)};
 const obj=parent=>{
  const type=id();if(!type)return;
  if(!/^(label|image|vbox|hbox|canvas|progress_bar|circular_progress|boot_menu)$/.test(type))die(`unknown object type "${type}"`);
  const o={type,p:{},kids:[],line:line()};parent.kids.push(o);ws();
  if(src[i++]!=='{')die(`expected { after ${type}`);
  while(i<src.length){ws();
   if(src[i]==='}'){i++;return}
   if(src[i]==='#'){eol();continue}
   if(src[i]==='+'){i++;if(!/box|canvas/.test(type)||type==='boot_menu')die(`${type} can't contain other objects`);obj(o);continue}
   if(i>=src.length)break;
   const k=id();if(!k)die(`property name expected, found "${src[i]}"`);
   ws();if(src[i++]!=='=')die(`expected = after "${k}"`);
   const v=expr();
   if(/^(left|top|width|height)$/.test(k)){if(!(o.p[k]=spec(v)))die(`bad number "${v}" for ${k}`)}
   else{if(KNOWN[type]&&!(KNOWN[type]+' id').split(' ').includes(k))notes.push(`line ${line()}: "${k}" isn't a ${type} property I know, so GRUB will likely ignore it`);
    if(/color$/.test(k)&&!color(v))die(`invalid color "${v}"`);o.p[k]=v}
  }
  notes.push(`${type} starting near line ${o.line} has no closing }`);
 };
 const G=/^(title-(font|color|text)|message-(font|color|bg-color)|terminal-(font|box|border|left|top|width|height)|desktop-(color|image(-scale-method|-h-align|-v-align)?))$/;
 while(i<src.length){
  if(src[i]==='#'){eol();continue}
  ws();if(i>=src.length)break;
  if(src[i]==='+'){i++;obj(root);continue}
  const k=id();if(!k){notes.push(`line ${line()}: GRUB silently skips this line`);eol();continue}
  ws();if(src[i++]!==':')die(`missing : after "${k}"`);
  ws();if(src[i]!=='"')die(`value of "${k}" must be in double quotes`);
  const v=expr();
  if(!G.test(k))die(`unknown property "${k}"`);
  if(/color$/.test(k)&&!color(v))die(`invalid color "${v}"`);
  const E={'desktop-image-scale-method':'stretch crop padding fitwidth fitheight','desktop-image-h-align':'left center right','desktop-image-v-align':'top center bottom'}[k];
  if(E&&!E.split(' ').includes(v))die(`${k} can't be "${v}" (use ${E})`);
  g[k]=v;
 }
 return{g,root,notes};
}

async function loadImage(f){
 const b=new Uint8Array(await f.arrayBuffer()),ext=f.name.split('.').pop().toLowerCase();
 if(ext==='png'){if(b[0]!==137||b[1]!==80)throw'not really a PNG';if(b[28])throw'interlaced PNG, GRUB cannot read it'}
 else if(/^jpe?g$/.test(ext)){if(b[0]!==255||b[1]!==216)throw'not really a JPEG';
  for(let i=2;i<b.length-4&&b[i]===255;i+=2+(b[i+2]<<8|b[i+3])){if(b[i+1]===194)throw'progressive JPEG, GRUB cannot read it';if(b[i+1]===218)break}}
 else if(ext==='tga')return tga(b);
 else throw'GRUB only reads .png, .jpg, .jpeg and .tga';
 return createImageBitmap(f);
}
function tga(b){
 const type=b[2],w=b[12]|b[13]<<8,h=b[14]|b[15]<<8,n=b[16]/8;
 if(![2,10].includes(type)||![3,4].includes(n))throw'unsupported TGA type (needs 24 or 32-bit true color)';
 const c=Object.assign(document.createElement('canvas'),{width:w,height:h}),d=c.getContext('2d').createImageData(w,h);
 let i=18+b[0],run=0,rle=false,px;
 for(let k=0;k<w*h;k++){
  if(type===10&&!run){const x=b[i++];rle=x>127;run=(x&127)+1;px=-1}
  let at=i;if(type===10&&rle){if(px<0){px=i;i+=n}at=px}else i+=n;
  run&&run--;
  const y=k/w|0;d.data.set([b[at+2],b[at+1],b[at],n===4?b[at+3]:255],((b[17]&32?y:h-1-y)*w+k%w)*4);
 }
 c.getContext('2d').putImageData(d,0,0);return c;
}
async function loadFont(f){
 const buf=await f.arrayBuffer(),v=new DataView(buf),F={v,g:new Map,asc:0,desc:0};
 const tag=o=>String.fromCharCode(...new Uint8Array(buf,o,4));
 for(let o=0;o+8<=buf.byteLength;){const t=tag(o),n=v.getUint32(o+4);o+=8;
  if(t==='DATA')break;
  if(t==='NAME')F.name=new TextDecoder().decode(new Uint8Array(buf,o,n)).replace(/\0/g,'');
  if(t==='ASCE')F.asc=v.getUint16(o);if(t==='DESC')F.desc=v.getUint16(o);
  if(t==='CHIX')for(let k=o;k<o+n;k+=9)F.g.set(v.getUint32(k),v.getUint32(k+5));
  o+=n}
 return F;
}

async function load(dir){
 const me=++job,t={dir,img:{},fonts:{},notes:[]};
 T=null;let src='';
 try{
  src=await files.get(dir+'theme.txt').text();
  Object.assign(t,parse(src));
  const bad={};
  for(const[path,f]of files){if(!path.startsWith(dir))continue;const rel=path.slice(dir.length);
   if(/\.(png|jpe?g|tga)$/i.test(rel))try{t.img[path]=await loadImage(f)}catch(e){bad[path]=typeof e==='string'?e:'image is damaged'}
   if(/^(f\/)?[^/]+\.pf2$/i.test(rel)){const F=await loadFont(f);t.fonts[F.name]=F}}
  const need=(v,what)=>{const p=join(dir,v);
   if(bad[p])throw Error(`${what} "${v}": ${bad[p]}`);
   if(!t.img[p])throw Error(`${what} "${v}" was not found (names are case-sensitive)`)};
  if(t.g['desktop-image'])need(t.g['desktop-image'],'desktop-image');
  const walk=(o)=>{const p=o.p;
   if(o.type==='image'&&p.file)need(p.file,'image');
   for(const[k,v]of Object.entries(p)){
    if(/_style$|pixmap_style$/.test(k)&&k!=='bar_style_'){if(!v.includes('*'))throw Error(`${k} "${v}" needs a * in the name`);
     if(!Object.keys(t.img).some(n=>n.startsWith(join(dir,v.split('*')[0]))))t.notes.push(`${k} "${v}" matches no images`)}
    if(/font$/.test(k)&&v!=='inherit'&&!t.fonts[v])t.notes.push(`font "${v}" isn't among this theme's .pf2 files, so a fallback may be used`)}
   o.kids.forEach(walk)};
  walk(t.root);
  for(const[k,v]of Object.entries(t.g)){
   if(k.endsWith('font')&&!t.fonts[v])t.notes.push(`font "${v}" isn't among this theme's .pf2 files`);
   if(k==='terminal-box'&&!v.includes('*'))throw Error('terminal-box needs a * in the name')}
  if(me!==job)return;
  T=t;report(true,[...new Set(t.notes)]);draw();
 }catch(e){if(me!==job)return;report(false,[e.message]);draw();
  const n=+e.message.match(/line (\d+)/)?.[1];if(n)$('code').textContent=src.split('\n').map((l,k)=>(k+1===n?'> ':'  ')+(k+1)+'  '+l).slice(Math.max(0,n-3),n+1).join('\n')}
}
function report(ok,list){
 $('code').textContent='';
 $('verdict').textContent=ok?(list.length?'Should display, with warnings:':'Should display. No problems found.'):'Will not display. GRUB would fall back to its plain text menu.';
 $('verdict').className=ok?(list.length?'warn':''):'bad';
 $('log').replaceChildren(...list.map(s=>Object.assign(document.createElement('li'),{textContent:s})));
}

function width(s,F){if(!F){cx.font='16px monospace';return cx.measureText(s).width}
 let w=0;for(const c of s){const o=F.g.get(c.codePointAt(0));if(o!=null)w+=F.v.getInt16(o+8)}return w}
const height=F=>F?F.asc+F.desc:18;
function text(s,x,y,F,col){ // y is the top of the line
 cx.fillStyle=col;
 if(!F){cx.font='16px monospace';cx.textBaseline='top';return cx.fillText(s,x,y)}
 for(const c of s){let o=F.g.get(c.codePointAt(0));if(o==null)continue;const v=F.v,w=v.getUint16(o),h=v.getUint16(o+2);
  const gx=x+v.getInt16(o+4),gy=y+F.asc-h-v.getInt16(o+6);
  for(let k=0;k<w*h;k++)if(v.getUint8(o+10+(k>>3))&128>>k%8)cx.fillRect(gx+k%w,gy+(k/w|0),1,1);
  x+=v.getInt16(o+8)}
}
const image=v=>v&&T.img[join(T.dir,v)];
function box(pattern){
 const s={};if(pattern)for(const k of 'c nw n ne e se s sw w'.split(' '))s[k]=image(pattern.replace('*',k));
 const l=s.w?.width||0,t=s.n?.height||0,r=s.e?.width||0,b=s.s?.height||0;
 return{l,t,r,b,draw(x,y,w,h){const d=(i,...a)=>i&&a[2]>0&&a[3]>0&&cx.drawImage(i,...a);
  d(s.c,x,y,w,h);d(s.n,x,y-t,w,t);d(s.s,x,y+h,w,b);d(s.w,x-l,y,l,h);d(s.e,x+w,y,r,h);
  d(s.nw,x-l,y-t,l,t);d(s.ne,x+w,y-t,r,t);d(s.sw,x-l,y+h,l,b);d(s.se,x+w,y+h,r,b)}};
}
function size(o){const p=o.p,F=T.fonts[p.font],im=o.type==='image'&&image(p.file);
 if(im)return[im.width,im.height];
 if(o.type==='label')return[width(p.text||'',F),height(F)];
 if(o.type==='boot_menu')return[300,200];
 if(/box$/.test(o.type)){const s=o.kids.map(k=>dims(k,0,0)),v=o.type==='vbox';
  return[v?Math.max(0,...s.map(a=>a[0])):s.reduce((n,a)=>n+a[0],0),v?s.reduce((n,a)=>n+a[1],0):Math.max(0,...s.map(a=>a[1]))]}
 return[200,o.type==='circular_progress'?200:24];
}
function dims(o,W,H){const s=size(o),f=(v,t,d)=>v?Math.round(v.p*t+v.a):d;return[f(o.p.width,W,s[0]),f(o.p.height,H,s[1])]}

function node(o,x,y,w,h){
 const p=o.p,F=T.fonts[p.font],timer=p.id==='__timeout__';
 const str=(p.text||'').replace('@TIMEOUT_NOTIFICATION_SHORT@','%ds').replace(/@TIMEOUT_NOTIFICATION_(MIDDLE|LONG)@/,'Booting in %d s').replace(/@KEYMAP_\w+@/,'Enter: boot   E: edit   C: command line').replace('%d',$('time').value);
 const done=1-$('time').value/10;
 const centred=(s,f,col)=>text(s,x+(w-width(s,f))/2,y+(h-height(f))/2,f,col);
 if(o.type==='label'){const free=w-width(str,F);text(str,x+(p.align==='center'?free/2:p.align==='right'?free:0),y,F,color(p.color||'#000'))}
 if(o.type==='image'&&image(p.file))cx.drawImage(image(p.file),x,y,w,h);
 if(o.type==='progress_bar'){
  if(p.bar_style){const a=box(p.bar_style),b=box(p.highlight_style),iw=w-a.l-a.r,ih=h-a.t-a.b;a.draw(x+a.l,y+a.t,iw,ih);b.draw(x+a.l+b.l,y+a.t+b.t,iw*done-b.l-b.r,ih-b.t-b.b)}
  else{cx.fillStyle=color(p.bg_color||'#808080');cx.fillRect(x,y,w,h);cx.fillStyle=color(p.fg_color||'#c0c0c0');cx.fillRect(x,y,w*done,h);cx.strokeStyle=color(p.border_color||'#000');cx.strokeRect(x+.5,y+.5,w-1,h-1)}
  if(str&&p.show_text!=='false')centred(str,F,color(p.text_color||'#000'))}
 if(o.type==='circular_progress'){const c=image(p.center_bitmap),t=image(p.tick_bitmap),n=+p.num_ticks||64;
  if(c)cx.drawImage(c,x+(w-c.width)/2,y+(h-c.height)/2);
  if(t)for(let k=0;k<n*done;k++){const a=k/n*2*Math.PI-Math.PI/2,r=Math.min(w,h)/2-t.width/2;cx.drawImage(t,x+w/2+Math.cos(a)*r-t.width/2,y+h/2+Math.sin(a)*r-t.height/2)}}
 if(o.type==='boot_menu'){
  const n=(k,d)=>p[k]!=null?parseInt(p[k])||0:d;
  const IH=n('item_height',42),pad=n('item_padding',14),gap=n('item_spacing',16),iw=n('icon_width',32),ih=n('icon_height',32),sp=n('item_icon_space',4);
  const m=box(p.menu_pixmap_style),it=box(p.item_pixmap_style),se=box(p.selected_item_pixmap_style);
  m.draw(x+m.l,y+m.t,w-m.l-m.r,h-m.t-m.b);
  cx.save();cx.beginPath();cx.rect(x,y,w,h);cx.clip();
  let top=y+m.t+pad+Math.max(it.t,se.t);const left=x+m.l+pad+Math.max(it.l,se.l),inner=w-m.l-m.r-2*pad-Math.max(it.l,se.l)-Math.max(it.r,se.r);
  ENTRIES.forEach(([name,cls],k)=>{const on=k===sel;(on?se:it).draw(left,top,inner,IH);
   const ic=image(`icons/${cls}.png`);if(ic)cx.drawImage(ic,left,top+(IH-ih)/2,iw,ih);
   const f=T.fonts[on&&p.selected_item_font&&p.selected_item_font!=='inherit'?p.selected_item_font:p.item_font];
   text(name,left+iw+sp,top+(IH-height(f))/2,f,color((on&&p.selected_item_color)||p.item_color||'#000'));
   top+=IH+gap});
  cx.restore()}
 let off=0;
 for(const k of o.kids){const[cw,ch]=dims(k,w,h),at=(v,t)=>v?Math.round(v.p*t+v.a):0;
  if(o.type==='vbox'){node(k,x,y+off,cw,ch);off+=ch}
  else if(o.type==='hbox'){node(k,x+off,y,cw,ch);off+=cw}
  else node(k,x+at(k.p.left,w),y+at(k.p.top,h),cw,ch)}
}
function draw(){
 const[W,H]=$('res').value.split('x').map(Number);cv.width=W;cv.height=H;
 if(!T){cx.fillStyle='#000';cx.fillRect(0,0,W,H);return}
 const g=T.g,bg=image(g['desktop-image']);
 cx.fillStyle=color(g['desktop-color']||'#000');cx.fillRect(0,0,W,H);
 if(bg){const m=g['desktop-image-scale-method']||'stretch';
  if(m==='stretch')cx.drawImage(bg,0,0,W,H);
  else{const s=m==='padding'?1:m==='fitwidth'?W/bg.width:m==='fitheight'?H/bg.height:Math.max(W/bg.width,H/bg.height);
   const q={left:0,top:0,center:.5,right:1,bottom:1};
   cx.drawImage(bg,(W-bg.width*s)*q[g['desktop-image-h-align']||'center'],(H-bg.height*s)*q[g['desktop-image-v-align']||'center'],bg.width*s,bg.height*s)}}
 const title=g['title-text']??'GRUB Boot Menu',F=T.fonts[g['title-font']];
 text(title,(W-width(title,F))/2,40,F,color(g['title-color']||'#fff'));
 node(T.root,0,0,W,H);
}
function show(){
 const cur=$('pick').value,themes=[...files.keys()].filter(p=>p.endsWith('/theme.txt')).sort();
 $('pick').replaceChildren(...themes.map(p=>new Option(p.slice(0,-10),p.slice(0,-9))));
 if(themes.includes(cur+'theme.txt'))$('pick').value=cur;
 if(themes.length)load($('pick').value);
 else{job++;T=null;draw();report(false,['No file named theme.txt in that folder.'])}
}
async function fromHandle(h,pre,out=new Map){
 for await(const c of h.values())c.kind==='file'?out.set(pre+c.name,await c.getFile()):await fromHandle(c,pre+c.name+'/',out);
 return out;
}
async function fromEntry(e,pre='',out=new Map){
 if(e.isFile)out.set(pre+e.name,await new Promise((r,j)=>e.file(r,j)));
 else{const rd=e.createReader();let list;
  while((list=await new Promise((r,j)=>rd.readEntries(r,j))).length)for(const c of list)await fromEntry(c,pre+e.name+'/',out)}
 return out;
}
async function scan(force){
 if(!source||busy)return;busy=true;
 try{const m=await source(),sig=[...m].map(([p,f])=>p+f.size+':'+f.lastModified).join();
  if(force||sig!==last){last=sig;files=m;show()}}
 catch(e){last='';job++;T=null;draw();report(false,[`Couldn't re-read the folder (${e.name}).`])}
 finally{busy=false}
}
function use(fn){source=fn;$('ref').disabled=false;scan(true)}
$('open').onclick=async()=>{
 if(!window.showDirectoryPicker)return $('dir').click();
 try{const h=await showDirectoryPicker();use(()=>fromHandle(h,h.name+'/'))}catch(e){if(e.name!=='AbortError')$('dir').click()}
};
$('dir').onchange=e=>{
 files=new Map([...e.target.files].map(f=>[f.webkitRelativePath,f]));e.target.value='';
 source=null;$('ref').disabled=true;show();
 $('log').insertAdjacentHTML('beforeend','<li>To use Refresh, drag the folder onto the page instead.</li>');
};
document.ondragover=e=>e.preventDefault();
document.ondrop=async e=>{
 e.preventDefault();const it=e.dataTransfer.items[0];if(!it)return;
 if(it.getAsFileSystemHandle){const h=await it.getAsFileSystemHandle();if(h?.kind==='directory')use(()=>fromHandle(h,h.name+'/'))}
 else{const en=it.webkitGetAsEntry();if(en?.isDirectory)use(()=>fromEntry(en))}
};
const save=(k,v)=>{try{localStorage.setItem('gtp-'+k,v)}catch{}},get=k=>{try{return localStorage.getItem('gtp-'+k)}catch{return null}};
function entries(){
 const l=$('ents').value.split('\n').filter(x=>x.trim()).map(x=>x.split('|').map(y=>y.trim()));
 ENTRIES=l.map(([n,c])=>[n,c||'']);sel=Math.max(0,Math.min(sel,ENTRIES.length-1));
}
$('ents').value=get('ents')??ENTRIES.map(x=>x.join(' | ')).join('\n');entries();
$('res').value=get('res')||'1920x1080';$('auto').checked=get('auto')==='1';
$('ents').oninput=()=>{save('ents',$('ents').value);entries();draw()};
$('pick').onchange=e=>{sel=0;load(e.target.value)};
$('res').onchange=()=>{save('res',$('res').value);draw()};
$('time').oninput=draw;
$('auto').onchange=()=>save('auto',$('auto').checked?'1':'0');
$('ref').onclick=()=>scan(true);
const full=()=>document.fullscreenElement?document.exitFullscreen():cv.requestFullscreen();
$('full').onclick=full;
$('shot').onclick=()=>cv.toBlob(b=>{const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='grub-preview.png';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)});
document.onkeydown=e=>{
 if(e.ctrlKey||e.metaKey||e.altKey||/TEXTAREA|SELECT/.test(e.target.tagName)||e.target.type==='range')return;
 const d={ArrowDown:1,ArrowUp:-1}[e.key],k=e.key.toLowerCase();
 if(d&&ENTRIES.length){e.preventDefault();sel=(sel+d+ENTRIES.length)%ENTRIES.length;draw()}
 if(k==='r')scan(true);if(k==='f')full();
};
setInterval(()=>{if($('auto').checked&&!document.hidden)scan(false)},1500);
draw();
const cache=new Map;
async function fromServer(){
 const out=new Map,seen=new Set;
 for(const[p,size,mt]of await(await fetch('/list',{cache:'no-store'})).json()){
  const key=p+'|'+size+'|'+mt;seen.add(key);let f=cache.get(key);
  if(!f){const r=await fetch('/file?p='+encodeURIComponent(p));if(!r.ok)continue;
   f=new File([await r.blob()],p.split('/').pop(),{lastModified:mt});cache.set(key,f)}
  out.set(p,f)}
 for(const k of cache.keys())if(!seen.has(k))cache.delete(k);
 return out;
}
if(location.protocol.startsWith('http')){
 $('open').hidden=true;document.ondrop=e=>e.preventDefault();
 $('auto').checked=get('auto')!=='0';use(fromServer);
}
</script>
'''

found = [d for d in sys.argv[1:2] or ['/boot/grub/themes', '/boot/grub2/themes', '/usr/share/grub/themes'] if os.path.isdir(d)]
if not found:
    sys.exit('Folder not found. Usage: python3 grub-preview.py /path/to/themes')
ROOT = os.path.abspath(found[0])
NAME = os.path.basename(ROOT) or 'themes'
TYPES = ('.txt', '.png', '.jpg', '.jpeg', '.tga', '.pf2')

def listing():
    out = []
    for folder, _, files in os.walk(ROOT):
        for f in files:
            if f.lower().endswith(TYPES):
                full = os.path.join(folder, f)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                out.append([NAME + '/' + os.path.relpath(full, ROOT), st.st_size, st.st_mtime_ns // 1000000])
    return out

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, kind):
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # refuse requests that did not come to this machine by its local name
        if self.headers.get('Host', '').split(':')[0] not in ('127.0.0.1', 'localhost'):
            return self.send_error(403)
        url = urlsplit(self.path)
        if url.path == '/':
            return self.reply(PAGE.encode(), 'text/html; charset=utf-8')
        if url.path == '/list':
            return self.reply(json.dumps(listing()).encode(), 'application/json')
        if url.path == '/file':
            rel = parse_qs(url.query).get('p', [''])[0][len(NAME) + 1:]
            full = os.path.normpath(os.path.join(ROOT, rel))
            if full.startswith(os.path.join(ROOT, '')) and full.lower().endswith(TYPES):
                try:
                    with open(full, 'rb') as f:
                        return self.reply(f.read(), 'application/octet-stream')
                except OSError:
                    pass
        self.send_error(404)

server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
address = 'http://127.0.0.1:%d/' % server.server_port
print('Previewing', ROOT, 'at', address, '(Ctrl+C to stop)', flush=True)
webbrowser.open(address)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
