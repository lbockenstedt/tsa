import { apiGet, apiPost, esc } from './api.js';

export async function mountSampleDataCard(hostEl, { onChange } = {}) {
    if (!hostEl) return;
    const status = await apiGet('/admin/sample-data');
    const card = document.createElement('div');
    card.className = 'card';

    const headerRow = document.createElement('div');
    headerRow.className = 'card-header-row';

    const title = document.createElement('h3');
    title.textContent = 'Sample / Demo Data';
    headerRow.appendChild(title);

    const actions = document.createElement('div');
    actions.className = 'actions-right';

    const btnLoadSample = document.createElement('button');
    btnLoadSample.type = 'button';
    btnLoadSample.id = 'btn-load-sample';
    btnLoadSample.className = 'btn btn-primary btn-small';
    btnLoadSample.textContent = 'Load Sample Data';
    btnLoadSample.addEventListener('click', async () => {
        await apiPost('/admin/sample-data/load');
        mountSampleDataCard(hostEl, { onChange });
        if (onChange) onChange();
    });
    actions.appendChild(btnLoadSample);

    const btnPurgeSample = document.createElement('button');
    btnPurgeSample.type = 'button';
    btnPurgeSample.id = 'btn-purge-sample';
    btnPurgeSample.className = 'btn btn-danger btn-small';
    btnPurgeSample.className = 'secondary';
    btnPurgeSample.textContent = 'Purge Sample Data';
    btnPurgeSample.disabled = !status.loaded;
    btnPurgeSample.addEventListener('click', async () => {
        if (confirm('Purge all sample data? Any real states, conferences, events, or users you created will be kept.')) {
            await apiPost('/admin/sample-data/purge');
            mountSampleDataCard(hostEl, { onChange });
            if (onChange) onChange();
        }
    });
    actions.appendChild(btnPurgeSample);
    headerRow.appendChild(actions);
    card.appendChild(headerRow);

    const statusText = document.createElement('p');
    if (status.loaded) {
        statusText.textContent = `Sample data loaded: ${status.counts.states} states, ${status.counts.conferences} conferences, ${status.counts.events} events, ${status.counts.users} users`;
    } else {
        statusText.textContent = 'No sample data currently loaded';
    }
    card.appendChild(statusText);

    const msg = document.createElement('p');
    msg.id = 'sample-data-msg';
    card.appendChild(msg);

    if (status.loaded) {
        const table = document.createElement('table');
        table.className = 'table table-sm';
        const thead = document.createElement('thead');
        const tr = document.createElement('tr');
        ['Email', 'Password', 'Role'].forEach(header => {
            const th = document.createElement('th');
            th.textContent = header;
            tr.appendChild(th);
        });
        thead.appendChild(tr);
        table.appendChild(thead);

        const tbody = document.createElement('tbody');
        status.logins.forEach(login => {
            const tr = document.createElement('tr');
            ['email', 'password', 'role'].forEach(field => {
                const td = document.createElement('td');
                td.textContent = login[field] ?? '';
                tr.appendChild(td);
            });
            tbody.appendChild(tr);
        });
        table.appendChild(tbody);
        card.appendChild(table);
    }

    if (!hostEl || !hostEl.isConnected) return;
    hostEl.innerHTML = '';
    hostEl.appendChild(card);
}

export async function mountSampleBanner(hostEl, { user, onChange } = {}) {
    if (!hostEl || !user || !user.isSuperAdmin) return;

    const status = await apiGet('/admin/sample-data').catch(() => null);
    if (!status) return;

    const banner = document.createElement('div');
    banner.className = 'banner';

    if (!status.loaded) {
        const msg = document.createElement('p');
        msg.textContent = 'Want to preview TSA with Kansas & Missouri conferences, competitions, interviews, and judge slots?';
        banner.appendChild(msg);

        const actions = document.createElement('div');
        actions.className = 'actions-right';
        const btnQuickLoadSample = document.createElement('button');
        btnQuickLoadSample.type = 'button';
        btnQuickLoadSample.id = 'btn-quick-load-sample';
        btnQuickLoadSample.className = 'btn btn-small';
        btnQuickLoadSample.textContent = 'Load Sample Data';
        btnQuickLoadSample.addEventListener('click', async () => {
            await apiPost('/admin/sample-data/load');
            if (onChange) onChange();
        });
        actions.appendChild(btnQuickLoadSample);
        banner.appendChild(actions);
    } else {
        const msg = document.createElement('p');
        msg.textContent = `Sample data is currently loaded (${status.counts.states} states, ${status.counts.conferences} conferences, ${status.counts.events} events).`;
        banner.appendChild(msg);

        const actions = document.createElement('div');
        actions.className = 'actions-right';
        const btnQuickPurgeSample = document.createElement('button');
        btnQuickPurgeSample.type = 'button';
        btnQuickPurgeSample.id = 'btn-quick-purge-sample';
        btnQuickPurgeSample.className = 'btn btn-small btn-danger';
        btnQuickPurgeSample.className = 'secondary';
        btnQuickPurgeSample.textContent = 'Purge Sample Data';
        btnQuickPurgeSample.addEventListener('click', async () => {
            if (confirm('Purge all sample data? Any real states, conferences, events, or users you created will be kept.')) {
                await apiPost('/admin/sample-data/purge');
                if (onChange) onChange();
            }
        });
        actions.appendChild(btnQuickPurgeSample);
        banner.appendChild(actions);
    }

    if (!hostEl || !hostEl.isConnected) return;
    hostEl.innerHTML = '';
    hostEl.appendChild(banner);
}
