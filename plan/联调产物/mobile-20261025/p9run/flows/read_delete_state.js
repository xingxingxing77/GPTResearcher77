const slots = document.querySelectorAll('.wd-recent-slot').length;
const sideItems = document.querySelectorAll('.wd-side-item').length;
const navCount = (document.querySelector('.wd-nav-count') || {}).textContent;
const questions = [...document.querySelectorAll('.wd-recent-question')].map(e => e.textContent);
const deleteButtons = document.querySelectorAll('.wd-recent-delete').length;
return JSON.stringify({ slots, sideItems, navCount, questions, deleteButtons });
