// Only observed and validated model actions enter this view. No client-side model calls.
(() => {
  'use strict';
  const el=id=>document.getElementById(id);
  const feed='https://raw.githubusercontent.com/Luminousyyh/Sentifox/agent-feed/latest.json';
  const field=el('peer-graph'), slider=el('peer-index'), status=el('peer-status');
  const num=n=>n.toLocaleString('en-US'), label=n=>'A'+String(n).padStart(2,'0');
  const when=ts=>new Date(ts*1000).toISOString().slice(0,19).replace('T',' ')+' UTC';
  const inProgress=s=>['proposing','reviewing'].includes(s);
  let data, pos=0, follow=true, objectURL, timer, reading=false, pinned=null;
  function svg(tag,attrs,text) {
    const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);
    if(text!==undefined)node.textContent=text;
    return node;
  }
  function text(id,value){el(id).textContent=value;}
  function graph(events,latest) {
    field.replaceChildren();
    const n=data?.intended||0;
    if(!n||!events.length){
      field.append(svg('text',{x:310,y:198,'text-anchor':'middle',fill:'#637169','font-size':18},'等待有效的模型决策'));
      return;
    }
    const coords=[], invited=new Map(), accepted=new Set(), acted=new Set();
    const count=Math.min(68,n);
    for(let i=0;i<count;i++){
      const ring=i%3, j=Math.floor(i/3), slots=Math.ceil((count-ring)/3);
      const theta=(j+.3*ring)*Math.PI*2/slots-Math.PI/2;
      coords.push([310+Math.cos(theta)*[288,211,139][ring],190+Math.sin(theta)*[168,122,74][ring]]);
    }
    for(const e of events){
      if(e.state!=='ok')continue;
      acted.add(e.agent);
      if(e.phase===1)invited.set(e.agent,e.peer);
      if(e.phase===2&&e.peer!==e.agent)accepted.add(e.peer);
    }
    const hot = pinned ?? latest.agent;
    const joinedIds=new Set([...accepted,...[...accepted].map(a=>invited.get(a))]);
    for(const [a,b] of invited){
      if(!coords[a]||!coords[b])continue;
      const verified=accepted.has(a), selected=hot===a||hot===b;
      const [x,y]=coords[a], [u,v]=coords[b], dx=u-x,dy=v-y;
      const bend=invited.get(b)===a?.14:.052;
      const d='M'+x+','+y+' Q'+((x+u)/2+dy*bend)+','+((y+v)/2-dx*bend)+' '+u+','+v;
      const color=verified?'#147e72':'#db6830';
      const opacity=selected?1:pinned!==null?.08:verified?.73:.35;
      field.append(svg('path',{d,fill:'none',stroke:color,'stroke-width':selected?3.6:verified?2.2:1.4,opacity}));
      if(selected)field.append(svg('path',{d,fill:'none',stroke:'#fff8eb','stroke-width':2,class:'peer-pulse'}));
    }
    for(const [i,[x,y]] of coords.entries()){
      const group=svg('g',{transform:'translate('+x+' '+y+')',role:'button',tabindex:0,
        'aria-label':label(i)+' '+data.modules[i]});
      const active=acted.has(i), joined=joinedIds.has(i);
      const color=i===hot?'#1f2926':joined?'#128373':active?'#ef7840':'#ebece6';
      if(i===hot)group.append(svg('circle',{r:20,fill:'#e8e4d8'}));
      group.append(svg('circle',{r:i===hot?15:11.8,fill:color,stroke:'#fffdf7','stroke-width':1.65}));
      group.append(svg('text',{y:3.8,'text-anchor':'middle','font-size':11.5,fill:!active&&i!==hot?'#61665d':'white'},String(i).padStart(2,'0')));
      group.append(svg('title',{},data.modules[i]));
      const select=()=>{
        pinned=pinned===i?null:i;
        const idx=data.events.findLastIndex(e=>e.agent===i);
        if(idx>=0&&pinned!==null){pos=idx+1;follow=false;}
        render();
        if(pinned!==null)field.querySelectorAll('g')[i]?.focus({preventScroll:true});
      };
      group.onclick=select;
      group.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select();}};
      field.append(group);
    }
    const own=events.filter(e=>e.agent===hot&&e.state==='ok');
    const desc=own.map(e=>e.phase===1?'邀请 '+label(e.peer):e.peer===hot?'自检':'接单 '+label(e.peer));
    text('peer-note',label(hot)+' · '+data.modules[hot]+' · '+(desc.join(' / ')||'尚无有效决策'));
  }
  function render() {
    if(!data?.events.length){graph([],null);return;}
    const log=data.events;
    if(follow)pos=log.length;
    pos=Math.max(1,Math.min(pos,log.length));
    const item=log[pos-1];
    text('peer-n',num(data.agents));
    text('peer-api',data.valid+' / '+data.attempts);
    text('peer-accepted',data.accepted+' / '+data.sent);
    text('peer-pass',data.verified+' / '+data.accepted);
    text('peer-groups',data.teams.length);
    el('action-view').hidden=false;slider.max=log.length;slider.value=pos;
    slider.style.setProperty('--progress',100*(pos-1)/Math.max(1,log.length-1)+'%');
    text('peer-pos',pos+' / '+log.length);el('peer-back').disabled=pos<=1;el('peer-next').disabled=pos>=log.length;
    const choice=item.state!=='ok'?'请求未通过校验 · '+item.state:
      (item.phase===1?'邀请 '+label(item.peer):item.peer===item.agent?'未收到邀请，自检':'接受 '+label(item.peer)+' 的邀请')+
      ' · '+data.modules[item.phase===1?item.agent:item.peer]+' · 回答 '+item.count+'，校验值 '+item.expected;
    text('peer-event',(follow?'最新记录':'检查记录')+'　'+label(item.agent)+'　'+choice);
    text('peer-foot',when(item.at)+' · '+item.ms+' ms · '+(item.receipt?'回执摘要 '+item.receipt:'无有效回执')+
        '　|　全程已知用量 '+num(data.input)+' 输入 / '+num(data.output)+' 输出 token');
    graph(log.slice(0,pos),item);
  }
  function check(s) {
    if(!s || s.schema!==1||!Array.isArray(s.events))return false;
    if(s.status==='waiting')return !s.events.length;
    return ['proposing','reviewing','complete','partial','stopped'].includes(s.status)&&
      Number.isSafeInteger(s.intended)&&s.intended>0&&s.intended<=68&&s.events.length===s.attempts&&
      s.modules.length===s.intended&&s.events.every(e=>Number.isInteger(e.agent)&&e.agent>=0&&e.agent<s.intended&&
      (e.state!=='ok'||(Number.isInteger(e.peer)&&e.peer>=0&&e.peer<s.intended)));
  }
  function update(s,local) {
    if(!check(s))throw Error('bad trace');
    if(data?.updated&&(!s.updated||s.updated<data.updated))return;
    if(data?.run!==s.run){follow=true;pinned=null;}
    data=s;
    const stale=inProgress(s.status)&&Date.now()/1000-s.updated>100;
    const titles={waiting:'尚未开始',proposing:'正在邀请',reviewing:'正在复核',complete:'本次运行已结束',partial:'已结束 · '+(s.attempts-s.valid)+' 条无效',stopped:'已停止'};
    status.classList.toggle('live',inProgress(s.status)&&!stale&&!local);
    status.textContent=stale?'更新超时':titles[s.status];
    text('source-health',s.updated? (local?'已保存快照 · ':'')+'运行 '+s.run+' · '+when(s.updated)+'　'+
      (inProgress(s.status)?'约每 15 秒检查更新':'页面不会触发付费调用'):'等待首批 API 回执。');
    if(s.updated) {
      if(objectURL)URL.revokeObjectURL(objectURL);
      objectURL=URL.createObjectURL(new Blob([JSON.stringify(s,null,2)],{type:'application/json'}));
      el('save-feed').href=objectURL;el('save-feed').hidden=false;
    }
    render();
  }
  async function read(url){
    const response=await fetch(url,{cache:'no-store',credentials:'omit',signal:AbortSignal.timeout(9500)});
    if(!response.ok)throw Error('unavailable');
    return await response.json();
  }
  async function refresh() {
    clearTimeout(timer);
    if(reading||document.hidden)return;
    reading=true;el('follow-feed').disabled=true;
    try{
      // A raw CDN response can be older than the latest committed measurement.
      const slot=Math.floor(Date.now()/15000);
      const snapshot=await read(feed+'?slot='+slot);
      update(snapshot,false);
      if(inProgress(snapshot.status)||snapshot.status==='waiting') {
        try{
          const record=await read('https://api.github.com/repos/Luminousyyh/Sentifox/contents/latest.json?ref=agent-feed&slot='+Math.floor(slot/4));
          if(record.encoding==='base64')update(JSON.parse(atob(record.content)),false);
        }catch { /* Keep the validated raw snapshot when the public API is unavailable. */ }
      }
    }catch {
      if(!data) {
        try{update(await read('run.json'),true);}
        catch{status.textContent='暂时无法连接';text('source-health','没有可验证的运行记录。请稍后刷新。');}
      }else if(inProgress(data.status)||data.status==='waiting'){
        status.textContent='更新中断';status.classList.remove('live');
      }
    }finally{
      reading=false;el('follow-feed').disabled=false;
      timer=setTimeout(refresh,!data||inProgress(data.status)||data.status==='waiting'?15000:120000);
    }
  }
  function seek(n){pinned=null;pos=n;follow=false;render();}
  slider.oninput=()=>seek(Number(slider.value));
  el('peer-back').onclick=()=>seek(pos-1);
  el('peer-next').onclick=()=>seek(pos+1);
  el('peer-latest').onclick=()=>{pinned=null;follow=true;render();};
  el('follow-feed').onclick=refresh;
  document.addEventListener('visibilitychange',refresh);
  if(location.protocol==='file:'){status.textContent='请通过 HTTP 访问';graph([],null);}
  else {
    read('run.json?v=675ad971527d').then(s=>{if(!data||s.updated>(data.updated||0))update(s,true);}).catch(()=>{});
    refresh();
  }
})();
