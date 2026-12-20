(function () {
  const csrf = document.querySelector('input[name=csrf]')?.value || document.body.dataset.csrf;
  const text = document.getElementById('text'), count = document.getElementById('count');
  const go = document.getElementById('go'), err = document.getElementById('err'), out = document.getElementById('out');
  const COLORS = { Normal: 'var(--normal)', Anxiety: 'var(--anxiety)', Depression: 'var(--depression)', Suicidal: 'var(--suicidal)' };
  const esc = s => s.replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  text.addEventListener('input', () => count.textContent = text.value.length);

  // Optional mood tap: a self-reported mood stored with the check-in (tap again to clear).
  let selfMood = null;
  document.querySelectorAll('#moodtap button').forEach(b => b.addEventListener('click', () => {
    const on = b.getAttribute('aria-pressed') !== 'true';
    document.querySelectorAll('#moodtap button').forEach(x => x.setAttribute('aria-pressed', 'false'));
    b.setAttribute('aria-pressed', String(on));
    selfMood = on ? Number(b.dataset.v) : null;
  }));
  const face = (name, size) => `<img class="face" src="/static/img/faces/${name}.svg" width="${size}" height="${size}" alt="">`;

  // Guiding questions: help students who don't know what to write.
  // Only the student's own answer is analysed, never the question.
  const TOPICS = {
    'Overall': ['How have you been feeling this past week, and what has been on your mind?',
                'If you had to describe your mood today in a few sentences, what would you say?',
                'What has been the hardest part of your days lately?'],
    'Sleep & energy': ['How have you been sleeping lately, and how do you feel when you wake up?',
                       'How is your energy through the day? Do you feel tired, or restless?',
                       'Has your appetite or daily routine changed recently?'],
    'Studies': ['How do you feel about your studies and your upcoming deadlines or exams?',
                'What worries you most about your academic work right now?',
                'Do you still feel interested in your studies, or does it feel like a struggle?'],
    'People': ['How have you been feeling around your friends and family?',
               'Is there anyone you feel you can talk to when things get hard?',
               'Have you felt lonely or left out recently?'],
    'Worries': ['What worries or thoughts keep coming back to you?',
                'When do you feel most anxious, and what does it feel like?',
                'Is there something you have been finding hard to let go of?'],
    'Enjoyment': ['What have you enjoyed or looked forward to recently, if anything?',
                  'Do you still enjoy the things you used to love? How does that feel?',
                  'What would make tomorrow feel a little better?']
  };
  const chips = document.getElementById('chips'), gq = document.getElementById('gq');
  let topic = 'Overall', idx = 0;
  function showQuestion() { gq.textContent = TOPICS[topic][idx % TOPICS[topic].length]; }
  function setTopic(t) {
    topic = t; idx = 0; showQuestion();
    chips.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.t === t));
  }
  Object.keys(TOPICS).forEach(t => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'chip'; b.dataset.t = t; b.textContent = t;
    b.addEventListener('click', () => { setTopic(t); text.focus(); });
    chips.appendChild(b);
  });
  document.getElementById('shuffle').addEventListener('click', () => { idx++; showQuestion(); });
  setTopic('Overall');

  go.addEventListener('click', async () => {
    err.textContent = '';
    go.disabled = true; go.textContent = 'Analysing…';
    try {
      const r = await fetch('/api/analyse', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': window.CSRF },
        body: JSON.stringify({ text: text.value, self_mood: selfMood })
      });
      const d = await r.json();
      if (!r.ok) { err.textContent = d.error || 'Something went wrong.'; return; }
      render(d);
    } catch (e) { err.textContent = 'Network error. Please try again.'; }
    finally { go.disabled = false; go.textContent = 'Analyse my words'; }
  });

  function render(d) {
    const bars = d.rule ? '' : Object.entries(d.probs).sort((a, b) => b[1] - a[1]).map(([k, v]) =>
      `<div class="bar-row"><span>${esc(d.names[k] || k)}</span><div class="bar"><i style="background:${COLORS[k]}" data-w="${(v * 100).toFixed(0)}%"></i></div><span>${(v * 100).toFixed(0)}%</span></div>`).join('');
    const crisis = d.crisis ? `
      <div class="crisis" role="alert">
        <h4>You don't have to go through this alone</h4>
        <p class="small" style="margin-bottom:8px">Please talk to someone right now. These lines are free and confidential:</p>
        ${d.helplines.map(h => `<div class="helpline"><span>${esc(h.name)}<br><span class="small muted">${esc(h.note)}</span></span><a href="tel:${h.number.replace(/[^0-9]/g, '')}">${esc(h.number)}</a></div>`).join('')}
      </div>` : '';
    out.innerHTML = `
      <div class="result ${d.cls}">
        <div class="result-head">
          ${d.face ? face(d.face, 56) : ''}
          <div><span class="badge b-${d.cls}">${esc(d.friendly)}</span>
          <h3 style="margin:8px 0 0">${esc(d.title)}</h3></div>
        </div>
        ${d.self_mood ? `<p class="small muted" style="margin:10px 0 0">You said you felt ${face(d.self_mood.face, 18)} <strong>${esc(d.self_mood.name)}</strong>. Thanks for sharing.</p>` : ''}
        <div class="conf">${d.rule ? 'Flagged by the safety check because of the wording used'
          : d.positive ? 'Your wording is clearly positive (sentiment check). The text model alone leaned towards ' + esc(d.names[d.model_label] || d.model_label) + ', shown below.'
          : d.uncertain ? 'The model was unsure (it leaned only slightly towards Okay), so to be safe we show the most likely concern: ' + esc(d.friendly) + ' (' + (d.confidence * 100).toFixed(0) + '%).'
          : 'Model confidence: ' + (d.confidence * 100).toFixed(0) + '%'}</div>
        <p>${esc(d.advice)}</p>
        ${bars}
        ${crisis}
        <p class="small muted" style="margin:14px 0 0">Saved to your <a href="/history">history</a>. This is an estimate, not a diagnosis.</p>
      </div>`;
    requestAnimationFrame(() => out.querySelectorAll('.bar i').forEach(i => i.style.width = i.dataset.w));
    out.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
})();
