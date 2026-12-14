(() => {
 const root=document.querySelector('#protocol'), pending=new Set();
 function progress(c){
   document.querySelector('#coverage').textContent=(c.critical?'Critical · ':'')+c.assessed+' of '+c.applicable+' assessed · '+c.excluded+' N/A';
   for(const el of root.querySelectorAll('[data-total]'))el.textContent=c.sections[el.dataset.total]||'Reopen to refresh';
 }
 progress(JSON.parse(document.querySelector('#initial-counts').textContent));
 function jump(el){el.scrollIntoView({block:'start'});}
 document.querySelector('#jump').onchange=e=>jump(document.getElementById(e.target.value));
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
   pending.add(box);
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
   box.busy=true;box.changed=false;pending.add(box);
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
       pending.delete(box);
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
 window.addEventListener('online',()=>pending.forEach(save));
 window.addEventListener('beforeunload',e=>{if(pending.size){e.preventDefault();e.returnValue='';}});
})();
