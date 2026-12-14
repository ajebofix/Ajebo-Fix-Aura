(() => {
  const form = document.querySelector('#af-finding');
  if (!form) return;
  const byId = id => document.getElementById('af-' + id);
  const sync = byId('sync'), retry = byId('retry'), images = byId('images');
  const token = form.elements.csrf_token.value, rev = form.elements.revision;
  const saved = JSON.parse(form.dataset.saved);
  const fields = () => [...form.querySelectorAll('select[name],textarea[name],input[name]:not([type=hidden]):not([type=checkbox])')];
  const cards = new Map();
  let dirty = false, busy = false, timer, tail = Promise.resolve(), submitting = false;
  function changed() {
    dirty = true;
    sync.textContent = 'Changes waiting to save';
    clearTimeout(timer);
    timer = setTimeout(save, 550);
  }
  async function save() {
    if (busy || !dirty) return;
    busy = true;
    dirty = false;
    retry.hidden = true;
    sync.textContent = 'Saving private draft…';
    const data = Object.fromEntries(fields().map(el => [el.name,el.value]));
    data.media = [...cards.keys()].join(',');
    try {
      const r = await fetch(form.dataset.compose,{method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':token},
        body: JSON.stringify({fields:data,version:Number(rev.value)}), signal:AbortSignal.timeout(18000)});
      if (r.status===409) throw Error('This draft changed elsewhere. Copy unsaved notes before reloading.');
      if (!r.ok || r.redirected) throw Error('Draft unconfirmed. Check your session or connection.');
      const result = await r.json();
      if (!Number.isInteger(result.version)) throw Error('Draft unconfirmed');
      rev.value = result.version;
      sync.textContent = 'Draft saved · pending photos must finish separately';
      if (dirty) changed();
    } catch(e) {
      dirty = true;
      sync.textContent = e.message;
      retry.hidden = false;
    } finally { busy = false; }
  }
  function add(parent,tag,text) {
    const el = document.createElement(tag);
    el.textContent = text || '';
    parent.append(el);
    return el;
  }
  function button(parent,text,action) {
    const b = add(parent,'button',text);
    b.type='button'; b.className='btn btn-secondary'; b.onclick=action;
    return b;
  }
  function card(file,source,existing) {
    if (images.children.length >= 16) {byId('message').textContent='16 attachments maximum.';return;}
    if (existing && cards.has(existing)) return;
    const box = add(images,'article'), status = add(box,'p','Waiting for consent');
    status.role='status';
    let uri, id, active=false, removed=false;
    if (file) {
      const preview = add(box,'img');
      preview.alt='Preview unavailable on this browser. Verify the saved file before use.';
      uri=URL.createObjectURL(file);
      preview.src=uri;
    }
    const bar = add(box,'progress'); bar.max=100; bar.value=0;
    const again = button(box,'Retry upload',()=>enqueue());
    again.hidden=true;
    const remove=button(box,'Detach',()=>{
      if(active)return;
      removed=true;
      if(uri)URL.revokeObjectURL(uri);
      if(id)cards.delete(id);
      box.remove();changed();
    });
    function linked(value) {
      id=String(value);
      if(cards.has(id)){
        if(uri)URL.revokeObjectURL(uri);
        box.remove();byId('message').textContent='Already attached · #'+id;return;
      }
      cards.set(id,box);
      status.textContent='Stored privately · #'+id;
      status.dataset.error='false';
      bar.hidden=again.hidden=true;
      const input=add(box,'input');input.type='hidden';input.name='evidence_id';input.value=id;
      for(const [key,label] of [['caption','Caption'],['annotation','Annotation · area and observed detail'],['captured','Captured at · local time if known']]){
        const field=add(add(box,'label',label),'input');
        field.name=key+'_'+id;field.maxLength=400;
        field.type=key==='captured'?'datetime-local':'text';
        field.value=saved[field.name]||'';
      }
      if(!existing)changed();
    }
    function send(){
      if(removed || id)return;
      if(!byId('consent').checked){
        status.textContent='Confirm consent, then retry.';again.hidden=false;return;
      }
      active=true;remove.disabled=true;again.hidden=true;
      return new Promise(resolve=>{
        const xhr=new XMLHttpRequest(), data=new FormData();
        for(const [key,value] of Object.entries({image:file,csrf_token:token,source,consent_confirmed:'true',modified:file.lastModified}))data.append(key,value);
        xhr.open('POST',form.dataset.upload);
        xhr.timeout=120000;xhr.responseType='json';
        xhr.upload.onprogress=e=>{
          if(e.lengthComputable)bar.value=Math.round(100*e.loaded/e.total);
          status.textContent=bar.value===100?'Verifying private storage…':'Uploading '+bar.value+'%';
        };
        xhr.onloadend=()=>{
          active=false;remove.disabled=false;
          if([200,201].includes(xhr.status)&&Number.isInteger(xhr.response?.id))linked(xhr.response.id);
          else {
            status.dataset.error='true';status.textContent=xhr.response?.message || 'Upload unconfirmed. Check sign-in and connection, then retry.';
            again.hidden=false;
          }
          resolve();
        };
        xhr.send(data);
      });
    }
    function enqueue(){again.hidden=true;status.textContent='Queued';tail=tail.then(send,send);}
    if(existing)linked(existing);else enqueue();
  }
  for(const id of (saved.media||'').split(',').filter(Boolean))card(null,null,id);
  for(const el of fields())if(Object.hasOwn(saved,el.name))el.value=saved[el.name];
  for(const picker of form.querySelectorAll('[data-source]'))picker.onchange=()=>{
    byId('message').textContent='';
    for(const file of picker.files){
      if(file.size>16777216){byId('message').textContent='Photo over 16 MB omitted. Crop it and select again.';continue;}
      card(file,picker.dataset.source);
    }
    picker.value='';
  };
  byId('existing').onchange=e=>{if(e.target.value){card(null,null,e.target.value);changed();e.target.value='';}};
  form.addEventListener('input',e=>{if(e.target.name && e.target.type!=='checkbox')changed();});
  retry.onclick=save;
  window.addEventListener('online',save);
  form.addEventListener('submit',e=>{
    if(busy||dirty||images.children.length!==cards.size||submitting){
      e.preventDefault();save();byId('message').textContent='Wait for draft confirmation and retry or detach unfinished photos. Then save finding again.';
      byId('message').scrollIntoView({block:'center'});return;
    }
    submitting=true;
  });
  window.addEventListener('beforeunload',e=>{
    if(!submitting&&(dirty||busy||images.children.length!==cards.size)){e.preventDefault();e.returnValue='';}
  });
})();
