// Shared chart helpers (Chart.js 4)
const MB = {
  colors: { Normal: '#2e8b6e', Anxiety: '#b9770e', Depression: '#3a64b0', Suicidal: '#b83227' },
  order: ['Normal', 'Anxiety', 'Depression', 'Suicidal'],
  font: { family: 'Inter, system-ui, sans-serif', size: 12 },
  trend(el, pts) {
    if (!pts.length) return;
    new Chart(el, {
      type: 'line',
      data: { labels: pts.map(p => p.t.slice(5, 16)), datasets: [{
        data: pts.map(p => p.y), borderColor: '#1f7a6d', backgroundColor: 'rgba(31,122,109,.12)', fill: true, tension: 0, stepped: false,
        pointRadius: 5, pointBackgroundColor: pts.map(p => MB.colors[p.label]), pointBorderColor: '#fff', pointBorderWidth: 2 }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false },
        tooltip: { callbacks: { label: c => pts[c.dataIndex].label } } },
        scales: { y: { min: -0.3, max: 3.3, ticks: { stepSize: 1, font: MB.font, callback: v => MB.order[v] || '' }, grid: { color: '#eeebe3' } },
                  x: { ticks: { font: MB.font, maxRotation: 0, autoSkip: true, maxTicksLimit: 6 }, grid: { display: false } } } }
    });
  },
  // Student dashboard: same donut, plain-language labels (Okay / Worried / Low / Need support)
  friendlyColors: { 'Okay': '#2e8b6e', 'Worried': '#b9770e', 'Low': '#3a64b0', 'Need support': '#b83227' },
  // slices: [{name, count, pct}, ...] from friendly.mood_mix. Legend and centre label are HTML in the
  // template (counts, easy to read); percentages appear only on hover or tap.
  friendlyDonut(el, slices) {
    new Chart(el, { type: 'doughnut',
      data: { labels: slices.map(s => s.name), datasets: [{ data: slices.map(s => s.count), backgroundColor: slices.map(s => MB.friendlyColors[s.name]), borderColor: '#fff', borderWidth: 3 }] },
      options: { maintainAspectRatio: false, cutout: '68%', plugins: { legend: { display: false },
        tooltip: { callbacks: { title: () => '', label: c => ` ${c.label}: ${slices[c.dataIndex].count} check-in${slices[c.dataIndex].count === 1 ? '' : 's'} (${slices[c.dataIndex].pct}%)` } } } } });
  },
  // Counselor pages: same donut as the student dashboard, internal labels. slices: [{name, count, pct}]
  labelDonut(el, slices) {
    new Chart(el, { type: 'doughnut',
      data: { labels: slices.map(s => s.name), datasets: [{ data: slices.map(s => s.count), backgroundColor: slices.map(s => MB.colors[s.key || s.name]), borderColor: '#fff', borderWidth: 3 }] },
      options: { maintainAspectRatio: false, cutout: '68%', plugins: { legend: { display: false },
        tooltip: { callbacks: { title: () => '', label: c => ` ${c.label}: ${slices[c.dataIndex].count} (${slices[c.dataIndex].pct}%)` } } } } });
  },
  donut(el, counts) {
    new Chart(el, { type: 'doughnut',
      data: { labels: MB.order, datasets: [{ data: MB.order.map(k => counts[k] || 0), backgroundColor: MB.order.map(k => MB.colors[k]), borderColor: '#fff', borderWidth: 3 }] },
      options: { maintainAspectRatio: false, cutout: '62%', plugins: { legend: { position: 'bottom', labels: { font: MB.font, usePointStyle: true, padding: 14 } } } } });
  }
};
