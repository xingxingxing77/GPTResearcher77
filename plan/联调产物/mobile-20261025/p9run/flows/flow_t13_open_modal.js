const tabBtn = [...document.querySelectorAll('.wm-tabbar button')].find(b => (b.textContent || '').includes('偏好'));
if (!tabBtn) return 'NO_PREF_TAB';
tabBtn.click(); await sleep(900);
const input = document.querySelector('input[type="file"]');
const trig = document.querySelector('button[aria-haspopup="listbox"][aria-label^="Report Source"]');
return JSON.stringify({ fileInputVisible: !!input, sourceLabel: trig ? trig.getAttribute('aria-label') : null, layoutSelectCount: [...document.querySelectorAll('button[aria-haspopup="listbox"]')].filter(b => (b.getAttribute('aria-label') || '').startsWith('Layout')).length });
