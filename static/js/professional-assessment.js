// Keep unsaved sensitive draft selections in page memory only, never browser storage.
(() => {
    const panel = document.getElementById('system-draft');
    if (!panel) return;
    const controls = [...panel.querySelectorAll('select')];
    const status = document.getElementById('system-save-status');
    const retry = document.getElementById('system-save-retry');
    const finalize = document.getElementById('assessment-finalize');
    const main=panel.closest('form');
    const mainStatus=document.getElementById('main-draft-status');
    let notesDirty=false, submitting=false;
    main.addEventListener('input',event=>{
        if(panel.contains(event.target))return;
        notesDirty=true;
        if(mainStatus)mainStatus.textContent='Unsaved notes · Save Draft before leaving or finalizing.';
        if(finalize)finalize.disabled=true;
    });
    let busy = false;
    let blocked = false;
    const pending = () => controls.filter(c => c.value !== c.dataset.previous);
    async function save() {
        if (busy || blocked) return;
        busy = true;
        if (finalize) finalize.disabled = true;
        try {
            while (pending().length) {
                const control = pending()[0];
                const value = control.value;
                status.textContent = 'Saving system selection…';
                const response = await fetch(panel.dataset.saveUrl, {
                    method: 'POST', credentials: 'same-origin', cache: 'no-store',
                    headers: {'Content-Type': 'application/json', 'X-CSRF-Token': document.querySelector('meta[name="csrf-token"]').content},
                    body: JSON.stringify({field: control.name, value, previous: control.dataset.previous}),
                });
                if (response.status === 409) {
                    blocked = true;
                    throw new Error('Draft changed elsewhere or was finalized. Reload before continuing.');
                }
                if (!response.ok) throw new Error('Not saved. Keep this page open and retry when connected.');
                const result = await response.json();
                control.dataset.previous = result.saved;
                document.getElementById('riskLevel').textContent = result.risk.label;
                document.getElementById('riskScore').textContent = result.risk.score ?? 'Incomplete';
            }
            status.textContent = pending().length ? 'More changes waiting…' : 'System selections saved.';
            retry.hidden = !pending().length;
        } catch (error) {
            status.textContent = error.message;
            retry.hidden = blocked;
        } finally {
            busy = false;
            if (finalize) finalize.disabled = blocked || pending().length > 0 || notesDirty;
        }
    }
    for (const control of controls) control.addEventListener('change', save);
    retry.addEventListener('click', save);
    window.addEventListener('online', save);
    window.addEventListener('beforeunload', event => {
        if (!submitting && (pending().length || notesDirty)) { event.preventDefault(); event.returnValue = ''; }
    });
    main.addEventListener('submit', event => {
        if (blocked || busy || pending().length) {
            event.preventDefault();
            status.textContent = 'Wait until selections are saved before saving the full draft.';
        } else { submitting=true; }
    });
})();
