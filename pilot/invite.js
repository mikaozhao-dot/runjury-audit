const endpoint='https://api.runjury.com/v1/contributions';
const codeOK=s=>/^[a-zA-Z0-9_-]{43}$/.test(s);
const receiptOK=s=>/^[a-f0-9]{64}$/.test(s);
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
let busy=false;
async function deliver(remove){
  if(busy)return;
  const code=$(remove?'deleteCode':'invite').value.trim(), output=$(remove?'deleted':'sent');
  const payload=approved;
  output.textContent='';
  if(!codeOK(code)){output.textContent='请输入邀请人私发的有效试用码，不要使用 API Key。';return}
  if(!remove&&(!payload||payload!==$('preview').textContent||!$('agree').checked)){output.textContent='请核对汇总并勾选自愿提交。';return}
  const receipt=$('receipt').value.trim();
  if(remove&&(!receiptOK(receipt)||!$('allowDelete').checked)){output.textContent='请填写完整回执并勾选确认撤回。';return}
  busy=true;
  const cancel=new AbortController(),timer=setTimeout(()=>cancel.abort(),16000);
  const btn=$(remove?'withdraw':'send');
  btn.disabled=true;output.textContent='正在等待服务器确认…';
  try{
    const expected=remove?receipt:await digest(payload);
    const headers={'Authorization':'Bearer '+code,'Content-Type':'application/json'};
    if(remove)headers['If-Match']=receipt;
    const response=await fetch(endpoint,{method:remove?'DELETE':'POST',mode:'cors',headers,
      body:remove?undefined:payload,redirect:'error',cache:'no-store',credentials:'omit',
      referrerPolicy:'no-referrer',signal:cancel.signal});
    if(response.status===400){output.textContent='未确认。请检查试用码是否已用或过期、回执是否正确，或这份数据是否已经提交过。';return}
    if(!response.ok)throw Error();
    const body=await response.json();
    if(remove){
      if(body.withdrawn!==true)throw Error();
      output.textContent='已从试点接收库撤回。邀请码已失效。';
      $('receipt').value='';$('sent').textContent='';
    }else{
      if(body.receipt!==expected)throw Error();
      output.textContent='已接收并核对内容。请保存回执和原试用码，以便撤回。回执 '+expected;
      $('receipt').value=expected;
    }
  }catch{output.textContent='暂未取得有效回执，状态未知。请保持原汇总和邀请码不变，稍后可再次确认。不会自动重试。'}
  finally{clearTimeout(timer);busy=false;btn.disabled=false;$(remove?'allowDelete':'agree').checked=false;$(remove?'deleteCode':'invite').value=''}
}
$('send').onclick=()=>deliver(false);
$('withdraw').onclick=()=>deliver(true);
