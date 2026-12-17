// Read-only exploration. No model credentials or model endpoint in the browser.
(() => {
  'use strict';
  const el=k=>document.getElementById('ev-'+k),put=(k,t)=>{el(k).textContent=t;};
  const f=n=>n.toLocaleString('en-US');
  const percent=(n,d)=>d?(n*100/d).toFixed(2)+'%':'—';
  const nr=a=>'#'+String(a).padStart(5,'0');
  const total=row=>row.reduce((a,b)=>a+b,0);
  const N=100000;
  const tabs=Array.from(el('tabs').querySelectorAll('button'));
  let audit,rows,sorted,locationOf,orders,modules,groups,incoming,approved,at=0,largest=0,issue=0;
  let interval=null,focus=null,loading=false;
  const offsets=['+1','−1','+33,333','−25,000'];
  function chart(key){
    const r=audit.post64,rows=[r.all,r.equal,r.matched][key];
    tabs.forEach((b,i)=>b.setAttribute('aria-pressed',key===i));
    el('bars').innerHTML=rows.map((n,i)=>{
      const d=key===2?r.unique[i]:total(rows);
      return '<div class="ev-bar"><span>'+('ABCD'[i])+'  '+offsets[i]+'</span><div><b style="width:'+percent(n,d)+'"></b></div><span>'+percent(n,d)+'</span></div>';
    }).join('');
    put('note',key===2?'唯一重合度最高的人位于该位置时，模型选中他的比例。各位置样本数依次为 '+r.unique.map(f).join('、')+'。':
      (key===1?'四名候选人的模块重合数相同':'所有有效邀请')+'，共 '+f(total(rows))+' 条。每根条形显示该位置获选的份额。');
  }
  function patterns(s){
    audit=s;
    const r=s.post64;
    if(s.responded){
      document.getElementById('sf-coverage').textContent=f(s.responded)+' 个身份至少取得一次模型回执，'+f(s.active)+' 个身份至少有一次格式有效的决定。两轮均有效的身份有 '+f(s.both)+' 个。';
    }
    put('summary','剔除调整提示前的 64 次请求后，有 '+f(r.n)+' 条有效邀请。其中 '+percent(r.optimal,r.n)+' 选中了重合度最高的候选人之一。按相同候选集等概率抽取，期望为 '+percent(r.uniform_quarters,4*r.n)+'。四人并列时，C 和 D 合计获得 '+percent(r.equal[2]+r.equal[3],total(r.equal))+' 的邀请。');
    chart(0);tabs.forEach((b,i)=>b.onclick=()=>chart(i));
    if(s.largest&&s.changes){
      el('network').hidden=false;
      const recipients=N-s.inbox[0], expected=s.uniform_inboxes_256/256;
      put('inboxes',f(s.valid[0])+' 份邀请送达 '+f(recipients)+' 名不同的收件人。如果同一批发起人各自独立地在四个候选人中等概率选择，预期约有 '+f(Math.round(expected))+' 人收到邀请。这是数学参照值。');
      put('reviews',f(s.inbox[1])+' 人只收到一份邀请，'+f(recipients-s.inbox[1])+' 人有多份邀请可选。'+f(s.accepted)+' 次接单形成 '+f(s.teams)+' 个协作组，包含 '+f(s.mutual)+' 对互相复核的成员。'+f(s.changes[1])+' 份原答案有误而复核正确，另有 '+f(s.changes[2])+' 份原答案正确而复核出错。');
      const bins=[2,3,4,5,6].map(n=>[n,Object.entries(s.sizes).reduce((x,[k,v])=>x+(Math.min(+k,6)===n?v:0),0)]);
      el('groups').innerHTML=bins.map(([n,v])=>'<div class="ev-bar"><span>'+n+(n===6?' 人以上':' 人')+'</span><div><b style="width:'+percent(v,s.teams)+'"></b></div><span>'+f(v)+' 组</span></div>').join('');
      put('sizes','最大协作组有 '+s.largest+' 名成员。一个身份至多发出一份邀请、接下一份任务，协作关系受这两项限制。');
    }
    document.getElementById('evidence-run').hidden=false;
    put('message',f(s.count)+' 条 · 只在浏览器中读取，不会调用模型');
    const link=document.createElement('a');
    link.href='#ev-log';link.textContent='查阅每条决定 ↓';
    document.querySelector('.sf-foot').prepend(link);
  }
  async function read(url){
    const r=await fetch(url);
    if(!r.ok)throw Error('data unavailable');
    return r;
  }
  function index(lines){
    if(lines.shift()!=='id,phase,actor,state,target,answer,expected,inp,out,hit,ts,latency,receipt'||lines.length!==audit.count)throw Error('invalid trace length');
    incoming=Array.from({length:N},()=>[]);
    approved=new Int32Array(N).fill(-1);
    const graph=Array.from({length:N},()=>[]);
    rows=lines.map((line,id)=>{
      const c=line.split(',');
      if(+c[0]!==id||+c[2]!==id%N||+c[1]!==1+Math.floor(id/N))throw Error('invalid sequence');
      const a=+c[2],b=+c[4],ok=c[3]==='ok';
      if(ok){
        if(!Number.isInteger(b)||b<0||b>=N)throw Error('unknown peer');
        if(id<N)incoming[b].push(a);
        else if(a!==b){
          if(!incoming[a].includes(b))throw Error('unmatched');
          approved[b]=a;graph[a].push(b);graph[b].push(a);
        }
      }
      return {a,b,ok,y:+c[5],expected:+c[6],ts:+c[10],ms:+c[11],state:c[3],receipt:c[12]};
    });
    groups=Array(N);
    for(let a=0;a<N;a++){
      if(groups[a])continue;
      const g=[a];groups[a]=g;
      for(const v of g)for(const w of graph[v])if(!groups[w]){groups[w]=g;g.push(w);}
      if(g.length>groups[largest].length)largest=a;
    }
    if(groups[largest].length!==audit.largest&&audit.largest)throw Error('inconsistent component sizes');
    sorted=Array.from({length:rows.length},(_,i)=>i).sort((j,k)=>rows[j].ts-rows[k].ts||j-k);
    locationOf=new Int32Array(rows.length);
    sorted.forEach((id,j)=>locationOf[id]=j);
    const buckets=164, bins=[new Uint32Array(buckets),new Uint32Array(buckets)];
    for(const id of sorted){
      const x=Math.floor((rows[id].ts-audit.first)*buckets/(audit.last-audit.first+1));
      bins[+(id>=N)][x]++;
    }
    const peak=Math.max(...bins[0].map((n,i)=>n+bins[1][i]));
    let svg='';
    for(let j=0;j<buckets;j++){
      let y=110;
      for(let k=0;k<2;k++){
        const h=105*bins[k][j]/peak;y-=h;
        svg+='<rect x="'+(j*5)+'" y="'+y+'" width="4" height="'+h+'" fill="'+(k?'#16776c':'#dc6a37')+'"/>';
      }
    }
    el('chart').innerHTML=svg;
    el('range').max=sorted.length-1;
  }
  const link=a=>'<button data-who="'+a+'">'+nr(a)+'</button>';
  function entry(i){
    const r=rows[i];
    if(!r)return '待处理';
    if(!r.ok)return r.state==='network'?'网络异常，未取得回执':r.state==='invalid'?'响应格式无效或截断':'未获有效决定';
    const action=i<N?'邀请 '+link(r.b):r.a===r.b?'无邀请，自检':'接下 '+link(r.b)+' 的任务，原答案 '+rows[r.b].y;
    return action+'　'+(i>=N&&r.a!==r.b?'复算':'答案')+' '+r.y+(r.y===r.expected?' ✓':'，正确值 '+r.expected);
  }
  function detail(a){
    if(a===focus)return;
    focus=a;el('id').value=a;put('owner',nr(a));
    const g=groups[a],job=orders.subarray(4*a,4*a+4);
    put('members',(g.length===1?'未成组':f(g.length)+' 人协作组')+' · 收到 '+incoming[a].length+' 份邀请');
    put('files',Array.from(job,i=>modules[i][0]).join('　·　'));
    const sum=k=>Array.from(job,i=>modules[i][k]).reduce((x,y)=>x+y,0);
    let content='<div>同步函数 '+sum(1)+'　+　异步函数 '+sum(2)+'　=　'+(sum(1)+sum(2))+'</div>';
    for(const id of [a,N+a]){
      const r=rows[id];
      if(r)content+='<div><button data-step="'+id+'">'+(id<N?'第一轮':'第二轮')+' ↗</button> '+entry(id)+'<small>'+(r.receipt?'回执摘要 '+r.receipt:'无回执')+'</small></div>';
    }
    const reply=approved[a];
    content+='<div>我的邀请　'+(reply>=0?'由 '+link(reply)+' 接下':rows[a]?.ok?'未获接单':'未发出有效邀请')+'</div>';
    el('steps').innerHTML=content;
    const origin=g.find(x=>!rows[N+x]?.ok||rows[N+x].b===x)??Math.min(...g);
    const chain=new Set();
    let v=origin;
    while(v>=0&&!chain.has(v)){
      chain.add(v);v=approved[v];
    }
    const ordered=Array.from(chain);
    if(v>=0)ordered.push(v);
    el('links').innerHTML='<span>发起人 → 接单人</span>'+(g.length>1?ordered.map(x=>x===a?'<b>'+nr(x)+'</b>':link(x)).join('<i aria-hidden="true"></i>'):'无跨身份接单');
  }
  function seek(j){
    at=Math.max(0,Math.min(sorted.length-1,j));
    const i=sorted[at],r=rows[i],frac=(r.ts-audit.first)/Math.max(1,audit.last-audit.first);
    el('range').value=at;el('range').style.setProperty('--progress',at*100/(sorted.length-1)+'%');
    el('pin').style.left=(100*frac)+'%';
    put('time',new Date(r.ts*1000).toLocaleString('zh-CN',{hour12:false}));put('count',f(at+1)+' / '+f(rows.length));
    el('action').innerHTML=(i<N?'首轮 · ':'次轮 · ')+nr(r.a)+'　'+entry(i)+'　'+r.ms+' ms';
    detail(r.a);
  }
  function stop(){clearInterval(interval);interval=null;put('play','回看');}
  function go(a){
    if(!Number.isInteger(a)||a<0||a>=N)return;
    stop();seek(locationOf[a]);
  }
  async function load(){
    if(rows?.length===audit.count&&sorted)return;
    if(loading)return;
    loading=true;el('load').disabled=true;put('message','读取并核对公开记录…');
    try{
      const [data,jobs,info]=await Promise.all([
        read('evidence/decisions.csv.gz').then(r=>r.arrayBuffer()),
        read('orders.bin').then(r=>r.arrayBuffer()),read('modules.json').then(r=>r.json())
      ]);
      const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),x=>x.toString(16).padStart(2,'0')).join('');
      if(digest!==audit.sha256)throw Error('checksum');
      const csv=await new Response(new Blob([data]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
      orders=new Uint8Array(jobs);modules=info;
      index(csv.trimEnd().split('\n'));
      el('browser').hidden=false;el('load').hidden=true;
      put('message','已核对文件哈希 · 橙色为首轮，绿色为次轮。柱高表示等长时段内的请求处理数。');
      put('hash','CSV.GZ · SHA-256　'+digest);
      seek(sorted.length-1);
    }catch(e){
      rows=null;sorted=null;
      put('message','当前浏览器无法核对明细，请下载 CSV.GZ 后使用离线核验工具。');
    }finally{loading=false;el('load').disabled=false;}
  }
  el('load').onclick=load;
  el('form').onsubmit=e=>{e.preventDefault();go(el('id').valueAsNumber);};
  el('chain').onclick=()=>go(largest);
  el('compare').onclick=()=>{
    stop();
    for(let j=0;j<N;j++){
      issue=(issue+1)%N;
      const reviewer=approved[issue];
      if(reviewer!==-1&&rows[issue].y!==rows[N+reviewer].y){
        seek(locationOf[N+reviewer]);break;
      }
    }
  };
  el('error').onclick=()=>{
    stop();
    for(let j=0;j<rows.length;j++){
      issue=(issue+1)%rows.length;
      if(!rows[issue].ok){seek(locationOf[issue]);break;}
    }
  };
  el('browser').addEventListener('click',e=>{
    const b=e.target.closest('button');
    if(!b)return;
    if(b.hasAttribute('data-who'))go(+b.dataset.who);
    if(b.hasAttribute('data-step')){stop();seek(locationOf[+b.dataset.step]);}
  });
  el('range').oninput=e=>{stop();seek(+e.target.value);};
  el('prev').onclick=()=>{stop();seek(at-1);};
  el('next').onclick=()=>{stop();seek(at+1);};
  el('end').onclick=()=>{stop();seek(sorted.length-1);};
  el('play').onclick=()=>{
    if(interval)return stop();
    if(at>=sorted.length-1)seek(0);
    put('play','暂停');
    const start=performance.now(), first=rows[sorted[at]].ts;
    interval=setInterval(()=>{
      const t=first+Math.floor((performance.now()-start)/1000*90);
      let i=at;
      while(i+1<sorted.length&&rows[sorted[i+1]].ts<=t)i++;
      if(i!==at)seek(i);
      if(at===sorted.length-1)stop();
    },320);
  };
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();});
  const jump=document.createElement('button');
  jump.className='ev-jump';jump.hidden=true;
  document.getElementById('sf-picked').after(jump);
  document.addEventListener('sf-agent',e=>{
    if(!audit)return;
    const a=e.detail;
    jump.hidden=false;jump.textContent='追踪 '+nr(a)+' 的两轮决定 ↓';
    jump.onclick=async()=>{
      await load();
      if(sorted)go(a);
      el('log').scrollIntoView({block:'start'});
    };
  });
  read('evidence/audit.json').then(r=>r.json()).then(patterns).catch(()=>{});
})();
