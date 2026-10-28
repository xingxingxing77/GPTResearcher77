const trigger = document.querySelector('button[aria-haspopup="listbox"][aria-label^="研究来源"]');
if (!trigger) return 'NO_SOURCE_TRIGGER';
trigger.click(); await sleep(600);
const opt = [...document.querySelectorAll('li[role="option"]')].find(li => (li.textContent || '').includes('混合来源'));
if (!opt) return 'NO_HYBRID_OPTION';
opt.click(); await sleep(1800);
const docsArea = document.querySelector('input[type="file"]');
const ta0 = document.querySelector('textarea[aria-label="研究问题"]');
const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
setter.call(ta0, '结合本地《青砚》测试文档与网络来源，回答：青砚项目的回退阈值绑定哪个传感器、告警色值是什么？');
ta0.dispatchEvent(new Event('input', { bubbles: true }));
await sleep(800);
const ta = document.querySelector('textarea[aria-label="研究问题"]');
const start = document.querySelector('.wd-start');
if (!start) return 'NO_START:' + JSON.stringify({ docsArea: !!docsArea, taValue: (document.querySelector('textarea[aria-label=\"研究问题\"]') || {}).value?.slice(0, 30) });
const before = start.disabled;
start.click();
await sleep(5000);
const loadingNow = document.body.textContent.includes('研究进行中');
let last = 'clicked loading=' + loadingNow;
for (let i = 0; i < 4200; i++) {
  await sleep(500);
  const chip = document.querySelector('.wd-downloads a.wd-download');
  const banner = document.querySelector('.wd-status-banner');
  if (chip) { last = 'DONE chips'; break; }
  if (banner) { last = 'BANNER: ' + banner.textContent.trim().slice(0, 140); break; }
  if (!loadingNow && i > 12 && !document.querySelector('.wd-start')?.disabled) { last = 'NOT_STARTED: still on home, prompt=' + (ta.value || '').slice(0, 30); break; }
  if (i % 240 === 239) last = 'still running @' + Math.round(i / 2) + 's';
}
return JSON.stringify({ startWasDisabled: before, docsArea: !!docsArea, last });
