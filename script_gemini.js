let feedbackEntries = [];

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
  }[character]));
}

function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Unknown' : date.toLocaleString([], {
    dateStyle: 'medium',
    timeStyle: 'short'
  });
}

async function requestJson(path, options) {
  const response = await fetch(path, {
    credentials: 'same-origin',
    ...options
  });
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error('The server returned an invalid response.');
  }
  if (!response.ok) {
    throw new Error(payload.error || 'The request could not be completed.');
  }
  return payload;
}

function getAdminFilters() {
  const searchInput = document.getElementById('feedbackSearch');
  const ratingFilter = document.getElementById('ratingFilter');

  return {
    search: (searchInput?.value || '').trim().toLowerCase(),
    minRating: Number(ratingFilter?.value || 'all') || 'all'
  };
}

function getFilteredFeedback() {
  const { search, minRating } = getAdminFilters();

  return feedbackEntries.filter((item) => {
    const text = [
      item.name,
      item.email,
      item.useCase,
      item.message,
      Array.isArray(item.features) ? item.features.join(' ') : ''
    ].join(' ').toLowerCase();

    const matchesSearch = !search || text.includes(search);
    const matchesRating = minRating === 'all' || Number(item.rating || 0) >= Number(minRating);
    return matchesSearch && matchesRating;
  });
}

function renderRatingChart(feedback) {
  const chart = document.getElementById('ratingChart');
  const chartSummary = document.getElementById('chartSummary');
  if (!chart) return;

  const counts = { 5: 0, 4: 0, 3: 0, 2: 0, 1: 0 };
  feedback.forEach((item) => {
    const rating = Number(item.rating || 0);
    if (rating >= 1 && rating <= 5) counts[rating] += 1;
  });

  const maxCount = Math.max(...Object.values(counts), 1);
  if (chartSummary) {
    chartSummary.textContent = `${feedback.length} ${feedback.length === 1 ? 'rating' : 'ratings'}`;
  }
  chart.innerHTML = feedback.length
    ? [5, 4, 3, 2, 1].map((rating) => `
        <div class="chart-row">
          <div class="chart-label">${rating}★</div>
          <div class="chart-track">
            <div class="chart-bar" style="width: ${(counts[rating] / maxCount) * 100}%"></div>
          </div>
          <div class="chart-count">${counts[rating]}</div>
        </div>
      `).join('')
    : '<div class="empty-state compact">No rating data yet.</div>';
}

function renderAdminPage() {
  const list = document.getElementById('feedbackList');
  if (!list) return;

  const feedback = getFilteredFeedback();
  const total = feedback.length;
  const average = total
    ? (feedback.reduce((sum, item) => sum + Number(item.rating || 0), 0) / total).toFixed(1)
    : '0.0';
  const newest = feedback[0];

  document.getElementById('totalFeedback').textContent = String(total);
  document.getElementById('averageRating').textContent = average;
  document.getElementById('latestEntry').textContent = newest ? newest.name || 'User' : '--';
  renderRatingChart(feedback);

  if (!total) {
    const { search, minRating } = getAdminFilters();
    const emptyMessage = search || minRating !== 'all'
      ? 'No matching feedback found for the current filters.'
      : 'No feedback yet. Submissions will appear here.';
    list.innerHTML = `<div class="empty-state">${emptyMessage}</div>`;
    return;
  }

  list.innerHTML = feedback.map((item) => `
    <article class="feedback-item">
      <div class="feedback-item-header">
        <h3>${escapeHtml(item.name || 'Anonymous')}</h3>
        <span class="badge">Rating: ${escapeHtml(item.rating)}/5</span>
      </div>
      <div class="feedback-meta">
        <div><strong>Email:</strong> ${escapeHtml(item.email || 'N/A')}</div>
        <div><strong>Use case:</strong> ${escapeHtml(item.useCase || 'Not specified')}</div>
        <div><strong>Features:</strong> ${escapeHtml(Array.isArray(item.features) && item.features.length ? item.features.join(', ') : 'None selected')}</div>
        <div><strong>Submitted:</strong> ${escapeHtml(formatDate(item.submittedAt))}</div>
      </div>
      <div class="feedback-message">${escapeHtml(item.message || '')}</div>
    </article>
  `).join('');
}

async function loadFeedback() {
  const payload = await requestJson('/api/feedback');
  feedbackEntries = payload.feedback;
  renderAdminPage();
}

function showAdminDashboard(isAuthenticated) {
  document.getElementById('loginPanel').hidden = isAuthenticated;
  document.getElementById('adminDashboard').hidden = !isAuthenticated;
  document.getElementById('adminError').textContent = '';
}

function setStatus(element, message, isError) {
  if (!element) return;
  element.textContent = message;
  element.classList.toggle('error', Boolean(isError));
}

function exportFeedbackCsv() {
  const rows = [
    ['Name', 'Email', 'Use Case', 'Rating', 'Features', 'Submitted At', 'Message'],
    ...feedbackEntries.map((item) => [
      item.name || 'Anonymous',
      item.email || '',
      item.useCase || 'Not specified',
      Number(item.rating || 0),
      Array.isArray(item.features) ? item.features.join('; ') : '',
      item.submittedAt ? formatDate(item.submittedAt) : '',
      item.message || ''
    ].map((value) => `"${String(value).replace(/"/g, '""')}"`).join(','))
  ];

  const csv = `\uFEFF${rows.join('\n')}`;
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = 'gemini-feedback.csv';
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function handleFeedbackForm() {
  const form = document.getElementById('feedbackForm');
  if (!form) return;

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const successMessage = document.getElementById('successMessage');
    const errorMessage = document.getElementById('feedbackError');
    setStatus(successMessage, '', false);
    setStatus(errorMessage, '', false);

    const formData = new FormData(form);
    const entry = {
      name: formData.get('name')?.toString().trim() || '',
      email: formData.get('email')?.toString().trim() || '',
      useCase: formData.get('useCase')?.toString() || '',
      rating: Number(formData.get('rating') || 0),
      features: formData.getAll('feature').map(String),
      message: formData.get('message')?.toString().trim() || ''
    };

    const submitButton = form.querySelector('button[type="submit"]');
    submitButton.disabled = true;
    try {
      const payload = await requestJson('/api/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(entry)
      });
      setStatus(successMessage, payload.message, false);
      form.reset();
    } catch (error) {
      setStatus(errorMessage, error.message, true);
    } finally {
      submitButton.disabled = false;
    }
  });
}

function handleAdminPage() {
  const loginForm = document.getElementById('loginForm');
  if (!loginForm) return;

  const loginStatus = document.getElementById('loginStatus');
  const adminError = document.getElementById('adminError');

  loginForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    setStatus(loginStatus, '', false);
    const password = new FormData(loginForm).get('password')?.toString() || '';
    const button = loginForm.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      await requestJson('/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password })
      });
      loginForm.reset();
      showAdminDashboard(true);
      try {
        await loadFeedback();
      } catch (error) {
        setStatus(adminError, error.message, true);
      }
    } catch (error) {
      setStatus(loginStatus, error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  document.getElementById('logoutButton').addEventListener('click', async () => {
    try {
      await requestJson('/api/logout', { method: 'POST' });
      feedbackEntries = [];
      renderAdminPage();
      showAdminDashboard(false);
    } catch (error) {
      setStatus(adminError, error.message, true);
    }
  });

  document.getElementById('clearData').addEventListener('click', async () => {
    if (!window.confirm('Delete all feedback submissions? This cannot be undone.')) return;
    setStatus(adminError, '', false);
    try {
      await requestJson('/api/feedback', { method: 'DELETE' });
      feedbackEntries = [];
      renderAdminPage();
    } catch (error) {
      setStatus(adminError, error.message, true);
    }
  });

  document.getElementById('feedbackSearch').addEventListener('input', renderAdminPage);
  document.getElementById('ratingFilter').addEventListener('change', renderAdminPage);
  document.getElementById('exportCsv').addEventListener('click', exportFeedbackCsv);

  requestJson('/api/admin/session')
    .then(async ({ authenticated }) => {
      showAdminDashboard(authenticated);
      if (authenticated) {
        try {
          await loadFeedback();
        } catch (error) {
          setStatus(adminError, error.message, true);
        }
      }
    })
    .catch((error) => {
      showAdminDashboard(false);
      setStatus(loginStatus, error.message, true);
    });
}

document.addEventListener('DOMContentLoaded', () => {
  handleFeedbackForm();
  handleAdminPage();
});
