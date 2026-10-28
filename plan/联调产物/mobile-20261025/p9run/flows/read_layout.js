const report = document.querySelector('.wd-report');
const copilot = document.querySelector('.wd-copilot');
const main = document.querySelector('.wd-report-main');
if (!report || !copilot || !main) return JSON.stringify({ report: !!report, copilot: !!copilot, main: !!main });
const r = copilot.getBoundingClientRect(), m = main.getBoundingClientRect();
return JSON.stringify({
  dataCopilot: report.getAttribute('data-copilot'),
  cols: getComputedStyle(report).gridTemplateColumns,
  copilotLeft: Math.round(r.left), copilotTop: Math.round(r.top),
  mainRight: Math.round(m.right), mainTop: Math.round(m.top),
  copilotInsideMain: main.contains(copilot)
});
