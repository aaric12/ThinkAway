const el=id=>document.getElementById(id);
let trip, version, retry, busy=false;
const storage=sessionStorage;
function render(id,text){
  const box=el(id);
  box.innerHTML=DOMPurify.sanitize(marked.parse(text),{FORBID_TAGS:['img','form','input','style','iframe']});
  for(const h of box.querySelectorAll('h2')){
    if(!/^Day \d+/.test(h.textContent)) continue;
    const day=document.createElement('section');
    day.className='day';
    h.before(day);
    day.append(h);
    while(day.nextSibling && day.nextSibling.nodeName!=='H2') day.append(day.nextSibling);
  }
}
function display(data,revision){
  trip=data;
  const pending=data.status==='awaiting_approval', done=data.status==='completed';
  el('start').hidden=pending||done;
  el('review').hidden=!pending;
  el('done').hidden=!done;
  el('notice').textContent=pending||done?'':data.message;
  if(data.status==='blocked') storage.clear();
  else storage.tid=data.thread_id;
  if(data.status==='clarify') {
    el('query').value='';
    el('query').focus();
  }
  if(pending){
    const c=data.constraints,b=data.budget;
    el('counter').textContent='REVISION '+revision;
    el('chips').replaceChildren(...[c.destination,c.start_date,c.num_days+' days',c.travelers+' travelers',...c.assumptions].map(t=>{
      const chip=document.createElement('span');chip.textContent=t;return chip;
    }));
    el('budget').hidden=!b;
    if(b) el('budget').textContent='Estimated total ₹'+b.total_inr.toLocaleString('en-IN')+(b.budget_inr?' of ₹'+b.budget_inr.toLocaleString('en-IN'):'');
    render('draft',data.draft);
    el('feedback').value='';
  }
  if(done) render('result',data.message);
}
async function send(path,body){
  if(busy)return;
  busy=true;
  retry=()=>send(path,body);
  el('retry').hidden=true;
  document.querySelectorAll('button').forEach(b=>b.disabled=true);
  const steps=['Checking request…','Searching flights and hotels…','Drafting itinerary…'];
  let i=0;
  el('notice').textContent=steps[0];
  const timer=setInterval(()=>el('notice').textContent=steps[++i%3],1800);
  try{
    const headers={'Content-Type':'application/json'};
    if(path==='resume'&&version)headers['If-Match']=version;
    const res=await fetch('/api/'+path,body?{method:'POST',headers,body:JSON.stringify(body)}:{});
    const data=await res.json();
    if(!res.ok||data.status==='error')throw Error(data.detail||data.message);
    version=res.headers.get('etag');
    if(body?.query)storage.original=body.query;
    display(data,res.headers.get('X-Revision'));
  }catch(e){
    el('notice').textContent=e.message;
    el('retry').hidden=false;
  }finally{
    clearInterval(timer);
    busy=false;
    document.querySelectorAll('button').forEach(b=>b.disabled=false);
  }
}
el('retry').onclick=()=>retry();
for(const b of document.querySelectorAll('[data-example]'))b.onclick=()=>el('query').value=b.dataset.example;
el('form').onsubmit=e=>{
  e.preventDefault();
  let query=el('query').value.trim();
  if(trip?.status==='clarify'){
    const prefix=trip.constraints?.destination?'from ':'to ';
    return send('plan',{thread_id:trip.thread_id,query:storage.original+' '+prefix+query.replace(/^(from|to) /i,'')});
  }
  send('plan',{query});
};
for(const action of ['approve','revise'])el(action).onclick=()=>send('resume',{action,thread_id:trip.thread_id,feedback:el('feedback').value});
document.onkeydown=e=>{
  if(e.ctrlKey&&e.key==='Enter'){
    e.preventDefault();
    if(!el('start').hidden)el('form').requestSubmit();
    else if(!el('review').hidden)el('revise').click();
  }
};
el('reset').onclick=()=>{storage.clear();location.reload()};
el('pdf').onclick=async()=>{
  const c=trip.constraints;
  const filename='TripMate_'+c.destination.split(',')[0].replace(/[^a-z0-9-]/gi,'_')+'_'+c.start_date+'.pdf';
  await html2pdf().set({filename,margin:10,jsPDF:{unit:'mm',format:'a4'},pagebreak:{mode:['css'],avoid:['.day','tr']}}).from(el('result')).save();
};
if(storage.tid)send('state/'+storage.tid);
