(() => {
  'use strict';
  const $ = id => document.getElementById('sf-'+id);
  const put = (id,v) => {$(id).textContent=v;};
  const f = n => n.toLocaleString('en-US');
  const stamp = t => new Date(t*1000).toLocaleString('zh-CN',{hour12:false});
  const quant = ['等待决定','已发出邀请','已完成自检','已接受复核','最近一轮异常'];
  const colors = [[220,220,208],[234,121,61],[144,134,184],[22,119,108],[173,39,50]];
  let data, modules, orders, timer, busy=false, pos=0, picked=null, visible=true;
  const reduced = matchMedia('(prefers-reduced-motion:reduce)');
  let playing=!reduced.matches;
  const ids = a => Array.from(orders.subarray(4*a,4*a+4));
  const nr = a => '#'+String(a).padStart(5,'0');
  const sum = (a,k) => ids(a).reduce((v,i)=>v+modules[i][k],0);
  const peer = a => [1,-1,33333,-25000].map(i=>(a+i+100000)%100000);
  const txt=(x,y,s,size=14,style='') => '<text text-anchor="middle" x="'+x+'" y="'+y+'" font-size="'+size+'" style="'+style+'">'+s+'</text>';
  function draw() {
    if(!data?.recent.length||!orders)return;
    const rows=data.recent;
    pos=(pos+rows.length)%rows.length;
    const [phase,actor,target,y,t,ts,ms,previous]=rows[pos];
    const review=phase===2, self=actor===target;
    const owner=review?target:actor, selected=review?actor:target;
    const set=ids(owner);
    const accent=review?'#16776c':'#d4531b';
    const title=self?'无人邀请 · 自检':review?'接受复核':'发出邀请';
    put('label',title+'　/　'+nr(actor));put('when',stamp(ts).split(' ').pop()+' · '+ms+' ms');
    let art='';
    const peers=peer(owner);
    // For self-checks the graph shows the closed inbox, never a fabricated edge.
    if(self){
      art='<path d="M186 130C300 130 320 40 398 110S315 235 271 160" fill="none" stroke="#c1c6bc" stroke-width="2"/>'+
        txt(358,119,'收件箱为空',19)+txt(358,153,'自行核验',18);
    }else{
      peers.forEach((b,i)=>{
        const chosen=b===selected, h=36+66*i;
        const d='M183 132 C250 132 265 '+h+' 337 '+h;
        const common=set.filter(c=>ids(b).includes(c)).length;
        art+='<path d="'+d+'" stroke="'+(chosen?accent:'#bfbeaf')+'" stroke-width="'+(chosen?3:1.2)+'" fill="none"/>';
        if(chosen)art+='<path d="'+d+'" fill="none" stroke="#fffaf2" stroke-width="2.3" class="sf-dash"/><path d="M326 '+(h-5)+' l11 5 -11 5Z" fill="'+accent+'"/>';
        art+='<rect x="338" y="'+(h-24)+'" width="167" height="48" rx="9" fill="'+(chosen?(review?'#d9eee8':'#ffdfc9'):'#faf9f4')+'" stroke="'+(chosen?accent:'#d8d6ca')+'"/>'+
          txt(393,h+5,nr(b),17,chosen?'font-weight:bold':'')+txt(465,h+4,'重合 '+common,14);
      });
    }
    art+='<rect x="7" y="64" width="176" height="138" rx="12" fill="#fffefa" stroke="#c7c6b9"/>'+
      txt(95,92,'任务 '+nr(owner),18,'font-weight:bold')+txt(95,118,'同步 + 异步',14)+
      txt(95,149,sum(owner,1)+' + '+sum(owner,2),23)+txt(95,180,'程序核验 '+t,15)+
      txt(95,233,'4 个源码模块',14);
    $('choice').innerHTML=art;
    const msg=(self?nr(actor)+' 自检得到 '+y:review?nr(actor)+' 接受了 '+nr(owner)+' 的邀请，复算得 '+y+'，原答案为 '+previous:nr(owner)+' 选择了 '+nr(selected)+'，提交的答案为 '+y)+'。'+(y===t?'本次答案正确。':'本次答案有误。');
    put('explain',msg);
    $('choice').setAttribute('aria-label',msg+' 任务来自 '+set.map(i=>modules[i][0]).join('、'));
    put('index',(pos+1)+' / '+rows.length+' 条样本');
    $('choice').classList.toggle('hold',!playing);
    $('play').setAttribute('aria-pressed',String(playing));put('play',playing?'暂停浏览':'继续浏览');
  }
  function select(a){
    if(!data||!orders)return;
    picked=Math.max(0,Math.min(99999,a));
    put('picked',nr(picked)+' · '+quant[+data.grid[picked]]+' · '+ids(picked).map(i=>modules[i][0].split('/').pop()).join(' / '));
  }
  $('grid').onclick=e=>{
    const b=$('grid').getBoundingClientRect();
    select(Math.floor((e.clientY-b.top)/b.height*250)*400+Math.floor((e.clientX-b.left)/b.width*400));
    if(picked!==null)document.dispatchEvent(new CustomEvent('sf-agent',{detail:picked}));
  };
  $('grid').onkeydown=e=>{
    const d={ArrowLeft:-1,ArrowRight:1,ArrowUp:-400,ArrowDown:400}[e.key];
    if(d){e.preventDefault();select((picked??0)+d);}
    if(e.key==='Enter'&&picked!==null)document.dispatchEvent(new CustomEvent('sf-agent',{detail:picked}));
  };
  function setStatus(){
    if(!data)return;
    const stale=Date.now()-data.updated*1000>185000;
    const active=['proposing','reviewing'].includes(data.status);
    const title=data.status==='complete'?'两轮已结束':active?(stale?'更新延迟 · 上次记录':data.status==='proposing'?'第一轮 · 选择复核人':'第二轮 · 接单与复核'):'已暂停 · '+data.status;
    put('status',title);put('stamp','记录更新于 '+stamp(data.updated)+'（本地时间）　·　'+(active?'约每分钟读取一次，发布和缓存可能延迟。':'已保存的实验记录。')+'  每个身份每轮最多一次请求，失败不补发。');
  }
  function display(s){
    if(s.schema!==2||s.n!==100000||s.model!=='deepseek-flash'||s.plan!=='f1344d575c9362d94cdbef3d3ee6c21a30eb35cd4f7bb9f18f8ff3a7c1eddcff'||
      !/^[0-4]{100000}$/.test(s.grid)||s.booked>200000||s.settled+s.pending!==s.booked||
      s.valid[0]+s.valid[1]!==s.settled-s.errors||s.accepted+s.selfchecks!==s.valid[1]||
      s.active+s.both!==s.valid[0]+s.valid[1]||!s.recent.every(r=>r.length===8&&r.every(v=>v===null||Number.isSafeInteger(v))))throw Error('invalid data');
    if(data&&(data.updated>s.updated||data.settled>s.settled))return;
    data=s;setStatus();
    put('requests',f(s.settled)+' / 200,000 请求已处理');
    $('fill').style.clipPath='inset(0 '+(100-s.settled/2000)+'% 0 0)';
    for(const [field,n] of Object.entries({active:s.active,invites:s.valid[0],accept:s.accepted,verified:s.verified,teams:s.teams}))put(field,f(n));
    const ratio=i=>s.valid[i]?f(s.correct[i])+' / '+f(s.valid[i]):'—';
    $('detail').innerHTML=[['首轮算对 / 有效',ratio(0)],['次轮算对 / 有效',ratio(1)],['两轮均有效的身份',f(s.both)],['无人邀请时自检',f(s.selfchecks)],['有回执 / 异常决策',f(s.receipts)+' / '+f(s.errors)],['已预留待结算',f(s.pending)],['组内成员 / 最大组',f(s.members)+' / '+f(s.largest)]].map(([k,v])=>'<dt>'+k+'</dt><dd>'+v+'</dd>').join('');
    const ctx=$('grid').getContext('2d'), image=ctx.createImageData(400,250);
    for(let j=0;j<100000;j++){
      image.data.set(colors[s.grid[j]],j*4);image.data[j*4+3]=255;
    }
    ctx.putImageData(image,0,0);
    if(picked!==null)select(picked);
    if(s.status==='complete')pos=Math.max(0,s.recent.findIndex(([phase,a,b])=>phase===2&&a!==b));
    else if(playing)pos=0;
    draw();
  }
  async function get(url,raw=false){
    const r=await fetch(url,{cache:'no-store',credentials:'omit',headers:raw?{Accept:'application/vnd.github.raw+json'}:{},signal:AbortSignal.timeout(10500)});
    if(!r.ok)throw Error('Unavailable');
    const value=await r.json();
    return value.encoding==='base64'?JSON.parse(atob(value.content)):value;
  }
  async function refresh(){
    if(busy||document.hidden)return;
    busy=true;clearTimeout(timer);$('refresh').disabled=true;
    try{
      if(!data)try{display(await get('cohort.json'));}catch{}
      if(data?.status!=='complete'){
        const slot=Math.floor(Date.now()/75000);
        try{display(await get('https://api.github.com/repos/Luminousyyh/Sentifox/contents/latest.json?ref=cohort-feed&slot='+slot,true));}
        catch{display(await get('https://raw.githubusercontent.com/Luminousyyh/Sentifox/cohort-feed/latest.json?slot='+slot));}
      }
    }catch{if(!data)put('status','暂时无法读取记录');}
    finally{
      busy=false;$('refresh').disabled=false;setStatus();
      if(data?.status!=='complete')timer=setTimeout(refresh,75000);
    }
  }
  $('refresh').onclick=refresh;
  $('play').onclick=()=>{playing=!playing;draw();};
  $('prev').onclick=()=>{playing=false;pos--;draw();};
  $('next').onclick=()=>{playing=false;pos++;draw();};
  new IntersectionObserver(([e])=>{visible=e.isIntersecting;}).observe($('choice'));
  reduced.onchange=()=>{playing=!reduced.matches;draw();};
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
  setInterval(()=>{if(visible&&playing&&!document.hidden){pos++;draw();}},5200);
  Promise.all([get('modules.json'),fetch('orders.bin').then(r=>r.arrayBuffer())]).then(([m,b])=>{
    if(b.byteLength!==400000||m.length!==69)throw Error('Incomplete manifest');
    modules=m;orders=new Uint8Array(b);draw();
  }).catch(()=>put('explain','任务目录暂时不可用，仍可查看下方统计。'));
  refresh();
})();
