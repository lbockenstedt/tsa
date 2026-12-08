import { apiGet, apiPost, fmtDate } from '../../api.js';

async function renderJudgeSchedule(container, { user }) {
    container.innerHTML = `
        <h2>Find & Sign Up to Judge an Event</h2>
        <input type="search" id="judge-event-search" placeholder="Search events (e.g. Graphics Design)...">
        <div id="judge-search-msg" class="mt-2"></div>
        <div id="judge-event-list" class="mt-4"></div>

        <h2 class="mt-5">My Judge Signups & Assigned Schedule</h2>
        <div id="my-judge-signups" class="mt-4"></div>
        <button class="btn btn-secondary mt-2" id="print-schedule">Print Schedule</button>
    `;

    const searchInput = document.getElementById('judge-event-search');
    const searchMsg = document.getElementById('judge-search-msg');
    const judgeEventList = document.getElementById('judge-event-list');
    const myJudgeSignups = document.getElementById('my-judge-signups');
    const printScheduleButton = document.getElementById('print-schedule');

    printScheduleButton.addEventListener('click', () => window.print());

    async function fetchAndRenderEvents(query = '') {
        try {
            const response = await apiGet(`/api/sessions?onlyOpenJudgeSlots=true&q=${encodeURIComponent(query)}`);
            const sessions = response.data;

            judgeEventList.innerHTML = '';
            if (sessions.length === 0) {
                searchMsg.textContent = 'No open judge slots found.';
                searchMsg.className = 'alert alert-info';
            } else {
                searchMsg.textContent = '';
                sessions.forEach(s => {
                    const sessionElement = document.createElement('div');
                    sessionElement.className = 'card mb-3';
                    sessionElement.innerHTML = `
                        <div class="card-body">
                            <h5 class="card-title">${s.eventName}</h5>
                            <p class="card-text"><strong>State:</strong> ${s.state}</p>
                            <p class="card-text"><strong>Location:</strong> ${s.location}</p>
                            <div id="slots-${s.id}"></div>
                        </div>
                    `;

                    const slotsContainer = sessionElement.querySelector(`#slots-${s.id}`);
                    s.timeSlots.forEach(sl => {
                        if (sl.judgeRemaining > 0) {
                            const slotElement = document.createElement('div');
                            slotElement.className = 'd-flex justify-content-between align-items-center mb-2';
                            slotElement.innerHTML = `
                                <span><strong>Time Window:</strong> ${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}</span>
                                <span><strong>Room:</strong> ${sl.room}</span>
                                <span><strong>${sl.judgeRemaining} slot(s) available</strong></span>
                                <button class="btn btn-primary" data-signup-session="${s.id}" data-signup-slot="${sl.id}">Sign Up for This Slot</button>
                            `;

                            const signupButton = slotElement.querySelector('button');
                            signupButton.addEventListener('click', async () => {
                                try {
                                    await apiPost(`/sessions/${s.id}/signups`, { role: 'JUDGE', timeSlotId: Number(sl.id) });
                                    fetchAndRenderEvents(searchInput.value);
                                    window.location.reload();
                                } catch (error) {
                                    searchMsg.textContent = `Error signing up: ${error.message}`;
                                    searchMsg.className = 'alert alert-danger';
                                }
                            });

                            slotsContainer.appendChild(slotElement);
                        }
                    });

                    judgeEventList.appendChild(sessionElement);
                });
            }
        } catch (error) {
            searchMsg.textContent = `Error fetching events: ${error.message}`;
            searchMsg.className = 'alert alert-danger';
        }
    }

    searchInput.addEventListener('input', () => {
        clearTimeout(searchTimeout);
        const searchTimeout = setTimeout(() => fetchAndRenderEvents(searchInput.value), 300);
    });

    fetchAndRenderEvents();

    async function renderMySignups() {
        try {
            const response = await apiGet('/api/signups?role=JUDGE');
            const signups = response.data;

            myJudgeSignups.innerHTML = '';
            if (signups.length === 0) {
                myJudgeSignups.innerHTML = '<p>No judge signups found.</p>';
            } else {
                signups.forEach(s => {
                    const signupElement = document.createElement('div');
                    signupElement.className = 'card mb-3';
                    signupElement.innerHTML = `
                        <div class="card-body">
                            <h5 class="card-title">${s.eventName}</h5>
                            <p class="card-text"><strong>Time Window:</strong> ${fmtDate(s.timeSlot.startsAt)} – ${fmtDate(s.timeSlot.endsAt)}</p>
                            <p class="card-text"><strong>Room:</strong> ${s.timeSlot.room}</p>
                            <button class="btn btn-danger" data-cancel-signup="${s.id}">Cancel</button>
                        </div>
                    `;

                    const cancelButton = signupElement.querySelector('button');
                    cancelButton.addEventListener('click', async () => {
                        try {
                            await apiPost(`/signups/${s.id}/cancel`);
                            window.location.reload();
                        } catch (error) {
                            alert(`Error canceling signup: ${error.message}`);
                        }
                    });

                    myJudgeSignups.appendChild(signupElement);
                });
            }
        } catch (error) {
            myJudgeSignups.innerHTML = `<p>Error fetching signups: ${error.message}</p>`;
        }
    }

    renderMySignups();
}

async function renderMySignups(container, { user }) {
    container.innerHTML = `
        <h2>My Signups</h2>
        <div id="my-signups"></div>
    `;

    const mySignupsContainer = document.getElementById('my-signups');

    async function fetchAndRenderSignups() {
        try {
            const response = await apiGet('/api/signups');
            const signups = response.data;

            mySignupsContainer.innerHTML = '';
            if (signups.length === 0) {
                mySignupsContainer.innerHTML = '<p>No signups found.</p>';
            } else {
                signups.forEach(s => {
                    const signupElement = document.createElement('div');
                    signupElement.className = 'card mb-3';
                    signupElement.innerHTML = `
                        <div class="card-body">
                            <h5 class="card-title">${s.eventName}</h5>
                            <p class="card-text"><strong>Time Window:</strong> ${fmtDate(s.timeSlot.startsAt)} – ${fmtDate(s.timeSlot.endsAt)}</p>
                            <p class="card-text"><strong>Room:</strong> ${s.timeSlot.room}</p>
                            <button class="btn btn-danger" data-cancel-signup="${s.id}">Cancel</button>
                        </div>
                    `;

                    const cancelButton = signupElement.querySelector('button');
                    cancelButton.addEventListener('click', async () => {
                        try {
                            await apiPost(`/signups/${s.id}/cancel`);
                            window.location.reload();
                        } catch (error) {
                            alert(`Error canceling signup: ${error.message}`);
                        }
                    });

                    mySignupsContainer.appendChild(signupElement);
                });
            }
        } catch (error) {
            mySignupsContainer.innerHTML = `<p>Error fetching signups: ${error.message}</p>`;
        }
    }

    fetchAndRenderSignups();
}
