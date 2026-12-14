"""Patch the exact current Vercel Billing static module, without changing auth.

Usage: python patch_native_billing_app.py original.js output.js
Upload output to a *new* versioned asset and update only that asset reference
in the existing Vercel index. Retain the previous deployment for rollback.
"""
import hashlib
import sys
from pathlib import Path

EXPECTED = "f31a13d3fe896cfe55540ca9fb0c562724718956a222d20da2b16d0ad90bfa2f"
OLD_BOOT = "const restored=await restoreWorkspaceAfterBoot();if(!restored)setView('dashboard')"
NEW_BOOT = "const restored=await restoreWorkspaceAfterBoot();if(!restored)setView('dashboard');await openAuraHandoff()"
HANDOFF = r"""
// AURA_NATIVE_HANDOFF_V1: identifiers are only navigation hints. Native Billing
// session and existing Supabase RLS still govern every query and mutation.
async function openAuraHandoff(){
    const params=new URLSearchParams(location.search);
    const kind=params.get('aura_open'), id=params.get('id');
    if(!kind)return;
    const isUuid=value=>typeof value==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
    if(!isUuid(id)||!['job','document','vehicle'].includes(kind)){
        toast('Invalid Aura Billing link');return;
    }
    // Don't overwrite a recovered, unsaved unrelated native draft.
    if(['editor','job_editor'].includes(state.view)){
        toast('An unsaved Billing draft was recovered. Save it, then reopen the Aura link.');
        return;
    }
    try{
        if(kind==='job'){
            const job=normJob(await db.getJob(id));
            if(!job||job.id!==id)throw new Error('Job unavailable');
            if(job.status==='draft'){
                job._loadedVersion=Number(job.version||1);
                job._originalCommercial=JSON.stringify({options:job.options||[],adjustments:job.adjustments||[],selected_option_key:job.selected_option_key||null});
                state.editingJob=job;setView('job_editor');
                toast('Aura scope received. Confirm all prices before generating a document.');
            }else{state.previewingJob=job;setView('job_preview')}
        }else if(kind==='document'){
            const doc=await db.getDocument(id);
            if(!doc||doc.id!==id)throw new Error('Document unavailable');
            state.previewingDoc=doc;setView('preview');
        }else{
            const client=state.clients.find(c=>c.id===params.get('client'));
            if(!client||!client.billing_vehicles?.some(v=>v.id===id))throw new Error('Vehicle unavailable');
            setView('clients');
            const card=document.querySelector('[data-client-id="'+client.id+'"]');
            if(!card)throw new Error('Client unavailable');
            const vehicle=card.querySelector('[data-vehicle-id="'+id+'"]');
            if(vehicle)vehicle.closest('.summary-line')?.classList.add('aura-handoff-vehicle');
            card.scrollIntoView({block:'start'});
            const newJob=card.querySelector('[data-action="new-job"]');
            if(newJob)newJob.onclick=()=>{startNewJob(client);state.editingJob.vehicle_id=id;renderJobEditor(container())};
        }
        // Prevent stale handoffs when the user reloads after completing work.
        const url=new URL(location.href);
        for(const k of ['aura_open','id','client'])url.searchParams.delete(k);
        history.replaceState(history.state,'',url.pathname+url.search+url.hash);
    }catch(err){toast('The linked Aura Billing record is not available to this account.');}
}
"""


def patch(source):
    if hashlib.sha256(source.encode()).hexdigest() != EXPECTED:
        raise ValueError("Billing source changed. Review the new version before patching.")
    if source.count(OLD_BOOT) != 1:
        raise ValueError("Billing boot integration anchor changed.")
    result = source.replace(OLD_BOOT, NEW_BOOT) + "\n" + HANDOFF
    # A new Aura draft is a pricing worksheet, never a priced authorization.
    # Block native UI generation until positive prices have been reviewed.
    for fn in ("generateEstimateForJob", "generateInvoiceForJob"):
        anchor = "async function " + fn + "(j) {"
        guard = """
  if (String(j.title||'').includes(' · Aura consultation #') &&
      (!(j.options||[]).some(o=>(o.items||[]).length) ||
       (j.options||[]).some(o=>(o.items||[]).some(i=>!String(i.description||'').trim()||
          !Number.isFinite(Number(i.unit_price))||Number(i.unit_price)<=0)))) {
    toast('Complete and review the Aura job prices before generating a financial document.');
    return;
  }
"""
        if result.count(anchor) != 1:
            raise ValueError("Billing price guard anchor changed.")
        result = result.replace(anchor,anchor + guard)
    return result


if __name__ == "__main__":
    inp,out=map(Path,sys.argv[1:3])
    out.write_bytes(patch(inp.read_bytes().decode()).encode())
