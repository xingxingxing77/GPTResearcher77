const statuses = [...document.querySelectorAll('ul.space-y-1 li')].map(li => li.textContent.trim());
const files = [...document.querySelectorAll('ul.divide-y li')].map(li => li.textContent.trim());
const errorText = [...document.querySelectorAll('p')].find(p => (p.className || '').toString().includes('text-red-400'));
const modalOpen = !!document.querySelector('.settings-modal-close');
return JSON.stringify({ modalOpen, statuses, files, errorText: errorText ? errorText.textContent.trim() : null, confirmLog: window.__confirmLog || null });
