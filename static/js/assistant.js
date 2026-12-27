/**
 * MANUVAULT - Engineer Assistant Interaction Script
 */

function getCookie(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== '') {
    const cookies = document.cookie.split(';');
    for (let i = 0; i < cookies.length; i++) {
      const cookie = cookies[i].trim();
      if (cookie.substring(0, name.length + 1) === (name + '=')) {
        cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
        break;
      }
    }
  }
  return cookieValue;
}

document.addEventListener('DOMContentLoaded', () => {
  const machineSelect = document.getElementById('machineSelect');
  const machineCards = document.querySelectorAll('.machine-select-card');
  const safetyBanner = document.getElementById('safetyBanner');
  const lockedMachineName = document.getElementById('lockedMachineName');
  const questionInput = document.getElementById('questionInput');
  const askForm = document.getElementById('askForm');
  const askBtn = document.getElementById('askBtn');
  const askSpinner = document.getElementById('askSpinner');
  const charCounter = document.getElementById('charCounter');
  const resultContainer = document.getElementById('resultContainer');
  const emptyState = document.getElementById('emptyState');
  const historyList = document.getElementById('historyList');
  const pdfModal = new bootstrap.Modal(document.getElementById('pdfModal'));
  const pdfViewerFrame = document.getElementById('pdfViewerFrame');
  const pdfModalTitle = document.getElementById('pdfModalTitle');

  let selectedMachineId = '';
  let selectedMachineName = '';

  // Select machine
  function setMachine(mId, mName) {
    selectedMachineId = mId;
    selectedMachineName = mName;
    if (machineSelect) machineSelect.value = mId;

    machineCards.forEach(c => {
      if (c.dataset.machineId === mId) {
        c.classList.add('active-machine');
      } else {
        c.classList.remove('active-machine');
      }
    });

    if (safetyBanner && lockedMachineName) {
      lockedMachineName.textContent = `${mName} (${mId})`;
      safetyBanner.classList.remove('d-none');
    }

    if (questionInput) {
      questionInput.disabled = false;
      questionInput.placeholder = `Ask a question about ${mName} operating procedures, maintenance, alarms...`;
    }
    if (askBtn) askBtn.disabled = false;

    // Load history for this machine
    loadHistory(mId);
  }

  if (machineSelect) {
    machineSelect.addEventListener('change', (e) => {
      const opt = e.target.selectedOptions[0];
      if (opt && opt.value) {
        setMachine(opt.value, opt.dataset.name || opt.text);
      }
    });
  }

  machineCards.forEach(card => {
    card.addEventListener('click', () => {
      setMachine(card.dataset.machineId, card.dataset.name);
    });
  });

  // Character counter
  if (questionInput && charCounter) {
    questionInput.addEventListener('input', () => {
      const len = questionInput.value.length;
      charCounter.textContent = `${len} / 1000`;
      if (len > 1000) {
        charCounter.classList.add('text-danger');
      } else {
        charCounter.classList.remove('text-danger');
      }
    });
  }

  // Quick question pills
  document.querySelectorAll('.quick-q-pill').forEach(pill => {
    pill.addEventListener('click', () => {
      const targetMachine = pill.dataset.machine;
      if (targetMachine && (!selectedMachineId || selectedMachineId !== targetMachine)) {
        const mCard = document.querySelector(`.machine-select-card[data-machine-id="${targetMachine}"]`);
        if (mCard) setMachine(targetMachine, mCard.dataset.name);
      }
      if (questionInput) {
        questionInput.value = pill.textContent.trim();
        questionInput.dispatchEvent(new Event('input'));
        questionInput.focus();
      }
    });
  });

  // Ask question submit
  if (askForm) {
    askForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const q = questionInput.value.trim();
      if (!selectedMachineId) {
        alert('Please select an equipment machine first.');
        return;
      }
      if (!q) {
        alert('Please enter a question.');
        return;
      }
      if (q.length > 1000) {
        alert('Question cannot exceed 1,000 characters.');
        return;
      }

      askBtn.disabled = true;
      askSpinner.classList.remove('d-none');

      try {
        const res = await fetch('/api/ask/', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCookie('csrftoken'),
          },
          body: JSON.stringify({
            machine_id: selectedMachineId,
            question: q,
          }),
        });

        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || 'Failed to retrieve answer.');
        }

        renderAnswer(data);
        loadHistory(selectedMachineId);
      } catch (err) {
        alert(`Error: ${err.message}`);
      } finally {
        askBtn.disabled = false;
        askSpinner.classList.add('d-none');
      }
    });
  }

  // Render RAG Answer
  function renderAnswer(data) {
    if (emptyState) emptyState.classList.add('d-none');
    if (resultContainer) resultContainer.classList.remove('d-none');

    // Status Badge
    const statusBadge = document.getElementById('statusBadge');
    if (statusBadge) {
      if (data.status === 'ANSWERED') {
        statusBadge.className = 'badge bg-success';
        statusBadge.innerHTML = '<i class="bi bi-check-circle-fill me-1"></i> Answered';
      } else {
        statusBadge.className = 'badge bg-warning text-dark';
        statusBadge.innerHTML = '<i class="bi bi-shield-exclamation me-1"></i> Insufficient Evidence';
      }
    }

    // Multi-source & Degraded badges
    const multiBadge = document.getElementById('multiSourceBadge');
    if (multiBadge) {
      multiBadge.style.display = data.multi_source ? 'inline-block' : 'none';
    }

    const degradedBadge = document.getElementById('degradedBadge');
    if (degradedBadge) {
      degradedBadge.style.display = data.degraded_mode ? 'inline-block' : 'none';
    }

    // Evidence Meter
    renderEvidenceMeter(data.evidence_level, data.top_similarity, (data.sources || []).length);

    // Answer Text with clickable chips
    const answerTextEl = document.getElementById('answerText');
    if (answerTextEl) {
      let formattedText = data.answer || '';
      // Replace [S1] with interactive chip
      formattedText = formattedText.replace(/\[(S\d+)\]/g, (match, sid) => {
        return `<span class="citation-chip" data-source-id="${sid}">${match}</span>`;
      });
      answerTextEl.innerHTML = formattedText;

      // Chip click events
      answerTextEl.querySelectorAll('.citation-chip').forEach(chip => {
        chip.addEventListener('click', () => {
          const sid = chip.dataset.sourceId;
          highlightSourceCard(sid);
        });
      });
    }

    // Maintenance Action Card
    renderActionCard(data.action_card);

    // Sources List
    renderSources(data.sources || []);
  }

  function renderEvidenceMeter(level, sim, sourceCount) {
    const s1 = document.getElementById('meterSeg1');
    const s2 = document.getElementById('meterSeg2');
    const s3 = document.getElementById('meterSeg3');
    const label = document.getElementById('evidenceLevelLabel');

    if (!s1 || !s2 || !s3) return;

    s1.className = 'meter-segment';
    s2.className = 'meter-segment';
    s3.className = 'meter-segment';

    if (level === 'STRONG') {
      s1.classList.add('active-strong');
      s2.classList.add('active-strong');
      s3.classList.add('active-strong');
      if (label) label.textContent = 'Strong Evidence';
    } else if (level === 'PARTIAL') {
      s1.classList.add('active-partial');
      s2.classList.add('active-partial');
      if (label) label.textContent = 'Partial Evidence';
    } else {
      s1.classList.add('active-none');
      if (label) label.textContent = 'Insufficient';
    }

    const tooltipEl = document.getElementById('evidenceTooltip');
    if (tooltipEl) {
      tooltipEl.title = `Score: ${(sim * 100).toFixed(1)}% | ${sourceCount} verified passage(s)`;
    }
  }

  function renderActionCard(card) {
    const cardContainer = document.getElementById('actionCardContainer');
    if (!cardContainer) return;

    if (!card || (!card.steps?.length && !card.warnings?.length && !card.limits?.length)) {
      cardContainer.classList.add('d-none');
      return;
    }

    cardContainer.classList.remove('d-none');
    document.getElementById('actionCardTitle').textContent = card.task || 'Actionable Maintenance Procedure';

    // Warnings Box
    const warnBox = document.getElementById('actionWarningsBox');
    const warnList = document.getElementById('actionWarningsList');
    if (card.warnings && card.warnings.length > 0) {
      warnBox.classList.remove('d-none');
      warnList.innerHTML = card.warnings.map(w => {
        const chips = (w.source_ids || []).map(s => `<span class="citation-chip">[${s}]</span>`).join(' ');
        return `<div><strong>CAUTION:</strong> ${w.text} ${chips}</div>`;
      }).join('');
    } else {
      warnBox.classList.add('d-none');
    }

    // Steps List
    const stepsList = document.getElementById('actionStepsList');
    if (card.steps && card.steps.length > 0) {
      stepsList.innerHTML = card.steps.map((st, idx) => {
        const chips = (st.source_ids || []).map(s => `<span class="citation-chip">[${s}]</span>`).join(' ');
        return `
          <div class="action-step-item">
            <span class="fw-bold me-2">${idx + 1}.</span> ${st.text} ${chips}
          </div>
        `;
      }).join('');
    } else {
      stepsList.innerHTML = '<p class="text-muted">No specific sequential steps required.</p>';
    }

    // Limits Box
    const limitBox = document.getElementById('actionLimitsBox');
    const limitList = document.getElementById('actionLimitsList');
    if (card.limits && card.limits.length > 0) {
      limitBox.classList.remove('d-none');
      limitList.innerHTML = card.limits.map(l => {
        const chips = (l.source_ids || []).map(s => `<span class="citation-chip">[${s}]</span>`).join(' ');
        return `<div>• ${l.text} ${chips}</div>`;
      }).join('');
    } else {
      limitBox.classList.add('d-none');
    }

    // Frequency
    const freqEl = document.getElementById('actionFrequencyBadge');
    if (card.frequency && card.frequency.text) {
      const chips = (card.frequency.source_ids || []).map(s => `<span class="citation-chip">[${s}]</span>`).join(' ');
      freqEl.innerHTML = `<i class="bi bi-clock-history me-1"></i> Frequency: ${card.frequency.text} ${chips}`;
      freqEl.classList.remove('d-none');
    } else {
      freqEl.classList.add('d-none');
    }
  }

  function renderSources(sources) {
    const listEl = document.getElementById('sourcesList');
    if (!listEl) return;

    if (!sources || sources.length === 0) {
      listEl.innerHTML = '<p class="text-muted small">No verified manual passages were used for this response.</p>';
      return;
    }

    listEl.innerHTML = sources.map(s => {
      const revLabelBadge = s.revision_label === 'CURRENT'
        ? '<span class="badge bg-success ms-1">CURRENT</span>'
        : (s.revision_label === 'ARCHIVED' ? '<span class="badge bg-secondary ms-1">ARCHIVED</span>' : '');

      return `
        <div class="col-md-6 mb-3">
          <div class="source-card h-100 p-3" id="source-${s.source_id}">
            <div class="d-flex justify-content-between align-items-center mb-2">
              <span class="badge bg-dark">${s.source_id}</span>
              <span class="text-muted small">Match: ${(s.similarity * 100).toFixed(1)}%</span>
            </div>
            <div class="small fw-bold text-primary mb-1">
              Doc: ${s.document_id} (Rev ${s.revision}) ${revLabelBadge} | Page ${s.page_number}
            </div>
            <p class="small text-secondary mb-2" style="font-size: 0.85rem; max-height: 90px; overflow-y: auto;">
              "${s.passage}"
            </p>
            <button class="btn btn-sm btn-outline-safety open-pdf-btn w-100" data-doc="${s.document_id}" data-page="${s.page_number}">
              <i class="bi bi-file-earmark-pdf me-1"></i> Open Page ${s.page_number}
            </button>
          </div>
        </div>
      `;
    }).join('');

    // Attach open PDF buttons
    listEl.querySelectorAll('.open-pdf-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        openPdfModal(btn.dataset.doc, btn.dataset.page);
      });
    });
  }

  function highlightSourceCard(sourceId) {
    document.querySelectorAll('.source-card').forEach(c => c.classList.remove('highlight'));
    const target = document.getElementById(`source-${sourceId}`);
    if (target) {
      target.classList.add('highlight');
      target.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }

  function openPdfModal(docId, pageNumber) {
    if (!pdfViewerFrame || !pdfModal) return;
    pdfModalTitle.textContent = `${docId} - Page ${pageNumber}`;
    const openTabBtn = document.getElementById('pdfModalOpenTab');
    if (openTabBtn) {
      openTabBtn.href = `/documents/${docId}/view/#page=${pageNumber}`;
    }
    // Load authenticated PDF stream directly (avoids nested iframe issues)
    pdfViewerFrame.src = `/api/documents/${docId}/file/#page=${pageNumber}&toolbar=1&navpanes=0`;
    pdfModal.show();
  }

  // History loading
  async function loadHistory(machineId) {
    if (!historyList) return;
    try {
      const url = machineId ? `/api/history/?machine=${machineId}` : '/api/history/';
      const res = await fetch(url);
      if (!res.ok) return;
      const data = await res.json();
      const items = data.results || data;

      if (!items || items.length === 0) {
        historyList.innerHTML = '<p class="text-muted small p-3">No questions asked yet for this machine.</p>';
        return;
      }

      historyList.innerHTML = items.map(item => {
        const isAns = item.status === 'ANSWERED';
        const icon = isAns ? '<i class="bi bi-check-circle text-success me-1"></i>' : '<i class="bi bi-exclamation-triangle text-warning me-1"></i>';
        return `
          <div class="history-item" data-log-id="${item.id}">
            <div class="small fw-semibold text-truncate">${icon}${item.question}</div>
            <div class="d-flex justify-content-between text-muted" style="font-size: 0.75rem;">
              <span>${item.created_at_display || ''}</span>
              <span>${item.evidence_level}</span>
            </div>
          </div>
        `;
      }).join('');

      // Click to reload stored answer
      historyList.querySelectorAll('.history-item').forEach(el => {
        el.addEventListener('click', () => {
          const logId = parseInt(el.dataset.logId, 10);
          const found = items.find(it => it.id === logId);
          if (found) {
            renderAnswer(found);
            questionInput.value = found.question;
            questionInput.dispatchEvent(new Event('input'));
          }
        });
      });
    } catch (e) {
      console.warn('Failed to load history:', e);
    }
  }

  // Pre-select first machine if available
  if (machineCards.length > 0) {
    const firstCard = machineCards[0];
    setMachine(firstCard.dataset.machineId, firstCard.dataset.name);
  }
});

