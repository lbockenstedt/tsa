// webui/js/pages/rubric_score.js — Digital Scoring page: rubrics, submissions, scoring, tabulation
import { apiGet, apiPost, esc } from '../api.js';

const MODULE_FLAG_DEFAULTS = { membership: false, registration: false, cms: false, rubricScore: false, examCenter: false };

async function fetchModuleStatus() {
  try {
    return await apiGet('/modules/status');
  } catch (_) {
    return { ...MODULE_FLAG_DEFAULTS };
  }
}

export async function renderRubricScore(container, { user }) {
  const flags = await fetchModuleStatus();
  if (!flags.rubricScore) {
    container.innerHTML = '<h2>Digital Scoring</h2><div class="alert alert-error">The Digital Scoring module is disabled. An administrator can enable it under Admin → System → Feature Modules.</div>';
    return;
  }

  const isStaff = user && (user.role === 'ADMIN' || user.role === 'JUDGE');
  if (!isStaff) {
    container.innerHTML = '<h2>Digital Scoring</h2><p>Access denied.</p>';
    return;
  }

  const conferences = await apiGet('/conferences');
  let rubrics = [];
  let submissions = [];
  let scores = [];
  try {
    [rubrics, submissions, scores] = await Promise.all([
      apiGet('/rubrics'),
      apiGet('/submissions'),
      apiGet('/scores'),
    ]);
  } catch (_) {
    // Keep empty lists when a section is unavailable.
  }

  const conferenceId = conferences.length ? conferences[0].id : '';
  const conferenceRubrics = rubrics.filter((r) => r.conferenceId === Number(conferenceId));

  container.innerHTML = `
    <h2>Digital Scoring</h2>
    <div class="card-grid">
      <div class="card">
        <h3>Conference</h3>
        <div class="form-grid">
          <div class="span-full">
            <label for="jp-conference">Conference:</label>
            <select id="jp-conference">
              ${conferences.map((ev) => `<option value="${ev.id}">${esc(ev.name)}</option>`).join('')}
            </select>
          </div>
        </div>
        <p class="subtle">Select the conference whose rubrics, submissions, and scores you are managing.</p>
      </div>

      <div class="card">
        <h3>Rubrics (${conferenceRubrics.length})</h3>
        ${conferenceRubrics.length ? `
          <table class="data-table">
            <thead><tr><th>Name</th><th>Criteria</th></tr></thead>
            <tbody>
              ${conferenceRubrics.map((r) => `
                <tr>
                  <td>${esc(r.name || `Rubric #${r.id}`)}</td>
                  <td>${(r.criteria || []).map((c) => `${esc(c.name)} (max ${c.maxPoints}, w ${c.weight})`).join(', ')}</td>
                </tr>`).join('')}
            </tbody>
          </table>` : '<p class="subtle">No rubrics for this conference yet.</p>'}
        <div class="form-grid" style="margin-top:0.75rem;">
          <div><label for="jp-rubric-name">Rubric name:</label><input type="text" id="jp-rubric-name"></div>
          <div><label for="jp-criteria">Criteria (name:maxPoints:weight, comma-separated):</label>
            <input type="text" id="jp-criteria" placeholder="Innovation:25:2, Feasibility:25:1"></div>
        </div>
        <div class="actions-right" style="margin-top:0.5rem;">
          <button type="button" id="btn-add-rubric">Add Rubric</button>
        </div>
        <p id="rubric-feedback"></p>
      </div>

      <div class="card">
        <h3>Submissions (${submissions.filter((s) => s.conferenceId === Number(conferenceId)).length})</h3>
        <div class="form-grid" style="margin-top:0.5rem;">
          <div><label for="jp-comp-id">Competitor ID:</label><input type="number" id="jp-comp-id" min="1"></div>
          <div><label for="jp-file-url">File URL:</label><input type="text" id="jp-file-url" placeholder="https://…"></div>
        </div>
        <div class="actions-right" style="margin-top:0.5rem;">
          <button type="button" id="btn-add-submission">Log Submission</button>
        </div>
        <p id="submission-feedback"></p>
        ${submissions.length ? `
          <table class="data-table" style="margin-top:0.75rem;">
            <thead><tr><th>Competitor</th><th>File</th><th>Submitted</th></tr></thead>
            <tbody>
              ${submissions.map((s) => `
                <tr>
                  <td>${esc(String(s.competitorId))}</td>
                  <td><a href="${esc(s.fileUrl)}" target="_blank" rel="noopener">link</a></td>
                  <td>${esc(s.submittedAt || '—')}</td>
                </tr>`).join('')}
            </tbody>
          </table>` : ''}
      </div>

      <div class="card">
        <h3>Score a Submission</h3>
        ${conferenceRubrics.length ? `
          <div class="form-grid" style="margin-top:0.5rem;">
            <div>
              <label for="jp-score-rubric">Rubric:</label>
              <select id="jp-score-rubric">
                ${conferenceRubrics.map((r) => `<option value="${r.id}">${esc(r.name || `Rubric #${r.id}`)}</option>`).join('')}
              </select>
            </div>
            <div><label for="jp-score-comp">Competitor ID:</label><input type="number" id="jp-score-comp" min="1"></div>
          </div>
          <div id="jp-score-criteria" class="form-grid" style="margin-top:0.5rem;"></div>
          <div class="form-grid" style="margin-top:0.5rem;">
            <div class="span-full"><label for="jp-score-comments">Comments:</label>
              <textarea id="jp-score-comments" rows="3"></textarea></div>
          </div>
          <div class="actions-right" style="margin-top:0.5rem;">
            <button type="button" id="btn-add-score">Submit Score</button>
          </div>
          <p id="score-feedback"></p>` : '<p class="subtle">Create a rubric first to enable scoring.</p>'}
      </div>

      <div class="card">
        <h3>My Scores (${scores.length})</h3>
        ${scores.length ? `
          <table class="data-table">
            <thead><tr><th>Rubric</th><th>Competitor</th><th>Total</th><th>Locked</th></tr></thead>
            <tbody>
              ${scores.map((s) => `
                <tr>
                  <td>${esc(String(s.rubricId))}</td>
                  <td>${esc(String(s.competitorId))}</td>
                  <td>${Number(s.totalScore ?? 0).toFixed(2)}</td>
                  <td>${s.locked ? '🔒' : '—'}</td>
                </tr>`).join('')}
            </tbody>
          </table>` : '<p class="subtle">No scores recorded yet.</p>'}
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-tabulate">Tabulate Conference</button>
        </div>
        <div id="tabulation-result"></div>
      </div>
    </div>
  `;

  const conferenceSelect = document.getElementById('jp-conference');
  if (conferenceSelect && conferences.length) {
    conferenceSelect.addEventListener('change', () => renderRubricScore(container, { user }));
  }

  function renderCriteriaInputs() {
    const rubricId = Number(document.getElementById('jp-score-rubric')?.value);
    const rubric = conferenceRubrics.find((r) => r.id === rubricId);
    const host = document.getElementById('jp-score-criteria');
    if (!host || !rubric) return;
    host.innerHTML = (rubric.criteria || []).map((c) => `
      <div>
        <label for="jp-crit-${rubric.id}-${esc(c.name)}">${esc(c.name)} (max ${c.maxPoints}, weight ${c.weight}):</label>
        <input type="number" id="jp-crit-${rubric.id}-${esc(c.name)}" min="0" max="${c.maxPoints}" step="0.5" value="0">
      </div>`).join('');
  }
  const rubricSelect = document.getElementById('jp-score-rubric');
  if (rubricSelect) {
    rubricSelect.addEventListener('change', renderCriteriaInputs);
    renderCriteriaInputs();
  }

  document.getElementById('btn-add-rubric')?.addEventListener('click', async () => {
    const fb = document.getElementById('rubric-feedback');
    const criteriaText = document.getElementById('jp-criteria').value;
    const criteria = criteriaText.split(',').map((part) => part.trim()).filter(Boolean).map((part) => {
      const [name, maxPoints, weight] = part.split(':').map((x) => x.trim());
      return { name, maxPoints: Number(maxPoints || 10), weight: Number(weight || 1) };
    }).filter((c) => c.name && c.maxPoints > 0);
    if (!criteria.length) {
      fb.innerText = 'Enter at least one criterion as name:maxPoints:weight.';
      return;
    }
    try {
      await apiPost('/rubrics', {
        conferenceId: Number(conferenceId),
        name: document.getElementById('jp-rubric-name').value,
        criteria,
      });
      fb.innerText = 'Rubric added.';
      renderRubricScore(container, { user });
    } catch (err) {
      fb.innerText = err.message || 'Failed to add rubric.';
    }
  });

  document.getElementById('btn-add-submission')?.addEventListener('click', async () => {
    const fb = document.getElementById('submission-feedback');
    try {
      await apiPost('/submissions', {
        conferenceId: Number(conferenceId),
        competitorId: Number(document.getElementById('jp-comp-id').value),
        fileUrl: document.getElementById('jp-file-url').value,
      });
      fb.innerText = 'Submission logged.';
      renderRubricScore(container, { user });
    } catch (err) {
      fb.innerText = err.message || 'Failed to log submission.';
    }
  });

  document.getElementById('btn-add-score')?.addEventListener('click', async () => {
    const fb = document.getElementById('score-feedback');
    const rubricId = Number(document.getElementById('jp-score-rubric').value);
    const rubric = conferenceRubrics.find((r) => r.id === rubricId);
    const criterionScores = {};
    (rubric?.criteria || []).forEach((c) => {
      const input = document.getElementById(`jp-crit-${rubricId}-${esc(c.name)}`);
      criterionScores[c.name] = input ? Number(input.value || 0) : 0;
    });
    try {
      const score = await apiPost('/scores', {
        rubricId,
        competitorId: Number(document.getElementById('jp-score-comp').value),
        criterionScores,
        comments: document.getElementById('jp-score-comments').value,
      });
      fb.innerText = `Score recorded — weighted total ${Number(score.totalScore).toFixed(2)}.`;
      renderRubricScore(container, { user });
    } catch (err) {
      fb.innerText = err.message || 'Failed to record score.';
    }
  });

  document.getElementById('btn-tabulate')?.addEventListener('click', async () => {
    const host = document.getElementById('tabulation-result');
    try {
      const result = await apiGet(`/scores/tabulate/${conferenceId}`);
      host.innerHTML = result.competitors.length ? `
        <table class="data-table" style="margin-top:0.75rem;">
          <thead><tr><th>Rank</th><th>Competitor</th><th>Judges</th><th>Weighted Total</th></tr></thead>
          <tbody>
            ${result.competitors.map((row) => `
              <tr>
                <td>${row.rank}</td>
                <td>${esc(String(row.competitorId))}</td>
                <td>${row.judgeCount}</td>
                <td>${Number(row.weightedTotal).toFixed(2)}</td>
              </tr>`).join('')}
          </tbody>
        </table>` : '<p class="subtle" style="margin-top:0.75rem;">No scores to tabulate yet.</p>';
    } catch (err) {
      host.innerHTML = `<p class="subtle">${esc(err.message || 'Tabulation failed.')}</p>`;
    }
  });
}