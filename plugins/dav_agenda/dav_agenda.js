/* dav_agenda v1.0 — the calendar: month, week and list, and the events that come by mail. GPL-3.0-or-later */
(function () {
    if (!window.rcmail) return;
    const L = (k, v) => { let t = rcmail.get_label(k, 'dav_agenda'); for (const x in v || {}) t = t.replace('$' + x, () => v[x]); return t; };

    // --- Al correu: el requadre «Afegeix-la al calendari» ---------------------------------------------------------------
    rcmail.addEventListener('init', () => {
        const c = document.getElementById('da-convit');
        if (!c) return;
        c.querySelector('button').addEventListener('click', e => {
            e.target.disabled = true;
            rcmail.http_post('plugin.dav_agenda.afegeix', { _uid: rcmail.env.uid, _mbox: rcmail.env.mailbox, _part: e.target.dataset.part }, rcmail.set_busy(true, 'loading'));
        });
        rcmail.addEventListener('plugin.da_afegida', r => { const b = c.querySelector('button'); if (!r.be) { b.disabled = false; return; } const s = document.createElement('span'); s.className = 'da-c-fet'; s.textContent = '✓ ' + r.text; b.replaceWith(s); });
    });
    if (!rcmail.env.dav_agenda || rcmail.env.task !== 'calendari') return;

    // --- Els dies són textos «2027-01-12»: així cap canvi d'hora no els pot moure -----------------------------------------
    const IDIOMA = String(rcmail.env.locale || 'en_US').replace('_', '-'), ZONA = rcmail.env.dav_agenda.zona;
    const D = s => new Date(s + 'T12:00:00Z'), S = d => d.toISOString().slice(0, 10), mes = (s, n) => { const d = D(s); d.setUTCDate(d.getUTCDate() + n); return S(d); };
    const mesos = (s, n) => { const d = D(s.slice(0, 8) + '01'); d.setUTCMonth(d.getUTCMonth() + n); return S(d); }, setmana = s => mes(s, -((D(s).getUTCDay() + 7 - rcmail.env.dav_agenda.dilluns) % 7)), dies = (a, b) => Math.round((D(b) - D(a)) / 864e5);
    const F = o => { const f = new Intl.DateTimeFormat(IDIOMA, Object.assign({ timeZone: 'UTC' }, o)); return s => f.format(D(s)); };
    const f_mes = F({ month: 'long', year: 'numeric' }), f_curt = F({ weekday: 'short', day: 'numeric' }), f_llarg = F({ weekday: 'long', day: 'numeric', month: 'long' }), f_tot = F({ weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }), f_nom = F({ weekday: 'short' }), f_dm = F({ day: 'numeric', month: 'short' });
    const ara = () => { const p = new Intl.DateTimeFormat('sv-SE', { timeZone: ZONA, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).format(new Date()).split(' '); return { d: p[0], h: p[1].slice(0, 5) }; };
    const min = h => h ? +h.slice(0, 2) * 60 + +h.slice(3, 5) : 0, hm = m => { m = Math.max(0, Math.min(1439, m)); return String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0'); };
    const guarda = (k, v) => { try { if (v === undefined) return localStorage.getItem('dav_agenda_' + k); localStorage.setItem('dav_agenda_' + k, v); } catch (e) { return null; } };
    const petit = () => window.innerWidth < 640;

    const E = { vista: guarda('vista') || 'mes', dia: ara().d, cites: [], cal: [], estat: null, decideix: [], ara: 0, llest: false, de: '', fins: '' };
    let arrel, cos, focus = null;

    // Tot el text entra com a text: res del que diu una cita no es pot tornar codi
    function el(tag, classe, text, atr) {
        const x = document.createElement(tag);
        if (classe) x.className = classe;
        if (text !== undefined && text !== null) x.textContent = text;
        for (const k in atr || {}) { if (k === 'on') { for (const v in atr.on) x.addEventListener(v, atr.on[v]); } else if (k === 'estil') { for (const v in atr.estil) x.style.setProperty(v, atr.estil[v]); } else if (atr[k] !== false && atr[k] !== null && atr[k] !== undefined) x.setAttribute(k, atr[k] === true ? '' : atr[k]); }
        return x;
    }
    const boto = (t, classe, fes, atr) => el('button', classe, t, Object.assign({ type: 'button', on: { click: fes } }, atr));

    // --- Dades -----------------------------------------------------------------------------------------------------------
    function marge() {
        if (vista() === 'mes') { const a = setmana(E.dia.slice(0, 8) + '01'), fi = mes(mesos(E.dia, 1), -1); return [a, mes(setmana(fi), 6)]; }
        if (vista() === 'setmana') { const a = setmana(E.dia); return [a, mes(a, 6)]; }
        return [E.dia, mes(E.dia, 60)];
    }
    const vista = () => petit() && E.vista === 'setmana' ? 'llista' : E.vista;
    function demana(calla) {
        [E.de, E.fins] = marge();
        rcmail.http_request('dades', { _de: E.de, _fins: E.fins }, calla ? null : rcmail.set_busy(true, 'loading'));
    }
    rcmail.addEventListener('plugin.da_dades', r => { if (r.de !== E.de || r.fins !== E.fins) return; E.cites = r.cites; E.cal = r.calendaris; E.estat = r.estat; E.decideix = r.decideix || []; E.ara = r.ara; E.llest = true; pinta(); });
    rcmail.addEventListener('plugin.da_refes', () => demana(true));
    const color = c => (E.cal.find(x => x.id === c) || {}).color || '#2f6fd6', cal = c => E.cal.find(x => x.id === c) || {};
    function ves(d, v) { if (v) { E.vista = v; guarda('vista', v); } E.dia = d; demana(); pinta(); }
    const salta = n => ves(vista() === 'mes' ? mesos(E.dia, n) : mes(E.dia, n * (vista() === 'setmana' ? 7 : 30)));

    // --- La cara ---------------------------------------------------------------------------------------------------------
    function titol() {
        if (vista() === 'mes') return f_mes(E.dia);
        const a = marge(); return f_dm(a[0]) + ' – ' + f_dm(a[1]) + ' ' + a[1].slice(0, 4);
    }
    function pinta() {
        const v = vista(), vell = cos && cos.querySelector('.da-hores') ? cos.querySelector('.da-hores').scrollTop : null, f = document.activeElement && arrel.contains(document.activeElement) ? document.activeElement.dataset.k : null;
        arrel.textContent = '';
        const b = el('div', 'da-barra');
        b.append(boto(L('nova'), 'btn btn-primary da-nova', () => formulari(null, E.dia === ara().d || v !== 'llista' ? null : E.dia), { 'data-k': 'nova', disabled: !E.cal.some(c => c.escriu) }),
            boto(L('avui'), 'btn btn-secondary', () => ves(ara().d), { 'data-k': 'avui' }),
            boto('‹', 'btn btn-secondary da-fletxa da-abans', () => salta(-1), { 'aria-label': L('abans'), title: L('abans'), 'data-k': 'abans' }), boto('›', 'btn btn-secondary da-fletxa da-despres', () => salta(1), { 'aria-label': L('despres'), title: L('despres'), 'data-k': 'despres' }),
            el('h2', 'da-titol', titol(), { 'aria-live': 'polite' }));
        const g = el('div', 'da-vistes', null, { role: 'group', 'aria-label': L('vista') });
        ['mes', 'setmana', 'llista'].forEach(k => { if (k === 'setmana' && petit()) return; g.append(boto(L(k), 'da-v', () => ves(E.dia, k), { 'aria-pressed': v === k ? 'true' : 'false', 'data-k': 'v-' + k })); });
        b.append(g); arrel.append(b);
        const p = el('div', 'da-peu');
        if (E.cal.length) {
            const c = el('div', 'da-cals', null, { role: 'group', 'aria-label': L('calendaris') });
            E.cal.forEach(x => { const i = el('input', '', null, { type: 'checkbox', checked: x.visible, 'data-k': 'cal-' + x.id, on: { change: ev => { x.visible = ev.target.checked; envia({ op: 'mostra', calendari: x.id, si: x.visible }); } } }); const l = el('label', 'da-cal', null, { estil: { '--c': x.color } }); l.append(i, el('span', '', x.nom)); c.append(l); });
            p.append(c);
        }
        if (E.estat) p.append(estat());
        arrel.append(p);
        E.decideix.forEach(x => {      // n'han desaparegut moltes de cop: no s'ha esborrat res, i es pregunta
            const q = el('div', 'da-decideix', null, { role: 'alert' }), tria = si => { q.querySelectorAll('button').forEach(b => { b.disabled = true; }); rcmail.http_post('decideix', { _que: x.que, _si: si ? 1 : 0 }, rcmail.set_busy(true, 'loading')); };
            q.append(el('span', '', L('decideix_' + x.que, { n: x.n, nom: x.nom })), boto(L('decideix_no'), 'btn btn-primary btn-sm', () => tria(false), { 'data-k': 'no-' + x.que }), boto(L('decideix_si'), 'btn btn-secondary btn-sm', () => tria(true), { 'data-k': 'si-' + x.que })); arrel.append(q);
        });
        cos = el('div', 'da-cos da-' + v); arrel.append(cos);
        if (!E.llest) cos.append(el('p', 'da-buit', L('carregant')));
        else if (!E.cal.length) { const x = el('div', 'da-buit'); x.append(el('h3', '', L('cap_cal')), el('p', '', L('cap_cal2'))); cos.append(x); }
        else ({ mes: pinta_mes, setmana: pinta_setmana, llista: pinta_llista })[v]();
        if (vell !== null && cos.querySelector('.da-hores')) cos.querySelector('.da-hores').scrollTop = vell;
        if (f) { const x = arrel.querySelector('[data-k="' + CSS.escape(f) + '"]'); if (x) x.focus({ preventScroll: true }); }
    }
    function estat() {
        const e = E.estat, x = el('p', 'da-estat' + (e.que ? ' mal' : ''), null, { role: 'status' }), n = e.pujar ? ' · ' + L('pendents', { n: e.pujar }) : '';
        if (!e.que) { const s = Math.max(0, E.ara - e.be); x.textContent = e.be ? L('aldia') + ' · ' + (s < 90 ? L('aramateix') : new Intl.RelativeTimeFormat(IDIOMA, { numeric: 'auto' }).format(-(s < 5400 ? Math.round(s / 60) : Math.round(s / 3600)), s < 5400 ? 'minute' : 'hour')) + n : ''; }
        else x.textContent = L(['offline', 'password'].includes(e.que) ? e.que : 'other') + n;
        return x;
    }
    const nom = c => c.n || L('sensetitol');
    const parla = (c, veu) => [veu, f_llarg(c.d0) + (c.t ? (c.d1 !== c.d0 ? ' ' + L('fins') + ' ' + f_llarg(c.d1) : ', ' + L('totdia')) : ', ' + c.h0 + '–' + c.h1), c.l, cal(c.c).nom, c.a ? L('anulladacurt') : '', c.p ? L('perpujar') : ''].filter(Boolean).join('. ');
    function cita(c, text, extra) {
        const diu = parla(c, (text.hora ? text.hora + ' ' : '') + text.nom);      // el nom que es llegeix comença pel que es veu
        const x = boto(null, 'da-cita' + (c.t || c.d0 !== c.d1 ? ' tot' : '') + (c.a ? ' anullada' : '') + (c.p ? ' pendent' : '') + (extra ? ' ' + extra : ''), ev => { ev.stopPropagation(); obre(c); }, { title: diu, 'aria-label': diu, 'data-k': 'c' + c.o + '-' + c.m + '-' + (text.k || ''), estil: { '--c': color(c.c) } });
        if (text.hora) x.append(el('span', 'da-h', text.hora), ' ');
        x.append(el('span', 'da-n', text.nom)); return x;
    }

    function pinta_mes() {
        const avui = ara().d, m = E.dia.slice(0, 7), cap = el('div', 'da-caps'), a = marge(), n = (dies(a[0], a[1]) + 1) / 7;
        for (let i = 0; i < 7; i++) cap.append(el('span', '', f_nom(mes(a[0], i))));
        cos.append(cap);
        const q = el('div', 'da-quadre', null, { estil: { '--n': n } }); cos.append(q);
        const alt = petit() ? 0 : Math.max(1, Math.floor(((q.clientHeight || 600) / n - 30) / 24));      // quantes en caben a cada dia
        for (let s = 0; s < n; s++) {
            const d0 = mes(a[0], s * 7), d6 = mes(d0, 6), w = el('div', 'da-set', null, { estil: { '--l': Math.max(1, alt) } }); q.append(w);
            const seves = E.cites.filter(c => c.d0 <= d6 && c.d1 >= d0).sort((x, y) => (x.d0 < d0 ? d0 : x.d0).localeCompare(y.d0 < d0 ? d0 : y.d0) || dies(y.d0, y.d1) - dies(x.d0, x.d1) || y.t - x.t || x.h0.localeCompare(y.h0));
            const ple = [0, 1, 2, 3, 4, 5, 6].map(() => []), compta = Array(7).fill(0);
            for (let i = 0; i < 7; i++) {
                const d = mes(d0, i), c = el('div', 'da-dia' + (d === avui ? ' avui' : '') + (d.slice(0, 7) !== m ? ' altre' : ''), null, { estil: { 'grid-column': i + 1 } });
                const num = boto(String(+d.slice(8)), 'da-num', ev => { ev.stopPropagation(); petit() ? ves(d, 'llista') : formulari(null, d); }, { 'aria-label': +d.slice(8) + ': ' + (petit() ? L('totsdeldia', { dia: f_llarg(d) }) : L('novacitael', { dia: f_llarg(d) })), title: petit() ? null : L('novacitael', { dia: f_llarg(d) }), 'aria-current': d === avui ? 'date' : null, 'data-k': 'd' + d });
                c.append(num);
                if (petit()) { const p = el('div', 'da-punts'); E.cites.filter(x => x.d0 <= d && x.d1 >= d).slice(0, 4).forEach(x => p.append(el('i', '', null, { estil: { '--c': color(x.c) } }))); c.append(p); c.addEventListener('click', () => ves(d, 'llista')); }
                else c.addEventListener('click', () => E.cal.some(x => x.escriu) && formulari(null, d));
                w.append(c);
            }
            if (petit()) continue;
            const amaga = Array(7).fill(0), posa = [];
            seves.forEach(c => { const i = Math.max(0, dies(d0, c.d0)), j = Math.min(6, dies(d0, c.d1)); let l = 0; while (true) { let lliure = true; for (let k = i; k <= j; k++) if (ple[k][l]) lliure = false; if (lliure) break; l++; } for (let k = i; k <= j; k++) { ple[k][l] = 1; compta[k]++; } posa.push([c, i, j, l]); });
            const passa = [0, 1, 2, 3, 4, 5, 6].map(k => ple[k].length > alt);
            posa.forEach(([c, i, j, l]) => {
                let topall = alt; for (let k = i; k <= j; k++) if (passa[k]) topall = alt - 1;
                if (l >= topall) { for (let k = i; k <= j; k++) amaga[k]++; return; }
                const x = cita(c, { hora: c.t || c.d0 !== c.d1 ? '' : c.h0, nom: nom(c), k: d0 }, (c.d0 < d0 ? 've' : '') + (c.d1 > d6 ? ' va' : '')); x.style.gridColumn = (i + 1) + ' / span ' + (j - i + 1); x.style.gridRow = l + 2; w.append(x);
            });
            amaga.forEach((k, i) => { if (!k) return; const d = mes(d0, i), x = boto(L('mesn', { n: k }), 'da-mes', ev => { ev.stopPropagation(); ves(d, 'llista'); }, { 'aria-label': L('mesn', { n: k }) + '. ' + L('totsdeldia', { dia: f_llarg(d) }), 'data-k': 'm' + d }); x.style.gridColumn = i + 1; x.style.gridRow = alt + 1; w.append(x); });
        }
    }

    const ALT = 48;      // píxels de cada hora
    function pinta_setmana() {
        const avui = ara(), d0 = marge()[0], cap = el('div', 'da-setcap'), tot = el('div', 'da-settot'), h = el('div', 'da-hores', null, { tabindex: 0, role: 'region', 'aria-label': titol() }), g = el('div', 'da-setcos', null, { estil: { height: 24 * ALT + 'px' } });
        cap.append(el('span', 'da-esq')); tot.append(el('span', 'da-esq', L('totdia')));
        const llargues = E.cites.filter(c => c.t || dies(c.d0, c.d1) > 0), ple = [0, 1, 2, 3, 4, 5, 6].map(() => []);
        for (let i = 0; i < 7; i++) { const d = mes(d0, i); cap.append(boto(f_curt(d), 'da-setdia' + (d === avui.d ? ' avui' : ''), () => formulari(null, d), { 'aria-label': f_curt(d) + ': ' + L('novacitael', { dia: f_llarg(d) }), title: L('novacitael', { dia: f_llarg(d) }), 'aria-current': d === avui.d ? 'date' : null, 'data-k': 'd' + d })); }
        llargues.forEach(c => { const i = Math.max(0, dies(d0, c.d0)), j = Math.min(6, dies(d0, c.d1)); let l = 0; while (true) { let lliure = true; for (let k = i; k <= j; k++) if (ple[k][l]) lliure = false; if (lliure) break; l++; } for (let k = i; k <= j; k++) ple[k][l] = 1; const x = cita(c, { hora: c.t ? '' : c.h0, nom: nom(c), k: 't' }, (c.d0 < d0 ? 've' : '') + (c.d1 > mes(d0, 6) ? ' va' : '')); x.style.gridColumn = (i + 2) + ' / span ' + (j - i + 1); x.style.gridRow = l + 1; tot.append(x); });
        for (let i = 1; i < 24; i++) g.append(el('span', 'da-hora', hm(i * 60), { estil: { top: i * ALT + 'px' } }));
        for (let i = 0; i < 7; i++) {
            const d = mes(d0, i), c = el('div', 'da-col' + (d === avui.d ? ' avui' : ''), null, { estil: { 'grid-column': i + 2 }, on: { click: ev => { if (ev.target !== c || !E.cal.some(x => x.escriu)) return; const m = Math.floor((ev.clientY - c.getBoundingClientRect().top) / ALT * 2) * 30; formulari(null, d, hm(m)); } } });
            const V = E.cites.filter(x => !x.t && x.d0 === x.d1 && x.d0 === d).map(x => ({ c: x, a: min(x.h0), b: Math.max(min(x.h0) + 25, min(x.h1) || 1440) })).sort((x, y) => x.a - y.a || y.b - x.b);
            let grup = [], fi = -1; const tanca = () => { const n = Math.max(1, ...grup.map(x => x.k + 1)); grup.forEach(x => { x.n = n; }); grup = []; };      // les que es trepitgen, una al costat de l'altra
            V.forEach(x => { if (x.a >= fi) { tanca(); fi = -1; } const usats = grup.filter(y => y.b > x.a).map(y => y.k); x.k = 0; while (usats.includes(x.k)) x.k++; grup.push(x); fi = Math.max(fi, x.b); }); tanca();
            V.forEach(x => { const e = cita(x.c, { hora: x.c.h0 + (x.b - x.a >= 45 ? '–' + x.c.h1 : ''), nom: nom(x.c) }, 'bloc' + (x.b - x.a < 45 ? ' curta' : '')); e.style.top = x.a / 60 * ALT + 'px'; e.style.height = Math.max(20, (Math.min(1440, x.b) - x.a) / 60 * ALT - 2) + 'px'; e.style.left = x.k / x.n * 100 + '%'; e.style.width = 'calc(' + 100 / x.n + '% - 3px)'; c.append(e); });
            if (d === avui.d) c.append(el('span', 'da-ara', null, { estil: { top: min(avui.h) / 60 * ALT + 'px' } }));
            g.append(c);
        }
        h.append(g); cos.append(cap); if (llargues.length) cos.append(tot); cos.append(h); h.scrollTop = 7.5 * ALT;
    }

    function pinta_llista() {
        const avui = ara().d, G = {}; E.cites.forEach(c => { const d = c.d0 < E.dia ? E.dia : c.d0; (G[d] = G[d] || []).push(c); });
        const K = Object.keys(G).sort(); if (!K.length) { cos.append(el('p', 'da-buit', L('cap'))); return; }
        K.forEach(d => {
            const s = el('section', 'da-grup' + (d === avui ? ' avui' : '')); s.append(el('h3', '', f_tot(d))); const u = el('ul');
            G[d].sort((x, y) => y.t - x.t || x.h0.localeCompare(y.h0)).forEach(c => {
                const li = el('li'), x = boto(null, 'da-fila' + (c.a ? ' anullada' : ''), () => obre(c), { 'data-k': 'l' + c.o + '-' + c.m, estil: { '--c': color(c.c) } }), t = el('span', 'da-f-t');
                x.append(el('span', 'da-f-h', c.t ? L('totdia') : c.d0 !== c.d1 ? c.h0 : c.h0 + ' – ' + c.h1)); t.append(el('b', '', nom(c))); if (c.d1 !== c.d0) t.append(el('span', 'da-f-l', L('fins') + ' ' + f_llarg(c.d1) + (c.t ? '' : ', ' + c.h1))); if (c.l) t.append(el('span', 'da-f-l', c.l)); if (c.p) t.append(el('span', 'da-f-l', L('perpujar'))); x.append(t); li.append(x); u.append(li);
            }); s.append(u); cos.append(s);
        });
    }

    // --- Una cita --------------------------------------------------------------------------------------------------------
    let dialeg = null;
    const tanca = () => { if (dialeg) { const d = dialeg; dialeg = null; d.dialog('close'); } };
    function finestra(cont, t, botons, w) { tanca(); dialeg = rcmail.show_popup_dialog($(cont), t, botons, { width: w || 460, closeOnEscape: true, close: function () { if (dialeg && dialeg[0] === this) dialeg = null; $(this).remove(); } }); return dialeg; }
    const quan = c => c.tot ? f_tot(c.d0) + (c.d1 !== c.d0 ? ' ' + L('fins') + ' ' + f_tot(c.d1) : '') + ' · ' + L('totdia') : f_tot(c.d0) + ', ' + c.h0 + (c.d1 !== c.d0 ? ' ' + L('fins') + ' ' + f_tot(c.d1) + ', ' : ' – ') + c.h1;
    const obre = c => rcmail.http_request('mira', { _id: c.o, _marca: c.m }, rcmail.set_busy(true, 'loading'));
    const clau_rep = r => !r ? '' : r.complexa ? 'complexa' : ['DAILY1', 'WEEKLY1', 'WEEKLY2', 'MONTHLY1', 'YEARLY1'].includes(r.freq + r.cada) && !r.cops ? r.freq + r.cada : 'complexa';
    const nom_avis = a => a === null || a === undefined ? '' : a === 'altres' ? L('avis_altres') : [0, 10, 30, 60, 1440].includes(a) ? L('avis_' + a) : L('avis_n', { n: a });
    rcmail.addEventListener('plugin.da_cita', c => {
        const x = el('div', 'da-fitxa'), l = el('dl'); x.append(el('p', 'da-quan', quan(c)));
        const f = (k, v) => { if (!v) return; l.append(el('dt', '', L(k)), v instanceof Node ? v : el('dd', '', v)); };
        f('lloc', c.lloc); if (c.regla) f('repeteix', L('rep_' + clau_rep(c.regla)) + (c.regla.fins ? ', ' + L('fins') + ' ' + f_llarg(c.regla.fins) : ''));
        f('avis', nom_avis(c.avis)); f('organitza', c.organitza); if ((c.hi_van || []).length) f('qui', c.hi_van.map(p => p.nom).join(', '));
        if (/^https?:\/\//.test(c.web || '')) { const d = el('dd'); d.append(el('a', '', c.web, { href: c.web, target: '_blank', rel: 'noopener noreferrer' })); f('web', d); }
        f('calendaricamp', c.nom_cal); if (c.notes) { l.append(el('dt', '', L('notes')), el('dd', 'da-notes', c.notes)); } x.append(l);
        if (c.estat === 'CANCELLED') x.prepend(el('p', 'da-av', L('anulladacurt'))); if (!c.escriu) x.append(el('p', 'da-av', L('nomesmirar')));
        finestra(x, c.titol || L('sensetitol'), c.escriu ? [{ text: L('edita'), class: 'mainaction edit', click: () => formulari(c) }, { text: L('esborra'), class: 'delete', click: () => esborra(c) }, { text: L('tanca'), class: 'cancel', click: tanca }] : [{ text: L('tanca'), class: 'cancel', click: tanca }]);
    });
    function quins(t, fet) { finestra(el('p', 'da-pregunta', L(t)), L('quins'), [{ text: L('nomesaquest'), class: 'mainaction save', click: () => { tanca(); fet('un'); } }, { text: L('tots'), class: t === 'quinsesborra' ? 'delete' : 'save', click: () => { tanca(); fet('tots'); } }, { text: L('cancella'), class: 'cancel', click: tanca }]); }
    function esborra(c) {
        if (c.rep) { quins('quinsesborra', a => envia({ op: 'esborra', id: c.id, marca: c.marca, abast: a })); return; }
        const x = el('div', 'da-pregunta'); x.append(el('p', '', L('segur', { nom: c.titol || L('sensetitol') })), el('p', 'da-suau', L('segurtot')));
        finestra(x, L('esborra'), [{ text: L('esborra'), class: 'mainaction delete', click: () => { tanca(); envia({ op: 'esborra', id: c.id }); } }, { text: L('cancella'), class: 'cancel', click: tanca }]);
    }
    const envia = x => rcmail.http_post('desa', { _dades: JSON.stringify(x) }, rcmail.set_busy(true, 'loading'));
    rcmail.addEventListener('plugin.da_fet', r => { if (r.be) { tanca(); } else if (dialeg) dialeg.closest('.ui-dialog').find('button.save').prop('disabled', false); demana(true); });

    function formulari(c, d, h) {
        const nou = !c, W = E.cal.filter(x => x.escriu); if (nou && !W.length) return;
        if (nou) { const a = ara(), h0 = h || hm(Math.min(1380, (Math.floor(min(a.h) / 60) + 1) * 60)); d = d || (E.vista === 'mes' && E.dia.slice(0, 7) !== a.d.slice(0, 7) ? E.dia.slice(0, 8) + '01' : E.dia < a.d && vista() === 'setmana' ? E.dia : a.d); c = { titol: '', tot: 0, d0: d, d1: d, h0: h0, h1: hm(min(h0) + 60), lloc: '', notes: '', avis: null, regla: null, calendari: +guarda('cal') || W[0].id }; }
        const f = el('form', 'da-form', null, { novalidate: true }), camp = (k, x, classe) => { const l = el('label', 'da-camp' + (classe ? ' ' + classe : '')); l.append(el('span', '', L(k)), x); f.append(l); return x; }, text = (v, atr) => { const x = el('input', 'form-control', null, Object.assign({ type: 'text' }, atr)); x.value = v; return x; }, tria = (O, v) => { const x = el('select', 'form-control custom-select'); O.forEach(o => x.append(el('option', '', o[1], { value: o[0] }))); x.value = v; return x; };
        const t = camp('titol', text(c.titol || '', { maxlength: 300 })), tl = el('label', 'da-si'), tot = el('input', '', null, { type: 'checkbox' }); tot.checked = !!c.tot; tl.append(tot, el('span', '', L('totdia'))); f.append(tl);
        const parell = (k, a, b) => { const g = el('div', 'da-camp', null, { role: 'group', 'aria-label': L(k) }), p = el('div', 'da-parell'); g.append(el('span', '', L(k)), p); const x = text(a, { type: 'date', required: true, 'aria-label': L(k), min: '1900-01-01', max: '2199-12-31' }), y = text(b, { type: 'time', 'aria-label': L(k) + ', ' + L('hora') }); p.append(x, y); f.append(g); return [x, y]; };
        const [d0, h0] = parell('comenca', c.d0, c.h0 || '09:00'), [d1, h1] = parell('acaba', c.d1, c.h1 || '10:00'), veu = () => { h0.hidden = h1.hidden = tot.checked; }; veu(); tot.addEventListener('change', veu);
        // Si es mou el principi, el final el segueix: la cita dura el mateix
        let abans = [d0.value, h0.value]; const segueix = () => { if (!d0.value || !d1.value) return; const n = dies(abans[0], d0.value); if (n) d1.value = mes(d1.value, n); if (h0.value && h1.value && abans[1] && !tot.checked && d0.value === d1.value) { const m = min(h1.value) + min(h0.value) - min(abans[1]); if (m > min(h0.value) && m < 1440) h1.value = hm(m); } abans = [d0.value, h0.value]; }; d0.addEventListener('change', segueix); h0.addEventListener('change', segueix);
        const cl = camp('calendaricamp', tria((nou ? W : E.cal).map(x => [x.id, x.nom]), nou && !W.some(x => x.id === c.calendari) ? W[0].id : c.calendari)); cl.disabled = !nou;
        const lloc = camp('lloc', text(c.lloc || '', { maxlength: 300 })), kr = clau_rep(c.regla), R = ['', 'DAILY1', 'WEEKLY1', 'WEEKLY2', 'MONTHLY1', 'YEARLY1'].concat(kr === 'complexa' ? ['complexa'] : []), rep = camp('repeteix', tria(R.map(k => [k, L('rep_' + k)]), kr)), fins = camp('finsel', text((c.regla || {}).fins || '', { type: 'date', title: L('sempre') })), fl = fins.closest('label'), vf = () => { fl.hidden = !rep.value || rep.value === 'complexa'; }; vf(); rep.addEventListener('change', vf);
        const ka = c.avis === null || c.avis === undefined ? '' : String(c.avis), A = ['', '0', '10', '30', '60', '1440'].concat(['', '0', '10', '30', '60', '1440'].includes(ka) ? [] : [ka]), av = camp('avis', tria(A.map(k => [k, k === '' ? L('avis_') : nom_avis(k === 'altres' ? k : +k)]), ka)), notes = camp('notes', el('textarea', 'form-control', null, { rows: 3, maxlength: 8000 })); notes.value = c.notes || '';
        const mal = el('p', 'da-av mal', '', { role: 'alert', hidden: true }); f.append(mal);
        const fes = () => {
            const diu = (k, x) => { mal.textContent = L(k); mal.hidden = false; x.focus(); };
            if (!d0.value || !d1.value || !tot.checked && (!h0.value || !h1.value)) return diu('faltadia', !d0.value ? d0 : !d1.value ? d1 : !h0.value ? h0 : h1);
            if (d1.value < d0.value || !tot.checked && d1.value === d0.value && h1.value < h0.value) return diu('malament', d1.value < d0.value ? d1 : h1);
            const x = { op: nou ? 'crea' : 'canvia', titol: t.value.trim(), tot: tot.checked, d0: d0.value, d1: d1.value, h0: h0.value, h1: h1.value, lloc: lloc.value.trim(), notes: notes.value.trim(), avis: av.value === ka && !nou ? 'igual' : av.value === '' ? null : +av.value };
            if (nou) { x.calendari = +cl.value; guarda('cal', cl.value); } else { x.id = c.id; x.marca = c.marca; }
            const r = rep.value && rep.value !== 'complexa' ? { freq: rep.value.slice(0, -1), cada: +rep.value.slice(-1), fins: fins.value } : null, canvia_rep = nou ? !!r : rep.value !== kr || r && (fins.value || '') !== ((c.regla || {}).fins || ''); if (canvia_rep) x.regla = r;
            if (!nou && c.rep && !canvia_rep) quins('quinscanvia', a => { x.abast = a; envia(x); });
            else { if (!nou && c.rep) x.abast = 'tots'; dialeg.closest('.ui-dialog').find('button.save').prop('disabled', true); envia(x); }
        };
        f.addEventListener('submit', ev => { ev.preventDefault(); fes(); });
        finestra(f, L(nou ? 'nova' : 'editacita'), [{ text: L('desa'), class: 'mainaction save', click: fes }, { text: L('cancella'), class: 'cancel', click: tanca }], 480); setTimeout(() => t.focus(), 80);
    }

    // --- En marxa --------------------------------------------------------------------------------------------------------
    rcmail.addEventListener('init', () => {
        arrel = document.getElementById('da-ag'); if (!arrel) return;
        pinta(); demana();
        let ample = petit(), alt = window.innerHeight, t; window.addEventListener('resize', () => { clearTimeout(t); t = setTimeout(() => { if (petit() !== ample) { ample = petit(); demana(); } if (window.innerHeight !== alt || vista() === 'mes') { alt = window.innerHeight; pinta(); } }, 150); });
        setInterval(() => { if (!document.hidden && !dialeg) demana(true); }, 120000); document.addEventListener('visibilitychange', () => { if (!document.hidden && !dialeg) demana(true); });
        document.addEventListener('keydown', ev => { if (dialeg || ev.ctrlKey || ev.metaKey || ev.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName) || ev.target.closest && ev.target.closest('.da-hores') && ev.key.startsWith('Arrow') && !['ArrowLeft', 'ArrowRight'].includes(ev.key)) return; if (ev.key === 'ArrowLeft') salta(-1); else if (ev.key === 'ArrowRight') salta(1); });
    });
})();
