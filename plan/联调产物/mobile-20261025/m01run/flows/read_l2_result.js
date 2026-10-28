const chips = [...document.querySelectorAll('.wd-downloads a.wd-download, .wd-downloads span.wd-download')].map(el => ({ tag: el.tagName.toLowerCase(), text: (el.textContent || '').trim(), href: el.getAttribute('href') }));
const tabs = [...document.querySelectorAll('.wd-tab')].map(b => (b.textContent || '').trim());
const banner = document.querySelector('.wd-status-banner') ? document.querySelector('.wd-status-banner').textContent.trim() : null;
const meta = document.querySelector('.wd-report-meta') ? document.querySelector('.wd-report-meta').textContent.trim() : null;
const title = document.querySelector('.wd-report-title') ? document.querySelector('.wd-report-title').textContent.trim() : null;
const body = document.querySelector('.wd-prose');
const stop = [...document.querySelectorAll('button')].some(b => (b.textContent || '').includes('停止接收'));
return JSON.stringify({ title, meta, banner, tabs, chips, stillLoading: stop, bodyLen: body ? body.textContent.length : 0, bodyHead: body ? body.textContent.slice(0, 260) : null });
