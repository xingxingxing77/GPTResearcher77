window.__confirmLog = [];
window.confirm = (msg) => { window.__confirmLog.push(String(msg)); return false; };
