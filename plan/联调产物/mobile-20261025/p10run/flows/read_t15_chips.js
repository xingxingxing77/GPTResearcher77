const status = [...document.querySelectorAll('.wm-status span')].map(s => (s.textContent || '').trim()).join(' | ');
const chips = [...document.querySelectorAll('.wm-toolbar a.wm-chip, .wm-toolbar span.wm-chip')].map(el => ({ tag: el.tagName.toLowerCase(), text: (el.textContent || '').trim(), href: el.getAttribute('href') }));
const tabs = [...document.querySelectorAll('.wm-tabs button')].map(b => (b.textContent || '').trim());
return JSON.stringify({ status, chips, tabs });
