(() => {
 const root=document.querySelector('#protocol'), pending=new Set();
 function progress(c){
   document.querySelector('#observation-count').textContent=c.observations+' observations saved · '+c.investigating+' awaiting investigation';
   document.querySelector('#coverage').textContent=(c.critical?'Critical · ':'')+c.assessed+' of '+c.applicable+' assessed · '+c.excluded+' N/A';
   for(const el of root.querySelectorAll('[data-total]'))el.textContent=c.sections[el.dataset.total]||'Reopen to refresh';
 }
 progress(JSON.parse(document.querySelector('#initial-counts').textContent));
 const picker=document.querySelector('#jump'), sections=[...root.querySelectorAll('.af-section')];
 function jump(el){if(el)el.scrollIntoView({block:'start'});}
 function choose(id,scroll=true){
   const active=sections.find(el=>el.id===id)||sections[0];
   for(const el of sections)el.hidden=el!==active;
   picker.value=active.id;
   if(scroll)jump(active);
 }
 picker.onchange=e=>choose(e.target.value);
 root.querySelectorAll('a[href^="#"]').forEach(link=>link.addEventListener('click',e=>{
   const id=link.getAttribute('href').slice(1);
   if(sections.some(el=>el.id===id)){e.preventDefault();choose(id);}
 }));
 choose(location.hash.slice(1)||picker.value,false);
 function globalStatus(){
   const count=root.querySelectorAll('[data-item][data-version]:not(template *)');
   const saved=[...count].filter(el=>Number(el.dataset.version)>0).length;
   document.querySelector('#protocol-save-state').textContent=pending.size ?
      pending.size+' entries waiting for confirmation · '+saved+' saved' :
      saved+' entries saved on Aura';
 }
 function add(section){
   const box=section.querySelector('template').content.firstElementChild.cloneNode(true);
   const kind=box.dataset.kind;
   box.dataset.item=kind+'-'+Array.from(crypto.getRandomValues(new Uint8Array(8)),b=>b.toString(16).padStart(2,'0')).join('');
   section.insertBefore(box,section.querySelector('template'));
   box.open=true;
   jump(box);
   return box;
 }
 function changed(box){
   pending.add(box);globalStatus();
   box.querySelector('[role=status]').textContent='Waiting to save…';
   box.changed=true;
   clearTimeout(box.timer);box.timer=setTimeout(()=>save(box),750);
 }
 async function save(box){
   if(box.busy)return;
   const fields={};
   for(const el of box.querySelectorAll('[name]')){
     fields[el.name]=el.type==='checkbox'?(el.checked?'yes':'no'):el.multiple?[...el.selectedOptions].map(o=>o.value).join(','):el.value;
   }
   const status=box.querySelector('[role=status]');
   box.busy=true;box.changed=false;pending.add(box);globalStatus();
   status.textContent='Saving…';
   try{
     const response=await fetch(location.pathname,{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':root.dataset.csrf},
       body:JSON.stringify({key:box.dataset.item,fields,version:+box.dataset.version}),signal:AbortSignal.timeout(18000)});
     const data=await response.json();
     if(!response.ok||!Number.isInteger(data.version))throw Error(data.message||'No confirmation. Check the entry and retry.');
     box.dataset.version=data.version;
     progress(data.counts);
     if(!box.changed){
       if(data.interpretation)box.querySelector('[name=Interpretation]').value=data.interpretation;
       status.textContent='Saved · revision '+data.version;
       box.querySelector('summary span').textContent=box.querySelector('[name=State]')?.selectedOptions[0].text||fields['Reported symptom']||fields.Panel||fields.Type||fields.Code||'Saved';
       pending.delete(box);globalStatus();
     }
   }catch(e){status.textContent='Unsaved · '+e.message+' Use Save entry to retry.';}
   finally{box.busy=false;if(box.changed)changed(box);}
 }
 root.addEventListener('input',e=>{
   const box=e.target.closest('[data-item]');
   if(!box)return;
   const release=box.querySelector('[name=Release]');
   if(release&&release!==e.target)release.checked=false;
   changed(box);
 });
 root.addEventListener('click',e=>{
   const b=e.target.closest('button');
   if(!b)return;
   if(b.hasAttribute('data-save')){const box=b.closest('[data-item]');clearTimeout(box.timer);save(box);}
   if(b.dataset.new)add(b.closest('section'));
   if(b.dataset.panel){
     const box=add(b.closest('section'));
     box.querySelector('[name=Panel]').value=b.dataset.panel;
     changed(box);
   }
 });
 document.querySelector('#protocol-billing')?.addEventListener('submit',e=>{if(pending.size){e.preventDefault();document.querySelector('#protocol-save-state').textContent='Save pending entries before opening Billing.';}});
 window.addEventListener('online',()=>pending.forEach(save));
 globalStatus();
 window.addEventListener('beforeunload',e=>{if(pending.size){e.preventDefault();e.returnValue='';}});
})();
