'use strict';
const $ = id => document.getElementById(id);
const {frames,results,median,success} = experiment;
const format = n => n.toLocaleString('en-US');
let index = 0;
let moving = !matchMedia('(prefers-reduced-motion: reduce)').matches;
let running = moving;
let timer;
function render() {
  const [teams,hands,done,total,event] = frames[index];
  $('teams').textContent = format(teams);
  $('hands').textContent = format(hands);
  $('done').textContent = format(done)+' / '+format(total);
  $('job').textContent = event ? '#'+event[0] : '—';
  $('edge').textContent = event ? event[1]+' → '+event[2] : '暂无样本';
  $('tick').textContent = String(index+1).padStart(3,'0')+' / 100';
  $('step').value = index+1;
  $('step').style.setProperty('--progress', (index/99*100)+'%');
  if (!moving) paint(0);
}
function toggle(flag) {
  running = flag;
  clearInterval(timer);
  if (running) timer = setInterval(() => {
    if (!document.hidden) {index = (index+1)%frames.length;render();}
  }, 640);
  $('play').textContent = running ? 'Ⅱ' : '▶';
  $('play').setAttribute('aria-label', running ? '暂停回放' : '播放回放');
}
$('play').onclick = () => toggle(!running);
$('step').oninput = e => {toggle(false);index = +e.target.value-1;render();};
$('reset').onclick = () => {index=0;render();toggle(true);};
const menu = [...document.querySelectorAll('.menu button')];
const labels = ['独立完成','固定团队','本地协商','模型代表'];
const rows = labels.map(name => {
  const row = document.createElement('div');row.className='row';
  row.innerHTML='<span>'+name+'</span><div class="base"><div class="bar"></div></div><span></span>';
  $('bars').append(row);return row;
});
function compare(b) {
  menu.forEach(x => x.setAttribute('aria-pressed',x===b));
  results[b.dataset.key].forEach((n,i) => {
    rows[i].querySelector('.bar').style.width=n+'%';
    rows[i].lastElementChild.textContent=n.toFixed(3)+'%';
  });
}
menu.forEach(b => b.onclick=()=>compare(b));compare(menu[0]);
$('time').textContent=median.toFixed(3)+' s';
$('rate').textContent=success.toFixed(2)+'%';
function commands(web) {
  $('cli').setAttribute('aria-pressed', !web);$('web').setAttribute('aria-pressed',web);
  $('code').textContent = ['git clone https://github.com/Luminousyyh/Sentifox.git','cd Sentifox',
    web ? 'python -m pip install -e ".[web]"' : 'python -m pip install -e .',
    web ? 'python -m streamlit run app.py' : 'python -m sentifox swarm run --agents 100000 --steps 100 --seed 42 --offline'].join('\n');
}
$('web').onclick=()=>commands(true);$('cli').onclick=()=>commands(false);commands(false);
$('copy').onclick=async()=>{
  try {await navigator.clipboard.writeText($('code').textContent);$('copy').textContent='已复制 ✓';}
  catch {const range=document.createRange();range.selectNodeContents($('code'));getSelection().removeAllRanges();getSelection().addRange(range);$('copy').textContent='已选中，请复制';}
  setTimeout(()=>$('copy').textContent='复制命令',2100);
};

// A hand-drawn, symmetric triangulation. The layout is illustrative.
// Event IDs determine which paths light up, never which agents are adjacent.
const canvas=$('fox'), ctx=canvas.getContext('2d');
const V=[[0,-126],[65,-117],[166,-203],[159,-77],[178,-14],[227,50],[151,91],[93,132],[0,183],[0,139],[31,118],[61,39],[102,14],[144,12],[100,-53],[0,-26],[60,-30],[85,-78],[145,-157],[144,-84],[103,65],[0,162],[47,85],[89,26],[66,8],[0,74],[194,47],[140,64],[114,-2],[123,33],[0,111]];
const colors=['#fa6929','#f9994c','#f7b05d','#ee4a1b','#d94318','#ae3519','#fce2bd','#fff1d6','#ffc581','#302b24','#79301b'];
const faces=[
  [2,1,17,0],[2,17,18,1],[18,17,19,10],[18,19,3,4],[18,3,2,3],[17,19,14,5],[3,19,14,0],[3,14,4,3],
  [0,1,17,1],[0,17,16,0],[0,16,15,2],[16,17,14,3],[16,14,28,4],[14,4,28,0],[4,13,28,4],[4,5,13,0],
  [13,5,26,3],[26,5,6,2],[26,6,27,8],[27,6,7,7],[27,7,20,6],[20,7,22,7],[7,8,10,6],[7,10,22,7],
  [8,21,10,8],[21,9,10,7],[9,30,10,1],[10,30,22,0],[30,25,22,3],[25,11,22,0],[22,11,20,2],
  [15,16,24,0],[15,24,11,1],[15,11,25,0],[24,16,28,0],[24,28,12,4],[28,12,13,3],
  [12,13,29,1],[13,29,26,2],[26,29,27,6],[29,20,27,7],[29,12,23,6],[29,23,20,7],
  [24,12,23,9],[24,23,11,5],[11,23,20,8]
];
const linkSet=new Set(), edges=[];
for(const [a,b,c] of faces)for(const [i,j] of [[a,b],[b,c],[c,a]]){
  const key=[i,j].sort().join('-');if(!linkSet.has(key)){linkSet.add(key);edges.push([i,j]);}
}
let rng=734;
function rand(){rng=(rng*16807)%2147483647;return rng/2147483647;}
const dust=Array.from({length:145},()=>[rand()*568-284,rand()*422-219,rand()*2+.3,rand()*6]);
function path(points,fill,line,width=1) {
  ctx.beginPath();ctx.moveTo(...points[0]);
  points.slice(1).forEach(p=>ctx.lineTo(...p));
  if(fill){ctx.closePath();ctx.fillStyle=fill;ctx.fill();}
  if(line){ctx.lineWidth=width;ctx.strokeStyle=line;ctx.stroke();}
}
function dot(x,y,r,c){ctx.fillStyle=c;ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fill();}
let px=0,py=0,dx=0,dy=0,raf,last=0;
canvas.onpointermove=e=>{const box=canvas.getBoundingClientRect();dx=((e.clientX-box.left)/box.width-.5)*30;dy=((e.clientY-box.top)/box.height-.5)*24;};
canvas.onpointerleave=()=>{dx=dy=0;};
function paint(t){
  const w=canvas.width,h=canvas.height;
  const zoom=Math.min(w/590,h/490);
  ctx.setTransform(zoom,0,0,zoom,w/2,h/2);
  ctx.clearRect(-w/zoom,-h/zoom,2*w/zoom,2*h/zoom);
  px+=((moving?dx:0)-px)*.08;py+=((moving?dy:0)-py)*.08;
  ctx.save();ctx.translate(px*.45,py*.45+Math.sin(t*.8)*3);
  for(const r of [199,233]){
    ctx.beginPath();ctx.ellipse(0,-6,r,r*.88,-.28,0,2*Math.PI);ctx.strokeStyle='#a89b803d';ctx.lineWidth=1;ctx.setLineDash(r===199?[3,6]:[]);ctx.stroke();
  }
  ctx.setLineDash([]);
  for(const [x,y,r,s] of dust)dot(x+3*Math.cos(t+s),y+4*Math.sin(t+s),r,'#e26c2d75');
  for(const s of [1,-1]){
    ctx.save();ctx.scale(s,1);
    const points=V.map(([x,y],i)=>[x+(1-x/230)*px*.85*s,y+(1-Math.abs(y)/220)*py*.9+(x>135?2.5*Math.sin(t+i):0)]);
    for(const [a,b,c,k] of faces)path([points[a],points[b],points[c]],colors[k],colors[k],1.15);
    const pulse=(frames[index][4]?.[0]||index)%edges.length;
    edges.forEach(([i,j],l)=>{
      const a=points[i],b=points[j];
      path([a,b],null,'#fff5db69',.75);
      if((l+pulse)%8===0) {
        const f=(t*.45+l*.19)%1;
        dot(a[0]+(b[0]-a[0])*f,a[1]+(b[1]-a[1])*f,2.1,'#fff4c9');
      }
    });
    points.forEach(([x,y],i)=>{if(i!==12&&i!==23){dot(x,y,i%3===0?3.1:2,'#fff5e1');dot(x,y,1.3,'#d76c36');}});
    path([[px*.85,161], [px*.85+21,143],[px*.85,141]],'#28251e','#28251e');
    ctx.restore();
  }
  ctx.restore();
}
function animate(ms){
  if(!moving)return;
  if(ms-last>32 && !document.hidden && canvas.getBoundingClientRect().bottom>0){paint(ms/1000);last=ms;}
  raf=requestAnimationFrame(animate);
}
function motion(){
  cancelAnimationFrame(raf);
  $('motion').setAttribute('aria-pressed',!moving);$('motion').textContent=moving?'暂停动效':'开启动效';
  if(moving)raf=requestAnimationFrame(animate);else paint(0);
}
$('motion').onclick=()=>{moving=!moving;motion();};
new ResizeObserver(()=>{const dpr=Math.min(devicePixelRatio,2);canvas.width=canvas.clientWidth*dpr;canvas.height=canvas.clientHeight*dpr;paint(0);}).observe(canvas);
render();toggle(running);motion();
