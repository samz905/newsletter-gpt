// Light up the margin quotes a sentence rests on, on hover or keyboard focus.
for (const sentence of document.querySelectorAll('.sentence')) {
  const notes = sentence.dataset.cites.trim().split(/\s+/).map((id) => document.getElementById(id)).filter(Boolean);
  const set = (on) => {
    sentence.classList.toggle('lit', on);
    notes.forEach((n) => n.classList.toggle('lit', on));
    // the quote list scrolls on its own; bring the first lit quote into it without moving the page
    if (on && notes[0]) notes[0].parentElement.scrollTop = notes[0].offsetTop - notes[0].parentElement.offsetTop;
  };
  sentence.addEventListener('mouseenter', () => set(true));
  sentence.addEventListener('mouseleave', () => set(false));
  sentence.addEventListener('focus', () => set(true));
  sentence.addEventListener('blur', () => set(false));
}
