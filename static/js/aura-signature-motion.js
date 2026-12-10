// Presentation only. No network requests, record changes, click interception,
// artificial delays, or dependency on animation completion.
(() => {
  const root = document.documentElement;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  let observer;
  const pause = () => root.classList.toggle('aura-motion-paused', document.hidden || reduced.matches);
  const configure = () => {
    pause();
    observer?.disconnect();
    if (reduced.matches || !('IntersectionObserver' in window)) return;
    observer = new IntersectionObserver(entries => {
      if (document.hidden || reduced.matches) return;
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('aura-instrument-arrived');
        observer.unobserve(entry.target);
      }
    }, {threshold: .2});
    document.querySelectorAll(':is(.aura-health-instrument,.demo-instrument):not(.aura-instrument-arrived)').forEach(el => observer.observe(el));
  };
  document.addEventListener('visibilitychange', configure);
  if (reduced.addEventListener) reduced.addEventListener('change', configure);
  else if (reduced.addListener) reduced.addListener(configure);
  configure();
})();
