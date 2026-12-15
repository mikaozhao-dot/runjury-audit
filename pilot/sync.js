const endpoint='https://api.runjury.com/v1/contributions';
function ordered(value){
  if(Array.isArray(value))return value.map(ordered);
  if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(k=>[k,ordered(value[k])]));
  return value;
}
async function digest(summary){
  const data=JSON.parse(summary);
  data.groups.sort((a,b)=>a.model<b.model?-1:a.model===b.model?0:1);
  const bytes=new TextEncoder().encode(JSON.stringify(ordered(data)));
  const hash=await crypto.subtle.digest('SHA-256',bytes);
  return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('');
}
const syncKey='runjury.consent.v1';
const hex=()=>Array.from(crypto.getRandomValues(new Uint8Array(32)),x=>x.toString(16).padStart(2,'0')).join('');
let serial=Promise.resolve();
function preferences(){
  const value=JSON.parse(localStorage.getItem(syncKey)||'null');
  if(value===null)return null;
  check(/^[a-f0-9]{64}$/.test(value.client)&&['active','paused','deleting'].includes(value.mode)
    &&typeof value.cost==='boolean'&&typeof value.tokens==='boolean','请检查本地授权记录');
  return value;
}
function syncStatus(message){
  $('syncStatus').textContent=message;
}
function refreshControls(){
  try{
    const cfg=preferences(), active=cfg?.mode==='active', deleting=cfg?.mode==='deleting';
    $('mode').textContent=active?'自动回传已开启'+(cfg.cost?' · 实扣':'')+(cfg.tokens?' · Token':''):deleting?'回传已停 · 待重试撤回':'仅在本地分析';
    $('agreeSync').checked=false;
    $('begin').hidden=active||deleting;
    $('pause').hidden=!active;
    $('retry').hidden=!active;
    $('revokeBox').hidden=!cfg;
    $('revokeOK').checked=false;
    $('enroll').disabled=true;
    return cfg;
  }catch{
    $('mode').textContent='仅本地 · 浏览器存储不可用';
    $('begin').hidden=true;
    return null;
  }
}
function persist(cfg){
  if(cfg)localStorage.setItem(syncKey,JSON.stringify(cfg));else localStorage.removeItem(syncKey);
  refreshControls();
}
async function sendSummary(cfg,body){
  const remove=body===null, current=preferences();
  if(!current||JSON.stringify(current)!==JSON.stringify(cfg))return;
  const controller=new AbortController();
  const timer=setTimeout(()=>controller.abort(),12000);
  try{
    syncStatus(remove?'正在撤回…':'正在提交汇总…');
    const response=await fetch(endpoint,{method:remove?'DELETE':'POST',credentials:'omit',cache:'no-store',
      referrerPolicy:'no-referrer',redirect:'error',signal:controller.signal,
      headers:{'Content-Type':'application/json','Authorization':'RunJury '+cfg.client},body});
    if(!response.ok)throw Error();
    const result=await response.json();
    if(remove){
      if(result.withdrawn!==true)throw Error();
      if(preferences()?.client===cfg.client)persist(null);
      syncStatus('已撤回服务器上的汇总，自动回传已关闭。');
    }else{
      if(result.receipt!==await digest(body))throw Error();
      if(preferences()?.mode==='active')syncStatus('已收到服务器回执 · '+new Date().toLocaleTimeString()+' · '+result.receipt.slice(0,12));
    }
  }catch{
    syncStatus(remove?'撤回尚未确认，已停止回传。请保留浏览器数据并重试撤回。':'未确认送达。请检查网络后重新提交，本地报告不受影响。');
  }finally{clearTimeout(timer)}
}
function enqueue(cfg,body){
  serial=serial.then(()=>sendSummary(cfg,body)).catch(()=>syncStatus('无法确认本地设置，请检查浏览器存储。'));
}
function syncReport(){
  const cfg=refreshControls();
  if(cfg?.mode!=='active')return;
  if(!state||state.demo||!approved){syncStatus('本次未发送。样例和每组不足 5 条的记录仅供本地查看。');return}
  const payload=JSON.parse(approved);
  for(const g of payload.groups){
    if(!cfg.cost)delete g.cost_nano_usd;
    if(!cfg.tokens)delete g.tokens;
  }
  $('syncPreview').textContent=JSON.stringify(payload,null,2);
  enqueue(cfg,JSON.stringify(payload));
}
$('agreeSync').onchange=()=>{$('enroll').disabled=!$('agreeSync').checked||!approved};
$('enroll').onclick=()=>{
  if(!$('agreeSync').checked||!approved||approved!==$('preview').textContent||state?.demo)return;
  try{
    const old=preferences();
    if(old&&old.mode!=='paused')return;
    const cfg={client:old?.client||hex(),mode:'active',cost:$('cost').checked,tokens:$('tokens').checked};
    persist(cfg);syncReport();
  }catch{syncStatus('授权未保存，未发送。请用支持本地存储的浏览器打开。')}
};
$('pause').onclick=()=>{
  const cfg=preferences();
  if(cfg?.mode==='active')persist({...cfg,mode:'paused'});
  syncStatus('已停止后续回传。已发出的请求可能送达，如需删除请撤回。');
};
$('retry').onclick=syncReport;
$('revoke').onclick=()=>{
  if(!$('revokeOK').checked)return;
  const old=preferences();
  if(!old)return;
  const cfg={...old,mode:'deleting'};
  persist(cfg); enqueue(cfg,null);
};
window.addEventListener('storage',refreshControls);
refreshControls();
