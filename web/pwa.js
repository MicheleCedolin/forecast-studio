/* Forecast Studio as an installable, offline web app (PWA): registers the service worker (sw.js), shows an
 * "Install as an app" button where the browser offers installation (Chrome, Edge, Android) or explains the
 * "Add to Home Screen" step on iPhone and iPad, a one-time "works offline" note, and an update notice when a new
 * release has been downloaded in the background. Does not touch the forecasting page itself. */
(function () {
  'use strict';
  const standalone = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

  /* ---- notice at the bottom of the page, one at a time */
  let box = null;
  function close() { if (box) { box.remove(); box = null; } }
  function notice(html, actions, sticky) {
    close();
    box = document.createElement('div'); box.className = 'pwanote'; box.setAttribute('role', 'status');
    const p = document.createElement('span'); p.innerHTML = html; box.appendChild(p);
    (actions || []).forEach((a) => {
      const b = document.createElement('button'); b.type = 'button'; b.textContent = a.label;
      b.className = a.secondary ? 'btn ghost small' : 'btn small';
      b.addEventListener('click', () => { if (a.run) a.run(); close(); }); box.appendChild(b);
    });
    const x = document.createElement('button'); x.type = 'button'; x.className = 'btn ghost small'; x.textContent = '×';
    x.title = 'Close'; x.setAttribute('aria-label', 'Close'); x.addEventListener('click', close); box.appendChild(x);
    document.body.appendChild(box);
    if (!sticky) { const me = box; setTimeout(() => { if (box === me) close(); }, 12000); }
  }

  /* ---- "Install as an app" in the masthead (browser page only) */
  let deferred = null;
  const head = document.querySelector('header.masthead');
  let inst = null;
  if (head) {
    const row = document.createElement('p'); row.className = 'install';
    inst = document.createElement('button'); inst.type = 'button'; inst.id = 'installApp'; inst.className = 'btn ghost small';
    inst.textContent = 'Install as an app'; inst.hidden = true;
    inst.title = 'Add Forecast Studio to this device: it then opens from the home screen or app list in its own window and works without internet';
    row.appendChild(inst); head.appendChild(row);
    if (ios && !standalone()) inst.hidden = false;      // Safari on iPhone/iPad has no install prompt: explain the step
    inst.addEventListener('click', async () => {
      if (deferred) {
        deferred.prompt();
        const r = await deferred.userChoice.catch(() => null);
        deferred = null; if (r && r.outcome === 'accepted') inst.hidden = true;
      } else if (ios) {
        notice('To install on iPhone or iPad: open this page in Safari, tap <b>Share</b> <span aria-hidden="true">⬆︎</span>, then <b>Add to Home Screen</b>.', [], true);
      }
    });
  }
  window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); deferred = e; if (inst) inst.hidden = standalone(); });
  window.addEventListener('appinstalled', () => {
    deferred = null; if (inst) inst.hidden = true;
    notice('Forecast Studio is installed. Open it from your home screen or app list; it also works offline.');
  });

  /* ---- service worker: only on the published page (where __BUILD__ has been replaced by the commit id) */
  const published = !/^__/.test('__BUILD__');
  if (!published || !('serviceWorker' in navigator) || !window.isSecureContext) return;
  let reloading = false;
  navigator.serviceWorker.addEventListener('controllerchange', () => { if (reloading) location.reload(); });
  function offerUpdate(w) {
    notice('A new version of Forecast Studio is ready. Reloading clears the current results.', [
      { label: 'Reload', run: () => { reloading = true; w.postMessage({ type: 'skip-waiting' }); } },
      { label: 'Later', secondary: true }], true);
  }
  function firstTime() {                                                // the "works offline" note: once per device
    try { if (localStorage.getItem('fs-offline-ready')) return false; localStorage.setItem('fs-offline-ready', '1'); } catch (e) { /* storage blocked */ }
    return true;
  }
  function watch(w) {
    if (!w) return;
    w.addEventListener('statechange', () => {
      if (w.state !== 'installed') return;
      if (navigator.serviceWorker.controller) offerUpdate(w);           // an older release controls this page
      else if (firstTime()) {
        notice('Forecast Studio is now saved on this device and works offline' +
          (deferred || (ios && !standalone()) ? '; you can also install it as an app.' : '.'));
      }
    });
  }
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('sw.js', { updateViaCache: 'none' }).then((reg) => {
      if (reg.waiting && navigator.serviceWorker.controller) offerUpdate(reg.waiting);
      watch(reg.installing);
      reg.addEventListener('updatefound', () => watch(reg.installing));
      setInterval(() => reg.update().catch(() => {}), 3600e3);         // long-lived app windows: check hourly
    }).catch(() => {});
  });
})();
