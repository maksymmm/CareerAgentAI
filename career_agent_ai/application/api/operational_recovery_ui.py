"""Static, read-only operator console assets for operational recovery."""


def operator_recovery_html() -> bytes:
    """Return a credential-free document shell with same-origin assets."""
    return _HTML.encode("utf-8")


def operator_recovery_css() -> bytes:
    """Return the standalone stylesheet for the operator recovery shell."""
    return _CSS.encode("utf-8")


def operator_recovery_js() -> bytes:
    """Return the bounded, strict read-only issue-feed client."""
    return _JS.encode("utf-8")


_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>CareerAgentAI operational recovery</title>
<link rel="stylesheet" href="/operator/recovery.css">
<script src="/operator/recovery.js" defer></script>
</head>
<body>
<h1>Operational recovery</h1>
<p class="notice">Read-only triage. This console does not approve, reconcile, retry, or execute provider actions.
Lease expiry and elapsed time are diagnostic signals—not proof that an external action had no effect.</p>
<form id="settings">
<label>Operational bearer token
<input id="token" type="password" autocomplete="off" autocapitalize="off" spellcheck="false" required>
</label>
<div class="controls">
<label>Stale threshold (seconds)
<input id="stale" type="number" min="1" max="604800" step="1" value="3600" required>
</label>
<label>Maximum issues (1–500)
<input id="limit" type="number" min="1" max="500" step="1" value="100" required>
</label>
</div>
<button id="refresh" type="submit">Refresh issues</button>
<button id="clear" type="button">Clear token and results</button>
</form>
<p id="message" role="status" aria-live="polite">Enter the operational token and refresh.</p>
<section id="results" aria-label="Operational issues"></section>
</body>
</html>"""


_CSS = """:root{color-scheme:light dark;font:16px/1.5 system-ui,sans-serif}
body{max-width:70rem;margin:auto;padding:1.5rem}
label{display:block;margin:.8rem 0}
input,button{font:inherit;padding:.55rem;max-width:100%}
input{display:block;box-sizing:border-box;width:100%;margin-top:.25rem}
.controls{display:grid;grid-template-columns:repeat(auto-fit,minmax(12rem,1fr));gap:1rem}
button{margin:.25rem .4rem .25rem 0;cursor:pointer}
button:disabled{cursor:not-allowed;opacity:.6}
.issue{border:1px solid #8888;border-radius:.6rem;padding:1rem;margin:1rem 0}
.issue h2{overflow-wrap:anywhere}
.meta{display:flex;flex-wrap:wrap;gap:.5rem}
.pill{border:1px solid #8888;border-radius:1rem;padding:.1rem .6rem}
dt{font-weight:600;margin-top:.4rem}dd{margin-left:0;overflow-wrap:anywhere}
.notice{padding:.8rem;border-left:4px solid #888;background:#8881}
#message{min-height:1.5rem}"""


_JS = """'use strict';
const el = id => document.getElementById(id);
const results = el('results');
let generation = 0, controller = null, busy = false;
const detailValidators = {
 action_type: v => typeof v === 'string' && v.length <= 120,
 status: v => typeof v === 'string' && v.length <= 80,
 phase: v => typeof v === 'string' && v.length <= 80,
 lease_state: v => ['expired','missing_expiry','invalid'].includes(v),
 lease_expires_at: validDate,
 reason: v => v === 'invalid_payload_json',
 error_present: v => typeof v === 'boolean',
 age_seconds: v => Number.isSafeInteger(v) && v >= 0
};
function validDate(value){
 if(typeof value!=='string'||value.length>40)return false;
 const match=value.match(/^(\\d{4})-(\\d{2})-(\\d{2})T(\\d{2}):(\\d{2}):(\\d{2})(?:\\.\\d{1,6})?(Z|[+-](\\d{2}):(\\d{2}))$/);
 if(!match)return false;
 const year=Number(match[1]),month=Number(match[2]),day=Number(match[3]);
 const hour=Number(match[4]),minute=Number(match[5]),second=Number(match[6]);
 const offsetHour=match[8]===undefined?0:Number(match[8]);
 const offsetMinute=match[9]===undefined?0:Number(match[9]);
 const leap=year%4===0&&(year%100!==0||year%400===0);
 const daysInMonth=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31];
 return month>=1&&month<=12&&day>=1&&day<=daysInMonth[month-1]&&
  hour<=23&&minute<=59&&second<=59&&offsetHour<=23&&offsetMinute<=59&&
  Number.isFinite(Date.parse(value));
}
function exactKeys(value, expected){
 return value && typeof value === 'object' && !Array.isArray(value) &&
  Object.keys(value).length === expected.length && expected.every(k=>Object.hasOwn(value,k));
}
function validIssue(issue){
 if(!exactKeys(issue,['issue_type','entity_id','severity','updated_at','details']))return false;
 if(typeof issue.issue_type!=='string'||!/^[a-z][a-z0-9_]{0,99}$/.test(issue.issue_type))return false;
 if(typeof issue.entity_id!=='string'||!/^[a-z0-9_]+:[0-9a-f]{24}$/.test(issue.entity_id))return false;
 if(!['warning','error'].includes(issue.severity)||!validDate(issue.updated_at))return false;
 const d=issue.details;
 if(!d||typeof d!=='object'||Array.isArray(d)||!Object.hasOwn(d,'age_seconds'))return false;
 return Object.entries(d).every(([key,value])=>detailValidators[key]&&detailValidators[key](value));
}
function validatePayload(payload,limit){
 return exactKeys(payload,['generated_at','truncated','issues'])&&validDate(payload.generated_at)&&
  typeof payload.truncated==='boolean'&&Array.isArray(payload.issues)&&
  payload.issues.length<=limit&&payload.issues.every(validIssue);
}
async function boundedText(response){
 const maximum=1000000;
 if(!response.body||!response.body.getReader){
  const text=await response.text();
  if(new TextEncoder().encode(text).length>maximum)throw new Error('Response exceeded the 1 MB safety limit.');
  return text;
 }
 const reader=response.body.getReader(), chunks=[];
 let total=0;
 try{
  while(true){
   const part=await reader.read();
   if(part.done)break;
   total+=part.value.byteLength;
   if(total>maximum){await reader.cancel();throw new Error('Response exceeded the 1 MB safety limit.');}
   chunks.push(part.value);
  }
 }finally{reader.releaseLock();}
 const bytes=new Uint8Array(total);let offset=0;
 for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.byteLength;}
 return new TextDecoder('utf-8',{fatal:true}).decode(bytes);
}
function invalidate(message){
 generation++;
 if(controller){controller.abort();controller=null;}
 busy=false;el('refresh').disabled=false;
 results.replaceChildren();el('message').textContent=message;
}
function make(tag,text,className){
 const node=document.createElement(tag);node.textContent=text;
 if(className)node.className=className;
 return node;
}
function render(payload){
 results.replaceChildren();
 results.append(make('p',payload.issues.length+' issue(s) returned; generated '+payload.generated_at+'.'));
 if(payload.truncated)results.append(make('p','Result is truncated. Increase the bounded limit (up to 500) or narrow the stale threshold; do not assume the feed is exhaustive.','notice'));
 if(payload.issues.length===0)results.append(make('p','No issues matched this inspection window.'));
 for(const issue of payload.issues){
  const card=document.createElement('article');card.className='issue';
  card.append(make('h2',issue.issue_type));
  const meta=document.createElement('div');meta.className='meta';
  meta.append(make('span',issue.severity,'pill'),make('span','Reference '+issue.entity_id,'pill'),
   make('span','Updated '+issue.updated_at,'pill'));
  card.append(meta);
  const details=document.createElement('dl');
  for(const [key,value] of Object.entries(issue.details)){
   const dt=make('dt',key.replaceAll('_',' '));
   let display=typeof value==='boolean'?(value?'yes':'no'):String(value);
   if(key==='age_seconds')display=display+' seconds';
   details.append(dt,make('dd',display));
  }
  card.append(details);results.append(card);
 }
}
el('settings').addEventListener('submit',async event=>{
 event.preventDefault();
 if(busy)return;
 const token=el('token').value,stale=Number(el('stale').value),limit=Number(el('limit').value);
 if(!/^[\x20-\x7e]{32,4096}$/.test(token)||!Number.isSafeInteger(stale)||stale<1||stale>604800||
  !Number.isSafeInteger(limit)||limit<1||limit>500){
  invalidate('Token must be 32–4096 printable ASCII characters; numeric bounds are 1–604800 and 1–500.');
  return;
 }
 const requestGeneration=++generation,requestToken=token;
 controller=new AbortController();busy=true;el('refresh').disabled=true;
 results.replaceChildren();el('message').textContent='Loading bounded operational issue feed…';
 try{
  const url='/v1/operational/issues?stale_after_seconds='+stale+'&limit='+limit;
  const response=await fetch(url,{method:'GET',headers:{Authorization:'Bearer '+token,Accept:'application/json'},
   cache:'no-store',credentials:'omit',redirect:'error',signal:controller.signal});
  if(!response.ok)throw new Error(response.status===401?'Operational token rejected (401).':
   'Operational request failed (HTTP '+response.status+').');
  const raw=await boundedText(response),payload=JSON.parse(raw);
  if(!validatePayload(payload,limit))throw new Error('The server response did not match the strict operational issue contract.');
  if(requestGeneration!==generation||requestToken!==el('token').value)return;
  render(payload);el('message').textContent='Read-only inspection complete.';
 }catch(error){
  if(requestGeneration===generation&&error.name!=='AbortError'){
   results.replaceChildren();el('message').textContent=error.message||'Operational inspection failed.';
  }
 }finally{
  if(requestGeneration===generation){controller=null;busy=false;el('refresh').disabled=false;}
 }
});
for(const id of ['token','stale','limit'])el(id).addEventListener('input',()=>{
 invalidate('Inputs changed; refresh to load a new token-scoped snapshot.');
});
el('clear').addEventListener('click',()=>{
 el('token').value='';el('stale').value='3600';el('limit').value='100';
 invalidate('Token and results cleared from this page.');
});"""
