const typeTrigger = document.querySelector('button[aria-haspopup="listbox"][aria-label^="研究类型"]');
if (!typeTrigger) return 'NO_TYPE_TRIGGER';
typeTrigger.click(); await sleep(500);
const typeOpt = [...document.querySelectorAll('li[role="option"]')].find(li => (li.textContent || '').includes('深度研究'));
if (!typeOpt) return 'NO_DETAILED_OPTION';
typeOpt.click(); await sleep(800);
const ta = document.querySelector('textarea[aria-label="研究问题"]');
if (!ta) return 'NO_TEXTAREA';
const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
setter.call(ta, 'Key challenges and recent advances in retrieval-augmented generation (RAG)');
ta.dispatchEvent(new Event('input', { bubbles: true }));
await sleep(400);
const start = document.querySelector('.wd-start');
if (!start) return 'NO_START';
start.click();
let last = 'polling';
for (let i = 0; i < 4200; i++) {
  await sleep(500);
  const chip = document.querySelector('.wd-downloads a.wd-download');
  const banner = document.querySelector('.wd-status-banner');
  if (chip) { last = 'DONE chips'; break; }
  if (banner) { last = 'BANNER: ' + banner.textContent.trim().slice(0, 140); break; }
  if (i % 240 === 239) last = 'still running @' + Math.round(i / 2) + 's';
}
return last;
