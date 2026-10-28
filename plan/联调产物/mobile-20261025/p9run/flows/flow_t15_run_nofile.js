const ta = document.querySelector('textarea[aria-label="研究问题"]');
if (!ta) return 'NO_TEXTAREA';
const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
setter.call(ta, 'P9 NOFILE 导出验证');
ta.dispatchEvent(new Event('input', { bubbles: true }));
await sleep(400);
const start = document.querySelector('.wm-start');
if (!start) return 'NO_START';
start.click();
let completed = false;
for (let i = 0; i < 90; i++) {
  await sleep(500);
  if (document.querySelector('.wm-toolbar a.wm-chip')) { completed = true; break; }
}
const chips = [...document.querySelectorAll('.wm-toolbar a.wm-chip, .wm-toolbar span.wm-chip')].map(el => ({ tag: el.tagName.toLowerCase(), text: (el.textContent || '').trim(), href: el.getAttribute('href') }));
return JSON.stringify({ completed, chips });
