(() => {
  const form = document.querySelector('#af-finding');
  const pageToken = document.getElementById('af-page-csrf')?.value;
  async function storedFile(id, token) {
    const args={method:'POST',headers:{'X-CSRF-Token':token},cache:'no-store'};
    const grant=await fetch('/evidence/'+id+'/grant',args);
    if(!grant.ok||grant.redirected)throw Error('Private media access unavailable');
    const {grant_token,content_endpoint}=await grant.json();
    if(content_endpoint!=='/evidence/'+id+'/content'||!grant_token)throw Error('Private media grant unconfirmed');
    const response=await fetch(content_endpoint,{...args,body:new URLSearchParams({grant_token})});
    if(!response.ok||response.redirected)throw Error('Could not retrieve private media');
    return response.blob();
  }
  function download(blob,id) {
    const ext=({'image/jpeg':'jpg','image/png':'png','image/webp':'webp','video/mp4':'mp4'})[blob.type]||'bin';
    const url=URL.createObjectURL(blob),a=document.createElement('a');
    a.href=url;a.download='aura-evidence-'+id+'.'+ext;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
  }
  document.querySelectorAll('[data-evidence-download]').forEach(btn=>btn.onclick=async()=>{
    const label=btn.textContent;btn.disabled=true;btn.textContent='Preparing private download…';
    try { download(await storedFile(btn.dataset.evidenceDownload,pageToken),btn.dataset.evidenceDownload); btn.textContent=label; }
    catch { btn.textContent='Download unavailable — retry'; }
    finally { btn.disabled=false; }
  });
  if (!form) return;
  const byId = id => document.getElementById('af-' + id);
  const sync = byId('sync'), retry = byId('retry'), images = byId('images');
  const token = form.elements.csrf_token.value, rev = form.elements.revision;
  const saved = JSON.parse(form.dataset.saved);
  const fields = () => [...form.querySelectorAll('select[name],textarea[name],input[name]:not([type=hidden])')];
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
    const data = Object.fromEntries(fields().map(el => [el.name,el.type==='checkbox'?(el.checked?'yes':'no'):el.value]));
    data.media = [...cards.keys()].join(',');
    try {
      const r = await fetch(form.dataset.compose,{method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':token},
        body: JSON.stringify({fields:data,version:Number(rev.value)}), signal:AbortSignal.timeout(18000)});
      if (r.status===409) throw Error('This draft changed elsewhere. Copy unsaved notes before reloading.');
      if (!r.ok || r.redirected) throw Error('Draft unconfirmed. Check your session or connection.');
      const result = await r.json();
      if (!Number.isInteger(result.version)) throw Error('Draft unconfirmed');
      rev.value = result.version;
      sync.textContent = 'Draft saved on Aura · tap Save finding to add it to the record';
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
  const isVideo=file=>Boolean(file&&(file.type.startsWith('video/')||/\.(mov|mp4|m4v)$/i.test(file.name)));
  async function optimizePhoto(file){
    let bitmap;
    try { if(typeof createImageBitmap==='function')bitmap=await createImageBitmap(file); }catch{}
    if(!bitmap){
      const data=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result);r.onerror=reject;r.readAsDataURL(file);});
      bitmap=await new Promise((resolve,reject)=>{const img=new Image();img.onload=()=>resolve(img);img.onerror=reject;img.src=data;});
    }
    const w=bitmap.width||bitmap.naturalWidth,h=bitmap.height||bitmap.naturalHeight;
    if(!w||!h||w*h>60000000){bitmap.close?.();throw Error('Photo exceeds phone decoding limit');}
    const ratio=Math.min(1,4096/Math.max(w,h)),canvas=document.createElement('canvas');
    canvas.width=Math.max(1,Math.round(w*ratio));canvas.height=Math.max(1,Math.round(h*ratio));
    const ctx=canvas.getContext('2d');if(!ctx){bitmap.close?.();throw Error('Photo optimization unavailable');}
    ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
    bitmap.close?.();
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',0.92));
    canvas.width=canvas.height=1;
    if(!blob||blob.size>16777216)throw Error('Optimized photo too large');
    return new File([blob],file.name.replace(/\.[^.]+$/,'')+'.jpg',{type:'image/jpeg',lastModified:file.lastModified});
  }
  function card(file,source,existing) {
    if (images.children.length >= 16) {byId('message').textContent='16 attachments maximum.';return;}
    if (existing && (!/^\d{1,9}$/.test(existing)||cards.has(existing))) return;
    const box = add(images,'article'), status = add(box,'p','Waiting for consent');
    status.role='status';
    let id, active=false, removed=false, release, previewURL, optimized=false, uploadFile=file;
    const preview = add(box,'img');
    preview.hidden=true;
    preview.alt='Private evidence preview';
    const videoPreview=add(box,'video');videoPreview.hidden=true;videoPreview.controls=true;videoPreview.playsInline=true;videoPreview.preload='metadata';
    function show(file) {
      const reader = new FileReader();
      reader.onload=()=>{
        if(removed)return;
        preview.onload=()=>{preview.hidden=false;};
        preview.src=reader.result;
      };
      reader.readAsDataURL(file);
    }
    async function verify() {
      if(!id||removed)return;
      try {
        const blob=await storedFile(id,token);
        if(['image/jpeg','image/png','image/webp'].includes(blob.type)&&blob.size<=5242880){
          show(blob);status.textContent='Stored photo verified · #'+id;
        } else if(blob.type==='video/mp4'&&blob.size<=33554432){
          if(previewURL)URL.revokeObjectURL(previewURL);
          previewURL=URL.createObjectURL(blob);videoPreview.src=previewURL;videoPreview.hidden=false;
          status.textContent='Stored video verified · #'+id+' · play before approving';
        } else throw Error('Unsupported preview');
        if(release)release.disabled=false;
      } catch {
        status.textContent='Preview unavailable · #'+id+' · retry before approving';
      }
    }
    const bar = add(box,'progress'); bar.max=100; bar.value=0;
    const again = button(box,'Retry upload',()=>enqueue());
    again.hidden=true;
    const remove=button(box,'Detach',()=>{
      if(active)return;
      removed=true;

      if(previewURL)URL.revokeObjectURL(previewURL);
      if(id)cards.delete(id);
      box.remove();changed();
    });
    function linked(value) {
      id=String(value);
      if(cards.has(id)){

        box.remove();byId('message').textContent='Already attached · #'+id;return;
      }
      cards.set(id,box);
      status.textContent=(existing?'Selected · #':'Stored privately · #')+id;
      button(box,'View stored media',verify);
      button(box,'Download file',async()=>{try{download(await storedFile(id,token),id);}catch{status.textContent='Download unavailable. Retry.';}});
      status.dataset.error='false';
      bar.hidden=again.hidden=true;
      const input=add(box,'input');input.type='hidden';input.name='evidence_id';input.value=id;
      const releaseLabel=add(box,'label',' I reviewed this file and confirm consent to include it in the client report (photos in PDF; clips separately).');
      release=document.createElement('input');release.type='checkbox';release.name='release_'+id;release.value='yes';release.checked=saved[release.name]==='yes';release.disabled=true;releaseLabel.prepend(release);
      if(!existing)verify();
      for(const [key,label] of [['caption','Caption'],['annotation','Annotation · area and observed detail'],['captured','Captured at · local time if known']]){
        const field=add(add(box,'label',label),'input');
        field.name=key+'_'+id;field.maxLength=400;
        field.type=key==='captured'?'datetime-local':'text';
        field.value=saved[field.name]||'';
      }
      if(!existing)changed();
    }
    async function send(){
      if(removed || id)return;
      if(!byId('consent').checked){
        status.textContent='Confirm consent, then retry.';again.hidden=false;return;
      }
      active=true;remove.disabled=true;again.hidden=true;bar.hidden=false;bar.value=0;
      try {
        if(!isVideo(file)&&file.size>16777216&&!optimized){
          status.textContent='Optimizing phone photo…';uploadFile=await optimizePhoto(file);optimized=true;
        }
        const transmit=()=>new Promise(resolve=>{
          const xhr=new XMLHttpRequest(), data=new FormData();
          for(const [key,value] of Object.entries({image:uploadFile,csrf_token:token,source,consent_confirmed:'true',modified:file.lastModified}))data.append(key,value);
          xhr.open('POST',form.dataset.upload);xhr.timeout=180000;xhr.responseType='json';
          xhr.upload.onprogress=e=>{
            if(e.lengthComputable)bar.value=Math.round(100*e.loaded/e.total);
            status.textContent=bar.value===100?'Verifying private storage…':'Uploading '+bar.value+'%';
          };
          xhr.onloadend=()=>resolve({status:xhr.status,response:xhr.response});
          xhr.send(data);
        });
        let result=await transmit();
        if(result.status===400&&!isVideo(file)&&!optimized&&/decode|unreadable|megapixels|type does not match/i.test(result.response?.message||'')){
          status.textContent='Optimizing compatible phone copy…';bar.value=0;
          try {uploadFile=await optimizePhoto(file);optimized=true;result=await transmit();}
          catch {throw Error('Phone could not decode this original. Open it in Photos, edit or export a compatible copy, then reselect.');}
        }
        if([200,201].includes(result.status)&&Number.isInteger(result.response?.id))linked(result.response.id);
        else throw Error(result.response?.message || 'Upload unconfirmed. Check sign-in and connection, then retry.');
      } catch(e){
        status.dataset.error='true';status.textContent=e.message;again.hidden=false;
      } finally{active=false;remove.disabled=false;}
    }
    function enqueue(){again.hidden=true;status.textContent='Queued';tail=tail.then(send,send);}
    if(existing)linked(existing);else enqueue();
  }
  for(const id of (saved.media||'').split(',').filter(Boolean))card(null,null,id);
  for(const el of fields())if(Object.hasOwn(saved,el.name)){
    if(el.type==='checkbox')el.checked=saved[el.name]==='yes';
    else el.value=saved[el.name];
  }
  function bodyArea(){
    const visible=form.elements.system.value==='bodywork_status';
    byId('body-area').hidden=!visible;
    if(!visible)form.elements.body_area.value='';
  }
  bodyArea();
  const target=form.elements.target_finding_id;
  function targetMode(){
    const selected=Boolean(target.value);
    byId('target-note').hidden=!selected;
    byId('finding-fields').hidden=selected;
    byId('recommendation-fields').hidden=selected;
    form.elements.statement.required=!selected;
    if(selected)byId('target-note').textContent='Existing wording: '+target.selectedOptions[0].dataset.statement+' · This wording will be preserved.';
  }
  if(target){targetMode();target.addEventListener('change',targetMode);}
  form.elements.system.addEventListener('change',bodyArea);
  for(const detail of form.querySelectorAll('details')){
    if([...detail.querySelectorAll('[name]')].some(el=>el.type==='checkbox'?el.checked:!!saved[el.name] && el.value!=='ajebo_fix'))detail.open=true;
  }
  for(const picker of form.querySelectorAll('[data-source]'))picker.onchange=()=>{
    byId('message').textContent='';
    for(const file of picker.files){
      if(file.size>33554432){byId('message').textContent=isVideo(file)?'Clip over 32 MB. Trim it in Photos and reselect.':'Photo over 32 MB. Crop or export a smaller copy.';continue;}
      card(file,picker.dataset.source);
    }
    picker.value='';
  };
  byId('existing').onchange=e=>{if(e.target.value){card(null,null,e.target.value);changed();e.target.value='';}};
  form.addEventListener('input',e=>{if(e.target.name)changed();});
  retry.onclick=save;
  window.addEventListener('online',save);
  form.addEventListener('submit',e=>{
    if(busy||dirty||images.children.length!==cards.size||submitting){
      e.preventDefault();save();byId('message').textContent='Wait for draft confirmation and retry or detach unfinished media. Then save finding again.';
      byId('message').scrollIntoView({block:'center'});return;
    }
    submitting=true;
  });
  window.addEventListener('beforeunload',e=>{
    if(!submitting&&(dirty||busy||images.children.length!==cards.size)){e.preventDefault();e.returnValue='';}
  });
})();
