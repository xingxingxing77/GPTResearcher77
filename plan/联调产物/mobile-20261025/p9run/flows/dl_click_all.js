const links = [...document.querySelectorAll('.wm-toolbar a.wm-chip')];
const out = [];
for (const a of links) { a.click(); out.push((a.textContent || '').trim()); await sleep(3000); }
return JSON.stringify(out);
