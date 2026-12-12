// family.js: the parts of the family look that need a script (both pages of the browser edition).
//  - fsTrack(name): an anonymous GoatCounter event. Only the event name is sent, never data, settings or results;
//    without the counter (blocked, offline, a local copy) it does nothing.
//  - footer links with data-tab switch the page's tabs; downloads and the desktop links are counted.
//  - "Copy BibTeX" in the citation box.
(function () {
  "use strict";
  function track(name) {
    try { if (window.goatcounter && window.goatcounter.count) window.goatcounter.count({ path: name, title: name, event: true }); }
    catch (e) { /* counting is optional */ }
  }
  window.fsTrack = track;

  document.addEventListener("click", function (e) {
    const a = e.target && e.target.closest ? e.target.closest("a, [data-tab]") : null;
    if (!a) return;
    const tab = a.getAttribute("data-tab");
    if (tab) {
      const b = document.getElementById("tab-" + tab);
      if (b) { e.preventDefault(); b.click(); window.scrollTo(0, 0); b.focus(); }
      return;
    }
    const href = a.getAttribute("href") || "";
    if (a.hasAttribute("download")) track(href === "CITATION.cff" ? "fs-cite-cff" : "fs-download-file");
    else if (/desktop\.html$/.test(href)) track("fs-open-desktop");
    else if (/\/releases(\/|$)/.test(href)) track("fs-open-release");
  });

  const copy = document.getElementById("citeCopy"), bib = document.getElementById("citeBib"), ok = document.getElementById("citeOk");
  if (copy && bib) copy.addEventListener("click", function () {
    const done = function () { if (ok) { ok.hidden = false; setTimeout(function () { ok.hidden = true; }, 2500); } track("fs-cite-copy"); };
    const fallback = function () {                       // no clipboard API (older browser, insecure context): select the text
      const r = document.createRange(); r.selectNodeContents(bib);
      const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
      try { if (document.execCommand("copy")) done(); } catch (err) { /* the text stays selected for Ctrl+C */ }
    };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(bib.textContent).then(done, fallback);
    else fallback();
  });
})();
