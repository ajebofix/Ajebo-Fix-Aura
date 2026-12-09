// Progressive record navigation. No new data access or mutation handlers.
// Without JS all sections and existing anchor links remain visible.
(() => {
  const dock = document.querySelector('.aura-record-dock');
  if (!dock) return;
  const groups = [...document.querySelectorAll('.aura-record-group')];
  const links = [...dock.querySelectorAll('a[href^="#"]')];
  const all = dock.querySelector('.aura-record-show-all');
  if (!groups.length || !all) return;
  let showAll = false;
  const target = hash => {
    try { return document.getElementById(decodeURIComponent(hash.slice(1))); }
    catch (_) { return null; }
  };
  const groupFor = hash => target(hash)?.closest('.aura-record-group');
  const activate = group => {
    if (!group) return;
    groups.forEach(g => { g.hidden = !showAll && g !== group; });
    links.forEach(link => {
      if (groupFor(link.hash) === group && !showAll) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    });
  };
  all.hidden = false;
  all.setAttribute('aria-pressed','false');
  all.addEventListener('click', () => {
    showAll = !showAll;
    all.setAttribute('aria-pressed', String(showAll));
    all.textContent = showAll ? 'Show selected section' : 'Show all';
    activate(groupFor(location.hash) || groups[0]);
  });
  document.addEventListener('click', event => {
    const link = event.target.closest?.('a[href^="#"]');
    if (!link) return;
    const group = groupFor(link.hash);
    if (group) activate(group);
  });
  window.addEventListener('hashchange', () => activate(groupFor(location.hash) || groups[0]));
  activate(groupFor(location.hash) || groups[0]);
  if (location.hash && groupFor(location.hash)) requestAnimationFrame(() => target(location.hash)?.scrollIntoView());
})();
