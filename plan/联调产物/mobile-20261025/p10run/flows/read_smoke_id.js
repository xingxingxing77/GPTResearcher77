const hist = JSON.parse(localStorage.getItem('researchHistory') || '[]');
const chips = [...document.querySelectorAll('.wm-toolbar a.wm-chip, .wm-toolbar span.wm-chip')].map(el => ({ tag: el.tagName.toLowerCase(), text: (el.textContent || '').trim(), href: el.getAttribute('href') }));
return JSON.stringify({ count: hist.length, id: hist[0] ? hist[0].id : null, question: hist[0] ? hist[0].question : null, chips });
