// Sección BOOSTERS. Game: decide qué sobra para jugar, lo trae marcado y lo
// cierra al confirmar. Streaming: el set-up elegido una vez, abierto con un botón.
const Boosters = (() => {
    const TABS = [
        { id: 'game', label: 'Gaming' },
        { id: 'streaming', label: 'Streaming' },
    ];
    const STREAM_STATUS = {
        opened: 'Opened', already: 'Already open', failed: 'Failed',
        closed: 'Closed', not_open: 'Was not open', still_open: 'Still open',
    };

    let tab = TABS[0];
    let busy = false;
    let error = '';

    let game = null;            // null = todavía sin escanear; {memory, items}
    let selected = new Set();
    let closed = null;          // resultado del último cierre: {closed, freed, failed}
    const openGroups = new Set();   // grupos desplegados

    let stream = null;          // {apps, suggested}
    let streamNote = '';        // por qué no se añadió lo último
    let results = null;         // resultado del último arranque

    const api = () => window.pywebview.api;

    function subtabs() {
        return TABS.map(t => ({
            label: t.label,
            active: t === tab,
            marked: t.id === 'streaming' && !!stream && stream.apps.some(a => a.activo),
            select: () => { tab = t; },
        }));
    }

    // Una llamada a Python cada vez, con la pantalla bloqueada mientras dura
    async function run(job) {
        if (busy) return;
        busy = true;
        error = '';
        renderizar();
        try {
            await job();
        } catch (e) {
            error = String(e);
        }
        busy = false;
        renderizar();
    }

    // --- Game ---

    function setGame(answer) {
        game = { memory: answer.memory, items: answer.items };
        const ids = new Set(game.items.map(i => i.id));
        selected.forEach(id => { if (!ids.has(id)) selected.delete(id); });
    }

    const scanGame = () => run(async () => {
        closed = null;
        setGame(await api().escanear_juego());
        selected = new Set(game.items.filter(i => i.ticked).map(i => i.id));
    });

    function usage(item) {
        return humanSize(item.memory) + (item.cpu >= 1 ? ' · ' + item.cpu + '% CPU' : '');
    }

    async function closeSelected() {
        const chosen = game.items.filter(i => selected.has(i.id));
        const yes = await confirmBox({
            title: 'Close ' + chosen.length + (chosen.length === 1 ? ' app?' : ' apps?'),
            text: 'Anything not saved in them can be lost: save your work first. An app that asks you something stays open.',
            yes: 'Yes, close (' + chosen.length + ')',
            items: chosen.map(i => ({ label: i.name, value: humanSize(i.memory) })),
        });
        if (!yes) return;
        run(async () => {
            const answer = await api().cerrar_para_jugar(chosen.map(i => i.id));
            closed = answer;
            setGame(answer);
        });
    }

    function renderGame(list) {
        if (closed) {
            const box = el('div', 'un-current');
            const n = closed.closed.length;
            box.appendChild(el('div', 'un-current-title', n
                ? 'Closed ' + n + (n === 1 ? ' app' : ' apps') + ', about ' + humanSize(closed.freed) + ' of memory freed'
                : 'Nothing was closed'));
            if (n) box.appendChild(el('p', 'un-note', closed.closed.join(', ') + '.'));
            closed.failed.forEach(f => box.appendChild(el('p', 'health-failure un-note', 'Not closed: ' + f.label + '. ' + f.reason + '.')));
            list.appendChild(box);
        }
        if (!game) {
            list.appendChild(el('p', 'un-note bo-intro', 'Scan and EZLife works out what each open app is, ticks everything not needed to play and shows what has to stay open. You only untick what you want to keep, and it is remembered.'));
            return;
        }
        if (!game.items.length) {
            list.appendChild(el('p', 'un-note bo-intro', 'Nothing open that EZLife could close.'));
            return;
        }

        const bar = el('div', 'health-bar');
        const redraw = [];      // lo que cambia al marcar o desmarcar
        function drawBar() {
            const chosen = game.items.filter(i => selected.has(i.id));
            const bytes = chosen.reduce((sum, i) => sum + i.memory, 0);
            bar.innerHTML = '';
            if (busy) {
                bar.appendChild(el('span', '', 'Working...'));
                return;
            }
            const btn = el('button', 'btn-copy-path health-open primary', 'Close to play' + (chosen.length ? ' (' + chosen.length + ', ' + humanSize(bytes) + ')' : ''));
            btn.disabled = !chosen.length;
            btn.onclick = closeSelected;
            bar.appendChild(btn);
        }

        // Marca o desmarca y lo recuerda para la próxima vez
        function tick(items, on) {
            items.forEach(i => {
                if (selected.has(i.id) === on) return;
                if (on) selected.add(i.id); else selected.delete(i.id);
                api().elegir_juego(i.id, on);
            });
            redraw.forEach(draw => draw());
            drawBar();
        }

        function checkbox(items) {
            const chk = el('input');
            chk.type = 'checkbox';
            chk.disabled = busy;
            chk.onclick = e => e.stopPropagation();     // no abre ni cierra el grupo
            chk.onchange = () => tick(items, chk.checked);
            redraw.push(() => {
                const n = items.filter(i => selected.has(i.id)).length;
                chk.checked = n === items.length;
                chk.indeterminate = n > 0 && n < items.length;
            });
            return chk;
        }

        function appLine(item, withBox) {
            const line = el(withBox ? 'label' : 'div', 'health-item');
            if (withBox) line.appendChild(checkbox([item]));
            const text = el('span', 'health-label', item.name);
            text.title = item.exe;
            text.appendChild(el('span', 'health-hint', item.why
                + (item.window ? ' It has a window open.' : ' It runs in the background.')));
            line.appendChild(text);
            line.appendChild(el('span', 'health-value', usage(item)));
            return line;
        }

        // Un grupo plegado por tipo de app: una casilla para todo y, dentro, cada una
        function category(name, items) {
            const box = el('details', 'bo-category');
            box.open = openGroups.has(name);
            box.ontoggle = () => box.open ? openGroups.add(name) : openGroups.delete(name);
            const head = el('summary');
            head.appendChild(checkbox(items));
            const title = el('span', 'health-label', name);
            title.appendChild(el('span', 'health-hint', items.map(i => i.name).join(', ')));
            head.appendChild(title);
            const value = el('span', 'health-value');
            redraw.push(() => {
                const n = items.filter(i => selected.has(i.id)).length;
                value.textContent = n + ' of ' + items.length + ' · ' + humanSize(items.reduce((sum, i) => sum + i.memory, 0));
            });
            head.appendChild(value);
            box.appendChild(head);
            items.forEach(item => box.appendChild(appLine(item, true)));
            return box;
        }

        function section(title, note, items) {
            if (!items.length) return;
            list.appendChild(el('div', 'health-group', title));
            list.appendChild(el('p', 'un-note', note));
            const names = [...new Set(items.map(i => i.category))];
            names.forEach(name => list.appendChild(category(name, items.filter(i => i.category === name))));
        }

        section('Will be closed', 'Not needed to play. Open a group to see each app. What you untick stays unticked next time.',
            game.items.filter(i => i.kind === 'close'));
        section('Your choice', 'Not ticked because you may be using them. What you tick stays ticked next time.',
            game.items.filter(i => i.kind === 'optional'));

        const needed = game.items.filter(i => i.kind === 'keep');
        if (needed.length) {
            list.appendChild(el('div', 'health-group', 'Stays open'));
            list.appendChild(el('p', 'un-note', 'Something needs them to work, or closing them would not help. EZLife never closes these.'));
            const box = el('details', 'bo-category');
            box.open = openGroups.has('keep');
            box.ontoggle = () => box.open ? openGroups.add('keep') : openGroups.delete('keep');
            const head = el('summary');
            const title = el('span', 'health-label', needed.length + (needed.length === 1 ? ' app' : ' apps'));
            title.appendChild(el('span', 'health-hint', needed.map(i => i.name).join(', ')));
            head.appendChild(title);
            head.appendChild(el('span', 'health-value', humanSize(needed.reduce((sum, i) => sum + i.memory, 0))));
            box.appendChild(head);
            needed.forEach(item => box.appendChild(appLine(item, false)));
            list.appendChild(box);
        }

        redraw.forEach(draw => draw());
        drawBar();
        list.appendChild(bar);
    }

    // --- Streaming ---

    async function load() {
        try {
            stream = await api().get_streaming();
        } catch (e) {
            error = String(e);
        }
    }

    // Guarda un cambio del set-up y pinta lo que quedó guardado
    const change = job => run(async () => {
        results = null;
        const answer = await job();
        stream = answer;
        streamNote = answer.error;
    });

    function addTyped() {
        const input = document.getElementById('boNew');
        const ruta = input.value.trim();
        if (!ruta) return;
        change(async () => {
            const answer = await api().anadir_streaming(ruta);
            if (answer.ok) input.value = '';
            return answer;
        });
    }

    async function browse() {
        if (busy) return;
        const picked = await api().examinar_streaming();
        if (picked) change(() => api().anadir_streaming(picked));
    }

    const startStream = () => run(async () => {
        results = { closing: false, list: (await api().iniciar_streaming()).results };
    });

    async function closeStream() {
        const closing = stream.apps.filter(a => a.activo && a.cerrar);
        const staying = stream.apps.filter(a => a.activo && !a.cerrar && !a.url);
        const yes = await confirmBox({
            title: 'Close your streaming set-up?',
            text: 'Each program is asked to close, never forced: if OBS is live or recording it asks you first and stays open until you answer. Scripts are ended with what they started.',
            yes: 'Yes, close (' + closing.length + ')',
            items: [
                ...closing.map(a => ({ label: a.nombre, value: 'Closes' })),
                ...staying.map(a => ({ label: a.nombre, value: 'Stays open' })),
            ],
        });
        if (!yes) return;
        run(async () => {
            results = { closing: true, list: (await api().cerrar_streaming()).results };
        });
    }

    function linkButton(text, onclick) {
        const btn = el('button', 'health-link', text);
        btn.disabled = busy;
        btn.onclick = onclick;
        return btn;
    }

    function renderStreaming(list) {
        if (results) {
            const box = el('div', 'un-current');
            const failed = results.list.filter(r => ['failed', 'still_open'].includes(r.status)).length;
            box.appendChild(el('div', 'un-current-title', results.closing
                ? (failed ? failed + ' still open' : 'Your set-up is closed')
                : (failed ? failed + ' could not be opened' : 'Your set-up is open')));
            results.list.forEach(r => {
                const line = el('div', 'health-item');
                line.appendChild(el('span', 'health-label', r.nombre + (r.reason ? '. ' + r.reason + '.' : '')));
                line.appendChild(el('span', 'health-value', STREAM_STATUS[r.status]));
                box.appendChild(line);
            });
            list.appendChild(box);
        }
        if (streamNote) list.appendChild(el('p', 'health-failure un-note bo-intro', 'Not added: ' + streamNote + '.'));
        if (!stream) return;

        list.appendChild(el('div', 'health-group', 'Your set-up'));
        if (!stream.apps.length) {
            list.appendChild(el('p', 'un-note', 'Empty. Add what you open to stream: OBS, your chat, your music, the page of your channel.'));
        }
        stream.apps.forEach(app => {
            const line = el('div', 'health-item' + (app.activo ? '' : ' off'));
            const text = el('span', 'health-label', app.nombre);
            text.appendChild(el('span', 'health-hint', (app.missing ? 'File not found: ' : '') + app.ruta + (app.args ? ' ' + app.args : '')));
            if (app.shortcut) {
                const hint = el('span', 'health-hint bo-warning', 'A shortcut on your desktop opens this program with its own options.');
                hint.appendChild(linkButton('Use the shortcut', () => change(() => api().usar_acceso_streaming(app.id))));
                text.appendChild(hint);
            }
            line.appendChild(text);
            if (!app.url) {
                const closes = linkButton(app.cerrar ? 'Closes with set-up' : 'Stays open', () => change(() => api().cerrar_con_streaming(app.id, !app.cerrar)));
                closes.title = 'What CLOSE SET-UP does with it. Click to change.';
                if (!app.cerrar) closes.classList.add('off');
                line.appendChild(closes);
            }
            line.appendChild(linkButton('Remove', () => change(() => api().quitar_streaming(app.id))));
            const sw = el('button', 'health-switch' + (app.activo ? ' on' : ''));
            sw.setAttribute('role', 'switch');
            sw.setAttribute('aria-checked', app.activo);
            sw.setAttribute('aria-label', app.nombre);
            sw.title = app.activo ? 'Opens with your set-up' : 'Skipped';
            sw.disabled = busy;
            sw.onclick = () => change(() => api().activar_streaming(app.id, !app.activo));
            line.appendChild(sw);
            list.appendChild(line);
        });

        if (stream.apps.some(a => a.activo && a.cerrar)) {
            const bar = el('div', 'health-bar bo-close');
            const btn = el('button', 'btn-copy-path health-open', 'Close set-up');
            btn.disabled = busy;
            btn.onclick = closeStream;
            bar.appendChild(btn);
            bar.appendChild(el('span', 'un-note', 'For when you finish. Closes what says "Closes with set-up".'));
            list.appendChild(bar);
        }

        if (stream.suggested.length) {
            list.appendChild(el('div', 'health-group', 'Found on this PC'));
            stream.suggested.forEach(app => {
                const line = el('div', 'health-item');
                const text = el('span', 'health-label', app.nombre);
                text.appendChild(el('span', 'health-hint', app.ruta));
                line.appendChild(text);
                line.appendChild(linkButton('Add', () => change(() => api().anadir_streaming(app.ruta, app.nombre, app.args))));
                list.appendChild(line);
            });
        }
    }

    // --- Común ---

    function headline() {
        if (error) return 'Something went wrong';
        if (tab.id === 'game') {
            if (busy && !game) return 'Looking at what is open...';
            if (!game) return 'Close what you do not need before playing';
            const n = game.items.filter(i => i.kind !== 'keep').length;
            return n + (n === 1 ? ' app' : ' apps') + ' you can close. Memory in use: '
                + humanSize(game.memory.used) + ' of ' + humanSize(game.memory.total);
        }
        const active = stream ? stream.apps.filter(a => a.activo).length : 0;
        return active ? 'Your streaming set-up: ' + active + (active === 1 ? ' thing' : ' things') + ' to open' : 'Your streaming set-up';
    }

    function main() {
        if (tab.id === 'game') scanGame(); else startStream();
    }

    function render() {
        const isGame = tab.id === 'game';
        document.getElementById('boHeadline').textContent = headline();
        document.getElementById('boDesc').textContent = isGame
            ? 'Windows, antivirus, drivers and what your devices need are never closed. Nothing closes unless you confirm it.'
            : 'Choose once what you open to stream. One button opens it all; what is already open is left alone.';
        document.getElementById('boAdd').style.display = isGame ? 'none' : '';
        document.querySelectorAll('#boAdd button').forEach(b => { b.disabled = busy; });

        const btn = document.getElementById('btnBooster');
        if (isGame) {
            btn.textContent = busy ? 'WORKING...' : (game ? 'SCAN AGAIN' : 'START SCAN');
            btn.disabled = busy;
        } else {
            btn.textContent = busy ? 'WORKING...' : 'START SET-UP';
            btn.disabled = busy || !stream || !stream.apps.some(a => a.activo);
        }

        const list = document.getElementById('boList');
        const scroll = list.scrollTop;
        list.innerHTML = '';
        if (error) list.appendChild(el('p', 'health-failure un-note bo-intro', error));
        if (isGame) renderGame(list); else renderStreaming(list);
        list.scrollTop = scroll;
    }

    return { subtabs, render, load, main, addTyped, browse };
})();
