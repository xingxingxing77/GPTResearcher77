const ta = document.querySelector('textarea[aria-label="追问内容"]');
if (!ta) return 'NO_CHAT_INPUT';
const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
setter.call(ta, '这份报告里提到的最主要挑战是什么？用两句话概括。');
ta.dispatchEvent(new Event('input', { bubbles: true }));
await sleep(300);
const send = [...document.querySelectorAll('button')].find(b => (b.textContent || '').trim().startsWith('发送'));
if (!send) return 'NO_SEND';
send.click();
let last = 'polling';
for (let i = 0; i < 600; i++) {
  await sleep(500);
  const msgs = document.querySelectorAll('.wd-chat-message');
  const assistant = [...msgs].find(m => m.getAttribute('data-role') === 'assistant');
  const sendBtn = [...document.querySelectorAll('button')].find(b => (b.textContent || '').trim().startsWith('发送'));
  if (assistant && sendBtn && !sendBtn.disabled) { last = 'DONE assistant'; break; }
  if (i % 120 === 119) last = 'still running @' + Math.round(i / 2) + 's';
}
const msgs = [...document.querySelectorAll('.wd-chat-message')].map(m => ({ role: m.getAttribute('data-role'), len: m.textContent.length, head: m.textContent.slice(0, 150) }));
return JSON.stringify({ last, messages: msgs });
