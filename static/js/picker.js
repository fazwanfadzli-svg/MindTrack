// Searchable student picker for the counselor overview charts.
// Turns the plain <select id="student"> into a type-to-search box: matches name, username or student ID.
// Without JavaScript the select and its "Show" button still work.
(function () {
  const form = document.getElementById('picker');
  const select = document.getElementById('student');
  if (!form || !select) return;
  const opts = [...select.options].map(o => ({ value: o.value, text: o.textContent.trim(),
    search: (o.dataset.search || o.textContent).toLowerCase() }));
  const current = opts.find(o => o.value === select.value) || opts[0];

  const box = document.createElement('div');
  box.className = 'combo';
  box.innerHTML = '<input type="text" class="combo-input" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="combo-list" autocomplete="off" placeholder="Search name, username or student ID">' +
    '<ul class="combo-list" id="combo-list" role="listbox" hidden></ul>';
  const input = box.querySelector('input'), list = box.querySelector('ul');
  input.value = current.value ? current.text : '';
  input.setAttribute('aria-label', 'Choose a student for the charts');
  select.hidden = true;
  form.querySelector('.picker-go').style.display = 'none';
  form.querySelector('label').setAttribute('for', '');
  select.after(box);

  let shown = [], active = -1;
  function render(q) {
    q = q.trim().toLowerCase();
    shown = opts.filter(o => !o.value || !q || o.search.includes(q));
    list.innerHTML = '';
    shown.forEach((o, i) => {
      const li = document.createElement('li');
      li.setAttribute('role', 'option'); li.id = 'combo-opt-' + i; li.textContent = o.text;
      if (!o.value) li.classList.add('combo-all');
      if (o.value === select.value) li.setAttribute('aria-selected', 'true');
      li.addEventListener('mousedown', e => { e.preventDefault(); choose(o); });
      list.appendChild(li);
    });
    if (shown.length === 1) {
      const li = document.createElement('li'); li.className = 'combo-empty'; li.textContent = 'No student matches "' + q + '"'; list.appendChild(li);
    }
    active = -1; open(true);
  }
  function open(on) { list.hidden = !on; input.setAttribute('aria-expanded', on ? 'true' : 'false'); }
  function highlight(i) {
    [...list.querySelectorAll('[role=option]')].forEach((li, j) => li.classList.toggle('active', j === i));
    active = i;
    if (i >= 0) input.setAttribute('aria-activedescendant', 'combo-opt-' + i);
  }
  function choose(o) {
    select.value = o.value;
    input.value = o.value ? o.text : '';
    open(false);
    form.submit();
  }
  input.addEventListener('focus', () => { input.select(); render(''); });
  input.addEventListener('input', () => render(input.value));
  input.addEventListener('blur', () => { open(false); input.value = current.value ? current.text : ''; });
  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); if (list.hidden) render(input.value); highlight(Math.min(active + 1, shown.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); highlight(Math.max(active - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); const pick = shown[active] || shown.find(o => o.value) ; if (pick) choose(pick); }
    else if (e.key === 'Escape') { input.blur(); }
  });
})();
