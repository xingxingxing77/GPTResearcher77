const settingsBtn = [...document.querySelectorAll('.wd-top-actions button, .wd-side-action')].find(b => (b.textContent || '').trim() === '设置' || (b.textContent || '').includes('研究偏好'));
if (!settingsBtn) return 'NO_SETTINGS_BTN';
settingsBtn.click(); await sleep(900);
const layoutTriggers = [...document.querySelectorAll('button[aria-haspopup="listbox"]')].filter(b => (b.getAttribute('aria-label') || '').startsWith('Layout')).length;
const delBtns = document.querySelectorAll('.wd-recent-delete').length;
return JSON.stringify({ layoutSelectCount: layoutTriggers, deleteButtons: delBtns });
