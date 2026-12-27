/**
 * MANUVAULT - Admin Panel Interaction Script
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
  // Machine Form
  const machineForm = document.getElementById('machineForm');
  const machinesTableBody = document.getElementById('machinesTableBody');

  // Manuals Form
  const manualUploadForm = document.getElementById('manualUploadForm');
  const uploadSpinner = document.getElementById('uploadSpinner');
  const uploadBtn = document.getElementById('uploadBtn');
  const manualsTableBody = document.getElementById('manualsTableBody');

  // Users & PIN Modal
  const usersTableBody = document.getElementById('usersTableBody');
  const pinModal = new bootstrap.Modal(document.getElementById('pinRegenModal'));
  const pinModalUser = document.getElementById('pinModalUser');
  const pinModalValue = document.getElementById('pinModalValue');

  // Login Audit
  const auditTableBody = document.getElementById('auditTableBody');

  // 1. Machines
  async function loadMachines() {
    if (!machinesTableBody) return;
    try {
      const res = await fetch('/api/machines/');
      const machines = await res.json();
      machinesTableBody.innerHTML = machines.map(m => `
        <tr id="machine-row-${m.machine_id}">
          <td class="fw-bold">${m.machine_id}</td>
          <td>${m.name}</td>
          <td class="text-muted small">${m.description || '—'}</td>
          <td><span class="badge bg-secondary">${m.documents_count} manuals</span></td>
          <td>
            <button type="button" class="btn btn-sm btn-danger delete-machine-btn px-2" data-machine-id="${m.machine_id}" data-name="${m.name}" title="Delete Machine">
              <i class="bi bi-trash me-1"></i>Delete
            </button>
          </td>
        </tr>
      `).join('');

      // Populate machine select in upload form
      const uploadMachineSelect = document.getElementById('uploadMachine');
      if (uploadMachineSelect) {
        uploadMachineSelect.innerHTML = machines.map(m => `
          <option value="${m.id}">${m.name} (${m.machine_id})</option>
        `).join('');
      }
    } catch (e) {
      console.warn('Failed to load machines:', e);
    }
  }

  if (machineForm) {
    machineForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const mId = document.getElementById('machineIdInput').value.trim();
      const mName = document.getElementById('machineNameInput').value.trim();
      const mDesc = document.getElementById('machineDescInput').value.trim();

      try {
        const res = await fetch('/api/machines/', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCookie('csrftoken'),
          },
          body: JSON.stringify({ machine_id: mId, name: mName, description: mDesc }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Could not register machine.');

        alert(`Machine ${mName} (${mId}) registered successfully!`);
        machineForm.reset();
        loadMachines();
      } catch (err) {
        alert(`Error: ${err.message}`);
      }
    });
  }

  // 2. Manuals Upload & Table
  async function loadManuals() {
    if (!manualsTableBody) return;
    try {
      const res = await fetch('/api/documents/');
      const data = await res.json();
      const docs = data.results || data;

      manualsTableBody.innerHTML = docs.map(d => {
        let statusBadge = '<span class="badge bg-secondary">Pending</span>';
        if (d.index_status === 'INDEXED') {
          statusBadge = '<span class="badge bg-success">Indexed</span>';
        } else if (d.index_status === 'INDEXING') {
          statusBadge = '<span class="badge bg-info text-dark">Indexing...</span>';
        } else if (d.index_status === 'FAILED') {
          statusBadge = `<span class="badge bg-danger" title="${d.index_error}">Failed</span>`;
        }

        return `
          <tr id="doc-row-${d.document_id}">
            <td class="fw-bold">${d.document_id}</td>
            <td>${d.machine_id}</td>
            <td>${d.title}</td>
            <td>${d.revision}</td>
            <td>
              <select class="form-select form-select-sm revision-label-select" data-doc-id="${d.document_id}">
                <option value="CURRENT" ${d.revision_label === 'CURRENT' ? 'selected' : ''}>CURRENT</option>
                <option value="ARCHIVED" ${d.revision_label === 'ARCHIVED' ? 'selected' : ''}>ARCHIVED</option>
                <option value="UNSPECIFIED" ${d.revision_label === 'UNSPECIFIED' ? 'selected' : ''}>UNSPECIFIED</option>
              </select>
            </td>
            <td>${statusBadge}</td>
            <td class="small">${d.page_count} p. / ${d.passage_count} pass.</td>
            <td>
              <div class="d-flex align-items-center gap-1">
                <a href="/documents/${d.document_id}/view/" target="_blank" class="btn btn-sm btn-outline-primary" title="View PDF">
                  <i class="bi bi-eye me-1"></i>View
                </a>
                <button type="button" class="btn btn-sm btn-danger delete-doc-btn px-2" data-doc-id="${d.document_id}" title="Delete Manual PDF & Passages">
                  <i class="bi bi-trash me-1"></i>Delete
                </button>
              </div>
            </td>
          </tr>
        `;
      }).join('');
    } catch (e) {
      console.warn('Failed to load manuals:', e);
    }
  }

  // Delegated click handler for delete buttons (works on server-rendered AND dynamic rows)
  document.addEventListener('click', async (e) => {
    // Delete Manual
    const docBtn = e.target.closest('.delete-doc-btn');
    if (docBtn) {
      e.preventDefault();
      const docId = docBtn.dataset.docId;
      if (!confirm(`Are you sure you want to permanently delete manual "${docId}"?\n\nThis will remove the PDF file from disk and delete all indexed passage vectors.`)) {
        return;
      }
      docBtn.disabled = true;
      try {
        const delRes = await fetch(`/api/documents/${docId}/`, {
          method: 'DELETE',
          headers: {
            'X-CSRFToken': getCookie('csrftoken'),
          },
        });
        const data = await delRes.json();
        if (!delRes.ok) throw new Error(data.detail || 'Failed to delete manual.');
        alert(data.detail || `Manual ${docId} deleted successfully.`);
        const row = document.getElementById(`doc-row-${docId}`) || docBtn.closest('tr');
        if (row) row.remove();
        loadManuals();
        loadMachines();
      } catch (err) {
        alert(`Error: ${err.message}`);
        docBtn.disabled = false;
      }
      return;
    }

    // Delete Machine
    const machBtn = e.target.closest('.delete-machine-btn');
    if (machBtn) {
      e.preventDefault();
      const mId = machBtn.dataset.machineId;
      const name = machBtn.dataset.name;
      if (!confirm(`Are you sure you want to permanently delete machine "${name} (${mId})"?\n\nWARNING: This will permanently delete this machine, all its uploaded manuals, indexed passages, and question logs!`)) {
        return;
      }
      machBtn.disabled = true;
      try {
        const delRes = await fetch(`/api/machines/${mId}/`, {
          method: 'DELETE',
          headers: {
            'X-CSRFToken': getCookie('csrftoken'),
          },
        });
        const data = await delRes.json();
        if (!delRes.ok) throw new Error(data.detail || 'Failed to delete machine.');
        alert(data.detail || `Machine ${name} deleted successfully.`);
        const row = document.getElementById(`machine-row-${mId}`) || machBtn.closest('tr');
        if (row) row.remove();
        loadMachines();
        loadManuals();
      } catch (err) {
        alert(`Error: ${err.message}`);
        machBtn.disabled = false;
      }
      return;
    }
  });

  // Delegated change handler for revision labels
  document.addEventListener('change', async (e) => {
    const sel = e.target.closest('.revision-label-select');
    if (sel) {
      const docId = sel.dataset.docId;
      const newLabel = sel.value;
      try {
        const patchRes = await fetch(`/api/documents/${docId}/`, {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCookie('csrftoken'),
          },
          body: JSON.stringify({ revision_label: newLabel }),
        });
        if (!patchRes.ok) throw new Error('Failed to update revision label.');
      } catch (err) {
        alert(err.message);
        loadManuals();
      }
    }
  });

  if (manualUploadForm) {
    manualUploadForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      uploadBtn.disabled = true;
      uploadSpinner.classList.remove('d-none');

      const formData = new FormData(manualUploadForm);

      try {
        const res = await fetch('/api/documents/', {
          method: 'POST',
          headers: {
            'X-CSRFToken': getCookie('csrftoken'),
          },
          body: formData,
        });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail ? JSON.stringify(data.detail) : 'Upload failed.');
        }

        alert(`Manual ${data.document_id} uploaded and indexed successfully (${data.passage_count} passages)!`);
        manualUploadForm.reset();
        loadManuals();
      } catch (err) {
        alert(`Error: ${err.message}`);
      } finally {
        uploadBtn.disabled = false;
        uploadSpinner.classList.add('d-none');
      }
    });
  }

  // 3. Users List & PIN Regeneration
  async function loadUsers() {
    if (!usersTableBody) return;
    try {
      const res = await fetch('/api/admin/users/');
      const data = await res.json();
      const users = data.results || data;

      usersTableBody.innerHTML = users.map(u => {
        const roleClass = u.role === 'ADMIN' ? 'bg-danger' : (u.role === 'SUPERVISOR' ? 'bg-warning text-dark' : 'bg-primary');
        const faceBadge = u.has_face ? '<span class="badge bg-success">Enrolled</span>' : '<span class="badge bg-secondary">No Face</span>';
        const lockBadge = u.is_locked ? '<span class="badge bg-danger">Locked</span>' : '<span class="badge bg-light text-dark border">Active</span>';

        return `
          <tr>
            <td class="fw-bold">${u.username}</td>
            <td>${u.full_name || '—'}</td>
            <td><span class="badge ${roleClass}">${u.role}</span></td>
            <td>${faceBadge}</td>
            <td>${lockBadge} (${u.failed_pin_attempts} fails)</td>
            <td>
              <button class="btn btn-sm btn-outline-danger regen-pin-btn" data-user-id="${u.id}" data-username="${u.username}">
                <i class="bi bi-key me-1"></i> Regenerate PIN
              </button>
            </td>
          </tr>
        `;
      }).join('');

      usersTableBody.querySelectorAll('.regen-pin-btn').forEach(btn => {
        btn.addEventListener('click', async () => {
          const uId = btn.dataset.userId;
          const uName = btn.dataset.username;
          if (!confirm(`Are you sure you want to regenerate backup PIN for ${uName}? The existing PIN will be immediately invalidated.`)) {
            return;
          }

          try {
            const res = await fetch(`/api/admin/users/${uId}/regenerate-pin/`, {
              method: 'POST',
              headers: {
                'X-CSRFToken': getCookie('csrftoken'),
              },
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'PIN regeneration failed.');

            pinModalUser.textContent = data.username;
            pinModalValue.textContent = data.plain_pin;
            pinModal.show();
            loadUsers();
          } catch (err) {
            alert(`Error: ${err.message}`);
          }
        });
      });
    } catch (e) {
      console.warn('Failed to load users:', e);
    }
  }

  // 4. Login Audit Table
  async function loadAudit() {
    if (!auditTableBody) return;
    try {
      const res = await fetch('/api/admin/login-audit/');
      const data = await res.json();
      const audits = data.results || data;

      auditTableBody.innerHTML = audits.map(a => {
        const statusBadge = a.success
          ? '<span class="badge bg-success">SUCCESS</span>'
          : '<span class="badge bg-danger">FAILED</span>';

        const methodBadge = a.method === 'FACE'
          ? '<span class="badge bg-info text-dark">FACE</span>'
          : '<span class="badge bg-dark">PIN</span>';

        return `
          <tr>
            <td class="small text-muted">${a.timestamp_display}</td>
            <td class="fw-bold">${a.attempted_username}</td>
            <td>${methodBadge}</td>
            <td>${statusBadge}</td>
            <td class="small">${a.distance !== null ? a.distance : '—'}</td>
            <td class="small">${a.ip || '—'}</td>
          </tr>
        `;
      }).join('');
    } catch (e) {
      console.warn('Failed to load audit:', e);
    }
  }

  // Initial load
  loadMachines();
  loadManuals();
  loadUsers();
  loadAudit();
});

