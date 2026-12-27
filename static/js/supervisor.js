/**
 * MANUVAULT - Supervisor Knowledge Gap Radar & Analytics Script
 */

document.addEventListener('DOMContentLoaded', () => {
  const kpiTotal = document.getElementById('kpiTotal');
  const kpiAnswered = document.getElementById('kpiAnswered');
  const kpiGaps = document.getElementById('kpiGaps');
  const kpiRate = document.getElementById('kpiRate');
  const machineBarsContainer = document.getElementById('machineBarsContainer');
  const documentationGapsList = document.getElementById('documentationGapsList');
  const logsTableBody = document.getElementById('logsTableBody');
  const logsCountDisplay = document.getElementById('logsCountDisplay');
  const logsPrevBtn = document.getElementById('logsPrevBtn');
  const logsNextBtn = document.getElementById('logsNextBtn');

  // Filter controls
  const filterMachine = document.getElementById('filterMachine');
  const filterStatus = document.getElementById('filterStatus');
  const filterUnanswered = document.getElementById('filterUnanswered');
  const filterApplyBtn = document.getElementById('filterApplyBtn');

  // Offcanvas Drawer elements
  const drawerEl = document.getElementById('logDetailDrawer');
  const logDrawer = drawerEl ? bootstrap.Offcanvas.getOrCreateInstance(drawerEl) : null;
  const drawerQuestion = document.getElementById('drawerQuestion');
  const drawerAnswer = document.getElementById('drawerAnswer');
  const drawerMachine = document.getElementById('drawerMachine');
  const drawerStatus = document.getElementById('drawerStatus');
  const drawerEvidence = document.getElementById('drawerEvidence');
  const drawerLatency = document.getElementById('drawerLatency');
  const drawerActionCard = document.getElementById('drawerActionCard');
  const drawerSources = document.getElementById('drawerSources');

  let currentLogs = [];
  let currentPage = 1;
  let totalPages = 1;

  // 1. Load Radar Data
  async function loadRadarData() {
    try {
      const res = await fetch('/api/radar/');
      if (!res.ok) return;
      const data = await res.json();

      // Render KPIs
      if (kpiTotal) kpiTotal.textContent = data.totals.total_questions;
      if (kpiAnswered) kpiAnswered.textContent = data.totals.answered;
      if (kpiGaps) kpiGaps.textContent = data.totals.unanswered;
      if (kpiRate) kpiRate.textContent = `${data.totals.answer_rate}%`;

      // Render Per-Machine Progress Bars
      if (machineBarsContainer) {
        if (!data.per_machine || data.per_machine.length === 0) {
          machineBarsContainer.innerHTML = '<p class="text-muted small">No machines registered.</p>';
        } else {
          machineBarsContainer.innerHTML = data.per_machine.map(m => {
            const pct = m.answer_rate;
            return `
              <div class="mb-3">
                <div class="d-flex justify-content-between small fw-bold mb-1">
                  <span>${m.machine_name} (${m.machine_id})</span>
                  <span>${m.answered} answered / ${m.unanswered} unanswered (${pct}%)</span>
                </div>
                <div class="progress" style="height: 14px;">
                  <div class="progress-bar bg-success" role="progressbar" style="width: ${pct}%;" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"></div>
                  <div class="progress-bar bg-warning" role="progressbar" style="width: ${100 - pct}%;" aria-valuenow="${100 - pct}" aria-valuemin="0" aria-valuemax="100"></div>
                </div>
              </div>
            `;
          }).join('');
        }
      }

      // Render Documentation Gaps
      if (documentationGapsList) {
        if (!data.top_unanswered || data.top_unanswered.length === 0) {
          documentationGapsList.innerHTML = `
            <div class="p-4 text-center text-muted">
              <i class="bi bi-shield-check display-6 text-success d-block mb-2"></i>
              No documentation gaps detected! All asked queries were successfully grounded.
            </div>
          `;
        } else {
          documentationGapsList.innerHTML = data.top_unanswered.map(gap => {
            return `
              <div class="p-3 border-bottom d-flex justify-content-between align-items-center">
                <div>
                  <span class="badge bg-danger me-2">${gap.count}x Unanswered</span>
                  <span class="badge bg-secondary me-2">${gap.machine_id}</span>
                  <span class="fw-semibold text-dark">"${gap.raw_question}"</span>
                  <div class="text-muted small mt-1">Last asked: ${gap.last_asked}</div>
                </div>
                <button class="btn btn-sm btn-outline-danger" onclick="alert('Notification sent to Technical Documentation team for manual revision.')">
                  <i class="bi bi-plus-circle me-1"></i> Add Manual Entry
                </button>
              </div>
            `;
          }).join('');
        }
      }
    } catch (e) {
      console.warn('Error loading radar data:', e);
    }
  }

  // 2. Load Plant Logs
  async function loadLogs(page = 1) {
    if (!logsTableBody) return;
    try {
      currentPage = page;
      const params = new URLSearchParams();
      params.set('page', page);

      if (filterMachine && filterMachine.value) params.set('machine', filterMachine.value);
      if (filterStatus && filterStatus.value) params.set('status', filterStatus.value);
      if (filterUnanswered && filterUnanswered.checked) params.set('unanswered', '1');

      const res = await fetch(`/api/logs/?${params.toString()}`);
      if (!res.ok) {
        logsTableBody.innerHTML = `<tr><td colspan="7" class="text-center text-danger py-4"><i class="bi bi-exclamation-triangle me-1"></i> Failed to load logs (HTTP ${res.status}).</td></tr>`;
        if (logsCountDisplay) logsCountDisplay.textContent = 'Error loading logs.';
        return;
      }

      const data = await res.json();
      currentLogs = data.results || data;

      const totalCount = data.count !== undefined ? data.count : currentLogs.length;
      totalPages = Math.max(1, Math.ceil(totalCount / 25));

      if (logsCountDisplay) {
        logsCountDisplay.textContent = `Showing ${currentLogs.length} of ${totalCount} query log(s) (Page ${currentPage} of ${totalPages})`;
      }

      if (logsPrevBtn) logsPrevBtn.disabled = (currentPage <= 1);
      if (logsNextBtn) logsNextBtn.disabled = (currentPage >= totalPages || !data.next);

      if (!currentLogs || currentLogs.length === 0) {
        logsTableBody.innerHTML = '<tr><td colspan="7" class="text-center text-muted py-4">No question logs matching current filters.</td></tr>';
        return;
      }

      logsTableBody.innerHTML = currentLogs.map(l => {
        const statusBadge = l.status === 'ANSWERED'
          ? '<span class="badge bg-success">Answered</span>'
          : '<span class="badge bg-warning text-dark">Insufficient Evidence</span>';

        const multiBadge = l.multi_source ? '<span class="badge bg-info text-dark ms-1">Multi</span>' : '';

        return `
          <tr style="cursor: pointer;" data-log-id="${l.id}">
            <td class="text-muted small">${l.created_at_display || ''}</td>
            <td class="fw-bold">${l.machine_id}</td>
            <td class="small">${l.user_username || 'Technician'}</td>
            <td class="text-truncate" style="max-width: 250px;" title="${l.question}">${l.question}</td>
            <td>${statusBadge} ${multiBadge}</td>
            <td><span class="badge bg-light text-dark border">${l.evidence_level}</span></td>
            <td>
              <button type="button" class="btn btn-sm btn-outline-secondary view-detail-btn" data-log-id="${l.id}">
                <i class="bi bi-eye"></i> View
              </button>
            </td>
          </tr>
        `;
      }).join('');

    } catch (e) {
      console.warn('Error loading logs:', e);
      logsTableBody.innerHTML = '<tr><td colspan="7" class="text-center text-danger py-4"><i class="bi bi-exclamation-triangle me-1"></i> Network error loading logs.</td></tr>';
    }
  }

  // Delegated row and view-button click listener
  if (logsTableBody) {
    logsTableBody.addEventListener('click', (e) => {
      const row = e.target.closest('tr[data-log-id]');
      if (!row) return;
      const logId = parseInt(row.dataset.logId, 10);
      const found = currentLogs.find(item => item.id === logId);
      if (found) {
        openLogDrawer(found);
      }
    });
  }

  function openLogDrawer(log) {
    if (!logDrawer) return;

    if (drawerQuestion) drawerQuestion.textContent = log.question || '--';
    if (drawerAnswer) drawerAnswer.textContent = log.answer || '--';
    if (drawerMachine) drawerMachine.textContent = `${log.machine_name} (${log.machine_id})`;
    if (drawerStatus) {
      drawerStatus.innerHTML = log.status === 'ANSWERED'
        ? '<span class="badge bg-success">Answered</span>'
        : '<span class="badge bg-warning text-dark">Insufficient Evidence</span>';
    }
    if (drawerEvidence) drawerEvidence.textContent = log.evidence_level || '--';
    if (drawerLatency) drawerLatency.textContent = `${log.latency_ms || 0} ms`;

    // Safe Action Card extraction
    let actionCard = log.action_card;
    if (typeof actionCard === 'string') {
      try { actionCard = JSON.parse(actionCard); } catch(err) { actionCard = null; }
    }

    if (drawerActionCard) {
      if (actionCard && actionCard.steps && actionCard.steps.length) {
        drawerActionCard.classList.remove('d-none');
        const titleEl = document.getElementById('drawerActionTitle');
        const stepsEl = document.getElementById('drawerActionSteps');
        if (titleEl) titleEl.textContent = actionCard.task || 'Procedure';
        if (stepsEl) {
          stepsEl.innerHTML = actionCard.steps.map((st, i) => `<div><strong>${i+1}.</strong> ${st.text}</div>`).join('');
        }
      } else {
        drawerActionCard.classList.add('d-none');
      }
    }

    // Safe Sources extraction
    let sources = log.sources;
    if (typeof sources === 'string') {
      try { sources = JSON.parse(sources); } catch(err) { sources = []; }
    }

    if (drawerSources) {
      if (sources && sources.length > 0) {
        drawerSources.innerHTML = sources.map(s => `
          <div class="p-2 mb-2 bg-light border rounded small">
            <div class="fw-bold text-primary">${s.source_id}: ${s.document_id} p.${s.page_number} (Rev ${s.revision})</div>
            <div class="text-muted mt-1" style="font-size: 0.8rem;">"${s.passage}"</div>
          </div>
        `).join('');
      } else {
        drawerSources.innerHTML = '<p class="text-muted small">No verified citations.</p>';
      }
    }

    logDrawer.show();
  }

  // Filter change and submit events
  if (filterMachine) filterMachine.addEventListener('change', () => loadLogs(1));
  if (filterStatus) filterStatus.addEventListener('change', () => loadLogs(1));
  if (filterUnanswered) filterUnanswered.addEventListener('change', () => loadLogs(1));
  if (filterApplyBtn) {
    filterApplyBtn.addEventListener('click', (e) => {
      e.preventDefault();
      loadLogs(1);
    });
  }

  // Pagination controls
  if (logsPrevBtn) {
    logsPrevBtn.addEventListener('click', () => {
      if (currentPage > 1) loadLogs(currentPage - 1);
    });
  }
  if (logsNextBtn) {
    logsNextBtn.addEventListener('click', () => {
      if (currentPage < totalPages) loadLogs(currentPage + 1);
    });
  }

  // Initial loads
  loadRadarData();
  loadLogs(1);
});

