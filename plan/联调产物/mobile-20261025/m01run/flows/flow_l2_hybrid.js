const trigger = document.querySelector('button[aria-haspopup="listbox"][aria-label^="研究来源"]');
if (!trigger) return 'NO_SOURCE_TRIGGER';
trigger.click(); await sleep(500);
const opt = [...document.querySelectorAll('li[role="option"]')].find(li => (li.textContent || '').includes('混合来源'));
if (!opt) return 'NO_LOCAL_OPTION';
opt.click(); await sleep(1000);
const libRow = [...document.querySelectorAll('li,span,div')].some(el => (el.textContent || '').trim() === 'm05-白域测试文档.txt');
const ta = document.querySelector('textarea[aria-label="研究问题"]');
if (!ta) return 'NO_TEXTAREA';
const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
setter.call(ta, 'Summarize the key challenges of retrieval-augmented generation, referencing both the local document and web sources.');
ta.dispatchEvent(new Event('input', { bubbles: true }));
await sleep(400);
const start = document.querySelector('.wd-start');
if (!start) return 'NO_START';
start.click();
let last = 'polling';
for (let i = 0; i < 3600; i++) {
  await sleep(500);
  const chip = document.querySelector('.wd-downloads a.wd-download');
  const banner = document.querySelector('.wd-status-banner');
  if (chip) { last = 'DONE chips'; break; }
  if (banner) { last = 'BANNER: ' + banner.textContent.trim().slice(0, 140); break; }
  if (i % 240 === 239) last = 'still running @' + Math.round(i / 2) + 's';
}
return JSON.stringify({ last, libRowVisible: libRow });
