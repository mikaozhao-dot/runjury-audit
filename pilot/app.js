'use strict';
const $ = id => document.getElementById(id);
const models = __MODELS__;
const sample = __DEMO__;
const names = {ledger:'标准账本',codex:'Codex 用量记录',claude:'Claude Code 用量记录',manual:'手动汇总'};
const counts = ['calls','accepted','rejected','pending','failed','retries'];
const group = model => ({model,calls:0,accepted:0,rejected:0,pending:0,failed:0,retries:0,cost_nano_usd:0,tokens:0});
const knownModel = s => typeof s==='string' && models.includes(s.toLowerCase()) ? s.toLowerCase() : 'other';
const compact = n => n.toLocaleString('en-US');
const money = n => n==null?'待补充':'$'+(n/1e9).toFixed(6).replace(/0{1,4}$/,'');
let state=null, approved='', generation=0;
function check(ok,msg='文件格式无法识别，请检查数据。'){if(!ok)throw Error(msg)}
function number(s){
  check(Number.isSafeInteger(+s)&&/^\d+$/.test(String(s))&&+s>=0,'数量需要填写非负整数。');
  return +s;
}
function amount(s){
  if(s==null||s==='')return null;
  check(/^(?:0|[1-9]\d*)(?:\.\d{1,9})?$/.test(String(s)), '费用需要填写非负美元金额，最多 9 位小数。');
  const [a,b='']=String(s).split('.');
  return number(Number(a)*1e9+Number(b.padEnd(9,'0')));
}
function csv(text){
  let out=[],line=[],cell='',quoted=false;
  for(let i=0;i<text.length;i++){
    const c=text[i];
    if(c==='"'){
      if(quoted&&text[i+1]==='"'){cell+='"';i++}else{quoted=!quoted}
    }else if(!quoted&&(c===','||c==='\n'||c==='\r')){
      line.push(cell);cell='';
      if(c!==','){
        if(line.some(s=>s.trim()))out.push(line);
        line=[];if(c==='\r'&&text[i+1]==='\n')i++;
      }
    }else cell+=c;
  }
  check(!quoted);
  if(line.length||cell)out.push([...line,cell]);
  const header=out.shift()?.map(x=>x.trim());
  check(header?.includes('id')&&header.includes('model')&&new Set(header).size===header.length,'缺少 id 或 model 列，或列名重复。');
  return out.map(row=>{check(row.length===header.length,'有行的列数与表头不一致。');return Object.fromEntries(header.map((k,i)=>[k,row[i]]))});
}
function parseFiles(files,demo=false){
  const events=new Map(),projects=new Set();
  let src='',dropped=0,duplicates=0;
  function add(source,key,event){
    check(!src||src===source,'一次请选择同一来源的记录。');
    src=source;
    if(events.has(key)){
      if(source==='ledger')check(JSON.stringify(events.get(key))===JSON.stringify(event),'请求编号冲突，请先对账。');
      duplicates++;
    }
    events.set(key,event);
  }
  for(const [idx,raw] of files.entries()){
    const text=raw.replace(/^\uFEFF/,'').trim();
    check(text,'空文件，请重新选择。');
    let session='',model='other',matched=false,prevTotal=0;

    const rows=text[0]==='['?JSON.parse(text):text[0]==='{'?text.split(/\r?\n/).filter(s=>s.trim()).map(s=>JSON.parse(s)):csv(text);
    for(const e of rows){
      check(e&&typeof e==='object');
      const p=e.payload;
      if(e.type==='session_meta'){session=p?.id||'';model='other';prevTotal=0;continue}
      if(e.type==='turn_context'){model=knownModel(p?.model);continue}
      if(e.type==='event_msg'&&p?.type==='token_count'){
        if(!p.info)continue;
        const t=p.info.total_token_usage?.total_tokens, delta=p.info.last_token_usage?.total_tokens;
        if(typeof session!=='string'||!session||!Number.isSafeInteger(t)||!Number.isSafeInteger(delta)||delta<=0||t<delta){dropped++;continue}
        if(t===prevTotal){duplicates++;continue}
        check(t>prevTotal,'发现多个会话或计数重置，请按会话拆分。');
        prevTotal=t;
        add('codex',JSON.stringify([session,t]),{model,tokens:delta,grade:'pending'});
        matched=true;
      }else if(e.type==='assistant'&&e.message?.usage){
        const u=e.message.usage;
        const id=e.message.id||e.requestId;
        if(typeof id!=='string'||!id||u.input_tokens==null||u.output_tokens==null){dropped++;continue}
        const total=['input_tokens','output_tokens','cache_read_input_tokens','cache_creation_input_tokens'].reduce((n,k)=>n+number(u[k]??0),0);
        add('claude',JSON.stringify([e.requestId||'',id]),{model:knownModel(e.message.model),tokens:total,grade:'pending'});
        matched=true;
      }else if(e.status!=null&&e.provider!=null&&e.project!=null){
        check(e.id!=null&&String(e.id).trim()&&e.model&&e.provider&&e.project,'请检查账本必填列。');
        projects.add(e.project);check(projects.size===1,'每次只分析一个项目，请先拆分账本。');
        if(e.project==='Astra-52'&&e.provider==='Gateway')demo=true;
        check(!e.currency||e.currency==='USD','请先核对币种，仅支持美元。');
        const grade=e.outcome||'unreviewed';
        check(['accepted','rejected','unclear','unreviewed'].includes(grade)&&['success','failed'].includes(e.status)&&!(e.status==='failed'&&grade!=='unreviewed'),'检查调用状态和验收标签。');
        const retry=String(e.retry||'0').toLowerCase();check(['0','1','true','false'].includes(retry));
        check(e.cost_usd==null||e.cost_usd===''||e.estimate_usd==null||e.estimate_usd==='','同一行不能同时填写实扣和预估费用。');
        const tokens=e.total_tokens!=null&&e.total_tokens!=='' ? number(e.total_tokens):
          [e.prompt_tokens,e.completion_tokens].every(v=>v!=null&&v!=='')?number(e.prompt_tokens)+number(e.completion_tokens):null;
        add('ledger',JSON.stringify([String(e.provider).trim().toLowerCase(),String(e.id).trim()]),{model:knownModel(e.model),original:e.model,grade:e.status==='failed'?'failed':['accepted','rejected'].includes(grade)?grade:'pending',cost:amount(e.cost_usd),tokens,retry:['1','true'].includes(retry)});
        matched=true;
      }else if(e.status!=null&&!e.type)throw Error('账本缺少必要字段，请检查模板。');
    }
    check(matched,'第 '+(idx+1)+' 份文件中没有可识别的用量记录，请换用标准账本。');
  }
  const buckets=new Map();
  for(const e of events.values()){
    const g=buckets.get(e.model)||group(e.model);
    g.calls++;g[e.grade]++;g.retries+=Number(!!e.retry);
    for(const [key,value] of [['cost_nano_usd',e.cost],['tokens',e.tokens]]){
      g[key]=value==null||g[key]===null?null:number(g[key]+value);
    }
    check(g.calls<=1000000,'单组超过 100 万笔，请拆分。');
    buckets.set(e.model,g);
  }
  return {source:src,groups:[...buckets.values()].sort((a,b)=>a.model.localeCompare(b.model)),demo,dropped,duplicates};
}
function reset(){
  $('syncPreview').textContent='预览已清空，服务器记录需单独撤回。';
  generation++;state=null;approved='';$('analysis').hidden=true;$('welcome').hidden=false;$('error').textContent='';
  $('save').disabled=true;$('confirm').checked=false;$('cost').checked=false;$('tokens').checked=false;
  $('preview').textContent='';$('table').replaceChildren();$('file').value='';$('folder').value='';
  for(const k of ['n','pass','pending','paid','countNote','source','hint','skip'])$(k).textContent='';
}
function display(data){
  state=data;$('welcome').hidden=true;$('analysis').hidden=false;
  const gs=data.groups, sum=k=>gs.reduce((v,g)=>v+g[k],0);
  $('source').textContent=data.demo?'样例 · 费用为演示价':names[data.source];
  $('n').textContent=compact(sum('calls'));$('pass').textContent=compact(sum('accepted'));
  $('pending').textContent=compact(sum('pending'));
  $('paid').textContent=gs.every(g=>g.cost_nano_usd!=null)?money(sum('cost_nano_usd')):'待补充';
  $('table').replaceChildren();
  for(const g of gs){
    const tr=document.createElement('tr');
    for(const value of [g.model==='other'?'其他型号（合并）':g.model,g.calls,g.accepted,g.rejected,g.failed,g.pending,g.tokens==null?'—':compact(g.tokens),money(g.cost_nano_usd),g.pending||!g.accepted||g.cost_nano_usd==null?'—':money(g.cost_nano_usd/g.accepted)]){
      const td=document.createElement('td');td.textContent=value;tr.append(td);
    }
    $('table').append(tr);
  }
  $('hint').textContent=data.demo?'使用 52 道同题的验收结果，每次费用以 $0.01 演示。样例不能贡献。':
     ['claude','codex'].includes(data.source)?'日志只反映用量，不能推断实扣、重试或合格结果。每条有效用量记录算一次观察，不代表完成一项任务。':
     '每份合格成本含失败和重试费用。缺少实扣、存在待评或无人通过时显示 —。';
  $('countNote').textContent='合并重复记录 '+data.duplicates+' 条，跳过用量不完整记录 '+data.dropped+' 条。';
  $('sharing').hidden=data.demo;
  const allowed=gs.filter(g=>g.calls>=5);
  $('cost').disabled=!allowed.length||allowed.some(g=>g.cost_nano_usd==null);
  $('tokens').disabled=!allowed.length||allowed.some(g=>g.tokens==null);
  $('category').value='mixed';
  const cfg=refreshControls();
  if(cfg?.mode==='active'){
    $('cost').checked=cfg.cost&&!$('cost').disabled;
    $('tokens').checked=cfg.tokens&&!$('tokens').disabled;
  }
  preview();
  syncReport();
}
function preview(){
  $('agreeSync').checked=false;$('enroll').disabled=true;
  $('confirm').checked=false;$('save').disabled=true;approved='';
  if(!state||state.demo)return;
  const groups=state.groups.filter(g=>g.calls>=5).map(g=>{
    const out={model:g.model};for(const k of counts)out[k]=g[k];
    if($('tokens').checked&&!$('tokens').disabled)out.tokens=g.tokens;
    if($('cost').checked&&!$('cost').disabled)out.cost_nano_usd=g.cost_nano_usd;
    return out;
  });
  $('confirm').disabled=!groups.length;
  if(groups.length)approved=JSON.stringify({schema:'runjury.summary.v1',category:$('category').value,source:state.source,groups},null,2);
  $('preview').textContent=approved||'每个型号至少需要 5 条有效记录，当前仅供自己查看。';
  $('skip').textContent='已略去 '+(state.groups.length-groups.length)+' 组不足 5 条的记录。费用按十亿分之一美元表示。';
}
function failure(e){
  reset();$('error').textContent=e instanceof SyntaxError?'JSON 无法解析，请检查文件格式。':e.constructor===Error?e.message:'读取失败，请检查文件。';
}
$('folder').onchange=$('file').onchange=async e=>{
  let files=[...e.target.files];if(!files.length)return;
  reset();const id=generation;
  try{
    if(e.target.id==='folder'){
      files=files.filter(f=>/^(?:rollout-[a-z0-9_.-]+|[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12})\.jsonl$/i.test(f.name));
      check(files.length,'未识别到支持的日志文件。请直接选择一个标准账本或会话 JSONL。');
    }
    check(files.length<=40&&files.reduce((n,f)=>n+f.size,0)<=32*1024*1024,'每批最多 40 份文件，共 32 MB。');
    const contents=await Promise.all(files.map(f=>f.text()));
    if(id===generation)display(parseFiles(contents));
  }catch(err){if(id===generation)failure(err)}
};
$('demo').onclick=()=>{reset();display(parseFiles([sample],true))};
$('clear').onclick=()=>{reset();$('manual').reset();$('manualBox').open=false;};
$('category').onchange=$('cost').onchange=$('tokens').onchange=preview;
$('confirm').onchange=()=>{$('save').disabled=!approved||!$('confirm').checked};
$('save').onclick=()=>{
  if(!approved||!$('confirm').checked||$('preview').textContent!==approved)return;
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([approved],{type:'application/json'}));
  a.download='RunJury-summary.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);preview();
};
for(const v of models){const o=document.createElement('option');o.value=v;o.textContent=v==='other'?'其他型号':v;$('model').append(o)}
$('manual').onsubmit=e=>{
  e.preventDefault();reset();
  try{
    const g=group($('model').value);
    for(const k of counts)g[k]=number($(k+'Input').value);
    check(g.calls>0&&g.calls<=1000000&&g.calls===g.accepted+g.rejected+g.pending+g.failed&&g.retries<=g.calls,'请核对总数。通过、未通过、待评和失败之和应等于调用总数。重试是其中的一部分。');
    g.tokens=null;g.cost_nano_usd=amount($('amount').value);
    display({source:'manual',groups:[g],demo:false,dropped:0,duplicates:0});
    $('manualBox').open=false;
  }catch(err){failure(err)}
};
for(const [id,n] of [['barA',50],['barB',44]]){
  for(let i=0;i<52;i++){const t=document.createElement('i');if(i>=n)t.className='miss';$(id).append(t)}
}
