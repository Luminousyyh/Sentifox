(() => {
  const data=fieldResults;
  const $=s=>document.querySelector(s);
  const format=n=>n.toLocaleString('en-US');
  const options=[
    {name:'intervals',title:'接触区间',methods:['累计时长','最近接触','全局活跃'],note:'一次 20 秒接触从双方各计一次。持续时间越长，在这项指标里的权重就越高。'},
    {name:'pairs',title:'去重关系',methods:['累计时长','最近接触','全局活跃'],note:'同一方向、同一对人只计一次。选择全部五天时跨日去重，因此分母与逐日相加不同。'},
    {name:'tasks',title:'任务回放',methods:['仅本人','名单内接触','当窗接触'],note:'合成任务完成率。把后五天分为 50 个窗口，交接只允许发生在当窗见过的人之间。中间一组还要求对方在历史时长名单内。100 个种子重复使用同一份记录，数据没有实测员工效率。'},
    {name:'scale',title:'十万基准',methods:['独立','固定团队','本地协商'],note:'独立的合成基准。每组 100,000 个智能体，100 步，5 个相同种子。每个场景各运行三种策略，共 60 次，不调用模型。'}
  ];
  let view=0, day=0, scenario=0;
  const scenarios=['skills','allocation','information','outage'];
  const field=$('#field-panel'), filter=$('#field-select');
  const tabs=[...document.querySelectorAll('#field-tabs button')];
  function render() {
    const info=options[view];
    tabs.forEach((b,i)=>b.setAttribute('aria-pressed',i===view));
    const rows=day ? data.daily[day-1] : data.retrieval;
    const entries=view===3 ? ['independent','fixed','local'].map(m=>[data.benchmark[scenarios[scenario]][m],312500])
      :view===2 ? ['solo','frequency','observed'].map(m=>data.tasks[m])
      :['frequency','recency','popularity'].map(m=>[rows.hits[m][view],rows[info.name]]);
    $('#field-note').textContent=info.note;
    $('#field-title').textContent=['实测 · 接触区间覆盖率','实测 · 去重关系覆盖率','回放 · 合成任务完成率','基准 · 合成任务完成率'][view];
    field.querySelectorAll('.field-row').forEach((el,i)=>{
      const [count,total]=entries[i], pct=100*count/total;
      el.querySelector('span').textContent=info.methods[i];
      el.querySelector('b').textContent=pct.toFixed(2)+'%';
      el.querySelector('small').textContent=format(count)+' / '+format(total);
      el.querySelector('i').style.width=pct+'%';
      el.classList.toggle('best',count===Math.max(...entries.map(row=>row[0])));
    });
  }
  function choose(i) {
    view=i;
    filter.hidden=view===2;
    const labels=view===3 ? ['技能互补','资源分配','信息差异','节点掉线'] : ['五天合计','测试日 1','测试日 2','测试日 3','测试日 4','测试日 5'];
    filter.replaceChildren(...labels.map((label,k)=>new Option(label,String(k))));
    filter.selectedIndex=view===3?scenario:day;
    filter.setAttribute('aria-label',view===3?'合成场景':'接触记录时间范围');
    render();
  }
  tabs.forEach((b,i)=>b.onclick=()=>choose(i));
  filter.onchange=()=>{if(view===3)scenario=filter.selectedIndex;else day=filter.selectedIndex;render()};
  choose(0);
})();
