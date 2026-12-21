const el=id=>document.getElementById(id);
let trip, version, retry, busy=false;
const storage=sessionStorage;
function forgetTrip(){
  storage.removeItem('tid');
  storage.removeItem('original');
}
function render(id,text){
  const box=el(id);
  box.innerHTML=DOMPurify.sanitize(marked.parse(text),{ALLOWED_TAGS:['h1','h2','h3','h4','strong','em','p','ul','ol','li','table','thead','tbody','tr','td','th','br','blockquote','code'],ALLOWED_ATTR:[]});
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
  if(data.status==='blocked') forgetTrip();
  else storage.tid=data.thread_id;
  if(data.status==='clarify') {
    el('query').value='';
    el('query').focus();
  }
  if(pending){
    el('notice').textContent=data.errors.join(' · ');
    const c=data.constraints,b=data.budget;
    el('counter').textContent='REVISION '+revision;
    el('chips').replaceChildren(...[c.destination,c.start_date,c.num_days+' days',c.travelers+' travelers',...c.assumptions].map(t=>{
      const chip=document.createElement('span');chip.textContent=t;return chip;
    }));
    el('budget').hidden=!b;
    if(b){
      el('budget').textContent='Estimated total ₹'+b.total_inr.toLocaleString('en-IN')+(b.budget_inr?' of ₹'+b.budget_inr.toLocaleString('en-IN'):'');
      const table=document.createElement('table');
      for(const [name,value] of Object.entries(b.breakdown)){
        const row=table.insertRow();
        row.insertCell().textContent=name.replaceAll('_',' ');
        row.insertCell().textContent='₹'+value.toLocaleString('en-IN');
      }
      el('budget').append(table);
    }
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
  el('notice').scrollIntoView({block:'nearest'});
  const timer=setInterval(()=>el('notice').textContent=steps[++i%3],1800);
  try{
    const headers={'Content-Type':'application/json'};
    if(path==='resume'&&version)headers['If-Match']=version;
    const res=await fetch('/api/'+path,body?{method:'POST',headers,body:JSON.stringify(body)}:{});
    const data=await res.json();
    if(!res.ok||data.status==='error')throw Error(data.detail||data.message);
    version=res.headers.get('etag');
    if(data.status==='clarify' && body?.query)storage.original=body.query;
    else if(data.status!=='clarify')storage.removeItem('original');
    display(data,res.headers.get('X-Revision'));
  }catch(e){
    el('notice').textContent=e instanceof TypeError?'Unable to reach the planner. Check your connection and retry.':e.message;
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
    if(!trip.routing)return send('plan',{thread_id:trip.thread_id,query});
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
el('reset').onclick=()=>{forgetTrip();location.reload()};
el('pdf').onclick=async()=>{
  const c=trip.constraints;
  const filename='ThinkAway_'+c.destination.split(',')[0].replace(/[^a-z0-9-]/gi,'_')+'_'+c.start_date+'.pdf';
  el('pdf').disabled=true;
  try{
    const plan=el('result').cloneNode(true);
    plan.removeAttribute('id');
    plan.prepend(document.querySelector('header .identity').cloneNode(true));
    await html2pdf().set({filename,margin:10,jsPDF:{unit:'mm',format:'a4'},pagebreak:{mode:['css'],avoid:['.day','tr']}}).from(plan).toPdf()
      .get('pdf').then(pdf=>pdf.setProperties({
        title:'ThinkAway travel plan',
        author:'ThinkAway',
        subject:'Think smart. Get away.'
      })).save();
  }catch{
    el('notice').textContent='PDF export failed. Retry or use Print to save your plan.';
  }finally{
    el('pdf').disabled=false;
  }
};
if(storage.tid)send('state/'+storage.tid);
