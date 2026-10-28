const links = [...document.querySelectorAll('.wm-toolbar a.wm-chip')];
const report = [];
for (const a of links) {
  const href = a.href;
  a.click();
  await sleep(1500);
  let fetchInfo = null;
  try {
    const response = await fetch(href);
    const buf = await response.arrayBuffer();
    const head = new Uint8Array(buf.slice(0, 8));
    fetchInfo = { status: response.status, contentType: response.headers.get('content-type'), size: buf.byteLength, head: Array.from(head).map(b => b.toString(16).padStart(2, '0')).join(' ') };
  } catch (e) { fetchInfo = { error: String(e) }; }
  report.push({ text: (a.textContent || '').trim(), href, fetchInfo });
  await sleep(800);
}
return JSON.stringify(report);
