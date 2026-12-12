(() => {
    const form = document.getElementById('assessment-image-upload');
    if (!form) return;
    const status = document.getElementById('assessment-image-status');
    const button = form.querySelector('button');
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (button.disabled) return;
        button.disabled = true;
        status.textContent = 'Uploading privately…';
        try {
            const response = await fetch(form.action, {method: 'POST', body: new FormData(form), credentials: 'same-origin'});
            const payload = await response.json();
            if (!response.ok) throw new Error(payload.message || 'Upload not completed.');
            const option = document.createElement('option');
            option.value = payload.evidence.id;
            option.textContent = 'Evidence #' + payload.evidence.id + ' · private · pending review';
            const select = document.getElementById('assessment-evidence-select');
            select.append(option);
            select.value = option.value;
            status.textContent = 'Stored privately. Select the evidence for your finding.';
            form.reset();
        } catch (error) {
            status.textContent = 'Upload not confirmed. Check the evidence list before retrying. ' + error.message;
        } finally { button.disabled = false; }
    });
})();
