// Real Ask Ubuntu observations. Geometry and motion encode the monthly aggregates.
(() => {
  'use strict';
  const get = id => document.getElementById(id), fmt = n => n.toLocaleString('en-US');
  const data = askUbuntu, last = data.length - 1, population = data[last].seen;
  const range = get('history-range'), map = get('map'), context = map.getContext('2d');
  const select = get('month-pick'), tip = get('map-tip'), play = get('timeline-play');
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const palette = ['#e95720','#197f78','#6970ad','#d09025','#4684af','#9b537a'];
  const hubs = [[300,179],[123,106],[518,245],[470,85],[167,285],[330,307]];
  const bounds = [[101,71],[101,85],[99,95],[111,67],[115,76],[64,46]];
  let index = Number(range.value), grid = false, running = !reduce.matches;
  let nodes = [], links = [], timer = 0, active = true, speed = 1, picked = -1;
  let previous = 0, raf = 0, presence, loading = false, error = false, pinned = null;
  const peak = Math.max(...data.map(row => row.total));
  const bars = data.map((row, i) => {
    select.add(new Option(row.month,String(i)));
    const bar = document.createElement('i');
    bar.style.height = 100*row.total/peak+'%';
    if(!row.total)bar.style.opacity='0';
    get('month-bars').append(bar);
    return bar;
  });
  const bitmap = document.createElement('canvas');
  bitmap.width = 520;
  bitmap.height = Math.ceil(population/bitmap.width);
  const buffer = bitmap.getContext('2d');
  const colors = [[235,235,228],[182,191,185],[23,121,116],[240,87,28]];
  function loadPresence() {
    if (loading || presence) return;
    loading = true; error = false;
    const script = document.createElement('script');
    script.src = 'presence.js?v=2';
    script.onload = () => {presence = monthlyPresence.map(s=>atob(s)); loading = false; refresh();};
    script.onerror = () => {loading = false; error = true; stop(); paint(0);get('account-stats').textContent='加载失败，请重新点选账号。';};
    document.head.append(script);
  }
  function layout() {
    const r = data[index], graph = r.graph;
    if(grid) {
      if(!presence) {loadPresence();return;}
      const bits = presence[index];
      const image = buffer.createImageData(bitmap.width,bitmap.height);
      for(let p=0;p<population;p++) {
        const seen = p < r.seen;
        const now = seen && (bits.charCodeAt(p>>3) & (1<<(p&7)));
        const c = colors[!seen?0:!now?1:p>=r.seen-r.new?3:2];
        image.data[p*4] = c[0];image.data[p*4+1] = c[1];image.data[p*4+2] = c[2];image.data[p*4+3]=255;
      }
      buffer.putImageData(image,0,0);
      return;
    }
    const count = hubs.map(()=>0), ordinal = hubs.map(()=>0);
    for(const [,group] of graph.nodes) count[group]++;
    nodes = graph.nodes.map(([id,g,degree],i)=>{
      const center = i<graph.hubs;
      const [x,y] = graph.hubs===1?[320,180]:hubs[g];
      const k=ordinal[g]++, angle = k*2.399963+g*1.65;
      const radial = center?0:.19+.82*Math.sqrt(k/Math.max(count[g]-1,1));
      const [rx,ry]=bounds[g];
      return {id,g,degree,center,color:palette[g],
        radius:center?10+Math.min(6,Math.log2(degree+1)*.69):2.5+Math.min(4.5,.45*Math.log2(degree)),
        x:x+Math.cos(angle)*rx*radial,y:y+Math.sin(angle)*ry*radial};
    });
    links = graph.links.map(([a,b,out,back],i)=>{
      const source=nodes[a], target=nodes[b];
      return {a,b,out,back,dense:target.center||source.g!==target.g,
        width:Math.min(3,.45+.4*Math.log2(out+back)),phase:i*.618};
    });
  }
  function disk(x,y,r,color) {
    context.beginPath();context.arc(x,y,r,0,2*Math.PI);context.fillStyle=color;context.fill();
  }
  function paint(t) {
    const c=context,w=map.width,h=map.height;
    if(!w||!h)return;
    c.setTransform(1,0,0,1,0,0);c.clearRect(0,0,w,h);
    if(grid && presence) {
      c.imageSmoothingEnabled = false;c.drawImage(bitmap,0,0,w,h);return;
    }
    c.setTransform(w/640,0,0,h/375,0,0);
    if(grid || !nodes.length) {
      c.textAlign='center';c.fillStyle='#414c46';c.font='20px sans-serif';
      c.fillText(grid?(error?'加载失败，请重新切换视图':'正在加载全量活跃数据…'):'这个月没有跨账号记录',320,182);
      return;
    }
    const time = reduce.matches?0:t;
    const points = nodes.map((n,i)=>[n.x+Math.cos(time*.65+i)*(!n.center?2:0),
      n.y+Math.sin(time*.65+i*1.13)*(!n.center?2:0)]);
    const near=new Set([picked]);
    for(const edge of links) {
      const {a,b,dense,width,phase,out,back}=edge;
      const [x,y]=points[a], [u,v]=points[b];
      const focus=a===picked||b===picked;
      if(focus){near.add(a);near.add(b);}
      const bend=dense?.115:.04, cx=(x+u)*.5+(v-y)*bend, cy=(y+v)*.5-(u-x)*bend;
      c.beginPath();c.moveTo(x,y);c.quadraticCurveTo(cx,cy,u,v);
      c.lineWidth=width+(focus?.85:0);
      c.strokeStyle=nodes[a].color+(focus?'dc':picked!==-1?'17':dense?'64':'79');
      c.stroke();
      if((picked===-1||focus) && (dense || focus || b%4===0) && !reduce.matches){
        const f=(time*(dense?.43:.61)+phase)%1;
        const q=out&&(!back||Math.floor(time*(dense?.43:.61)+phase)%2===0)?f:1-f,z=1-q;
        disk(z*z*x+2*z*q*cx+q*q*u,z*z*y+2*z*q*cy+q*q*v,dense?2.45:1.75,nodes[a].color);
      }
    }
    nodes.forEach((n,i)=>{
      const [x,y]=points[i];
      c.globalAlpha=picked===-1||near.has(i)?1:.26;
      if(n.center) {
        disk(x,y,n.radius+7+3*Math.sin(time*1.6+i),n.color+'19');
        disk(x,y,n.radius+2.5,'#fffefa');
      }
      if(i===picked)disk(x,y,n.radius+3,'#232b29');
      disk(x,y,n.radius,n.color);
      if(n.center) {
        c.fillStyle='#fff';c.font='bold 12px Code, monospace';c.textAlign='center';
        c.fillText(String.fromCharCode(65+i),x,y+4);
      }
      c.globalAlpha=1;
    });
  }
  function animate(stamp) {
    raf=0;
    if(!active||!running||document.hidden||grid||reduce.matches)return;
    if(stamp-previous>33){paint(stamp/1000);previous=stamp;}
    raf=requestAnimationFrame(animate);
  }
  function schedule() {
    clearTimeout(timer);cancelAnimationFrame(raf);
    play.textContent=running?'Ⅱ':'▶';
    play.setAttribute('aria-label',running?'暂停历史回放':'播放历史回放');
    if(running && active && !document.hidden) {
      // The early, sparse months remain available through the timeline and selector.
      timer=setTimeout(()=>{index=index===last?18:index+1;refresh();schedule();},3400/speed);
      raf=requestAnimationFrame(animate);
    }
  }
  function stop(){running=false;schedule();}
  function showAccount() {
    const box=get('account-record'), cells=get('account-track');
    box.hidden=pinned===null;
    if(box.hidden)return;
    get('account-title').textContent='图中序号 '+fmt(pinned+1);
    if(!presence) {
      get('account-stats').textContent='正在加载月度记录…';
      loadPresence();return;
    }
    if(cells.dataset.id!==String(pinned)) {
      cells.dataset.id=pinned;cells.replaceChildren();
      presence.forEach((bits,i)=>{
        const cell=document.createElement('button');
        const hit=(bits.charCodeAt(pinned>>3)&(1<<(pinned&7)))!==0;
        cell.classList.toggle('hit',hit);
        cell.title=data[i].month+(hit?' 有记录':' 无记录');
        cell.setAttribute('aria-label',cell.title);cell.onclick=()=>go(i);
        cells.append(cell);
      });
    }
    [...cells.children].forEach((b,i)=>b.setAttribute('aria-pressed',index===i));
    const n=data[index].graph.nodes.find(node=>node[0]===pinned);
    const current=n?'本月与 '+fmt(n[2])+' 个其他账号互动':cells.children[index].title;
    get('account-stats').textContent='首次出现 '+data.find(r=>r.seen>pinned).month+'　·　'+
      cells.querySelectorAll('.hit').length+' 个月有记录　·　'+current+'。点选下方色块跳转月份。';
  }
  get('account-close').onclick=()=>{pinned=null;tip.hidden=true;picked=-1;showAccount();paint(0);};
  function refresh() {
    const r=data[index];
    tip.hidden=true;picked=-1;
    range.value=index;select.value=index;
    range.setAttribute('aria-valuetext',r.month+'，'+r.total+' 条记录');
    get('period').textContent=r.month;
    get('previous').disabled=index===0;get('next').disabled=index===last;
    get('plot-date').textContent=r.month+'   /   UTC';
    bars.forEach((bar,i)=>bar.className=i===index?'here':i<index?'past':'');
    const metrics={'active-users':r.active,'total-events':r.total,'cross-events':r.cross,'seen-users':r.seen};
    Object.entries(metrics).forEach(([id,v])=>get(id).textContent=fmt(v));
    get('network').setAttribute('aria-pressed',!grid);
    get('population').setAttribute('aria-pressed',grid);
    get('plot-key').innerHTML=grid?
      '<span><i style="--key:#f0571c"></i>首次出现</span><span><i style="--key:#177974"></i>再次活跃</span><span><i style="--key:#b6bfb9"></i>当月无记录</span><span><i style="--key:#e2e2da"></i>尚未出现</span>':
      fmt(r.graph.nodes.length)+' 个抽样账号　·　'+fmt(r.graph.links.length)+' 对关系　·　点选查详情';
    get('chart-description').textContent=grid?
      '每格代表一个账号，按首次出现月份排列。小屏会缩放显示。柱高为当月记录数，统计覆盖全部账号。':
      '每月选取互动对象最多的六个账号，各取至多 36 名常互动对象。颜色区分中心，点的大小反映互动对象数。流动方向来自记录，位置和速度仅为示意。统计覆盖全部账号。';
    map.setAttribute('aria-label',r.month+'，'+(grid?fmt(population)+' 个账号活跃图':r.graph.nodes.length+' 个账号的互动样本')+'，本月活跃 '+fmt(r.active)+' 个账号');
    const numbers=[r.answers,r.question_comments,r.answer_comments];
    document.querySelectorAll('.type-row').forEach((row,i)=>{
      const pct=r.total?numbers[i]*100/r.total:0;
      row.querySelector('b').textContent=fmt(numbers[i]);
      row.querySelector('span').textContent=r.total?pct.toFixed(1)+'%':'—';
      document.querySelectorAll('.type-bar i')[i].style.width=pct+'%';
    });
    get('new-users').textContent=fmt(r.new)+' 个账号首次出现，'+fmt(r.active-r.new)+' 个账号在此前已有记录。';
    layout();showAccount();paint(performance.now()/1000);
  }
  function go(n){stop();index=Math.max(0,Math.min(last,n));refresh();}
  function inspect(e,lock) {
    const rect=map.getBoundingClientRect(), x=(e.clientX-rect.left)/rect.width,y=(e.clientY-rect.top)/rect.height;
    let text='', ordinal=null;
    picked=-1;
    if(grid && presence) {
      const p=Math.floor(y*bitmap.height)*bitmap.width+Math.floor(x*bitmap.width);
      if(p>=0 && p<population){
        const first=data.find(r=>r.seen>p).month;
        ordinal=p;
        const now=(presence[index].charCodeAt(p>>3) & (1<<(p&7)));
        text='图中序号 '+fmt(p+1)+'\n首次出现 '+first+'\n'+(now?'当月活跃':data[index].seen<=p?'尚未出现':'当月无记录');
      }
    } else if(!grid) {
      let dist=Infinity;
      nodes.forEach((n,i)=>{
        const d=Math.hypot(x*640-n.x,y*375-n.y);
        if(d<n.radius+11 && d<dist){picked=i;dist=d;}
      });
      if(picked>=0) {
        const n=nodes[picked];ordinal=n.id;
        text='图中序号 '+fmt(n.id+1)+'\n当月互动对象 '+fmt(n.degree)+' 个';
        const l=links.find(l=>l.b===picked&&l.a===n.g);
        if(l)text+='\n与中心 '+String.fromCharCode(65+n.g)+' 往来 '+fmt(l.out+l.back)+' 次';
      }
    }
    if(text&&lock){stop();pinned=ordinal;showAccount();}
    tip.hidden=!text;
    if(text){
      tip.textContent=text;
      tip.style.left=Math.max(2,Math.min(x*rect.width+11,rect.width-tip.offsetWidth-2))+'px';
      tip.style.top=Math.max(2,Math.min(y*rect.height+12,rect.height-tip.offsetHeight-2))+'px';
    }
    if(!grid)paint(performance.now()/1000);
  }
  map.addEventListener('pointermove',e=>{if(e.pointerType==='mouse')inspect(e,false);});
  map.addEventListener('click',e=>inspect(e,true));
  map.addEventListener('pointerleave',e=>{if(e.pointerType==='mouse'){tip.hidden=true;picked=-1;paint(0);}});
  get('previous').onclick=()=>go(index-1);get('next').onclick=()=>go(index+1);
  range.oninput=()=>go(+range.value);select.onchange=()=>go(+select.value);
  get('speed').onclick=e=>{speed=speed===1?2:speed===2?4:1;e.currentTarget.textContent=speed+'×';schedule();};
  play.onclick=()=>{running=!running;schedule();};
  get('network').onclick=()=>{grid=false;refresh();schedule();};
  get('population').onclick=()=>{grid=true;refresh();schedule();};
  new ResizeObserver(()=>{
    const scale=Math.min(devicePixelRatio,2);
    map.width=Math.max(1,Math.round(map.clientWidth*scale));map.height=Math.max(1,Math.round(map.clientHeight*scale));
    paint(0);
  }).observe(map);
  document.addEventListener('visibilitychange',schedule);
  new IntersectionObserver(([s])=>{active=s.isIntersecting;schedule();}).observe(get('atlas-stage'));
  reduce.addEventListener('change',()=>{if(reduce.matches)stop();paint(0);});
  refresh();schedule();
})();
