/* snooze_mail v1.0 — the button, the list of days and the line inside the folder. GPL-3.0-or-later */
(function () {
    if (!window.rcmail) return;
    var L = function (k) { return rcmail.get_label(k, 'snooze_mail'); };
    var idioma = function () { return String(rcmail.env.locale || 'en_US').replace('_', '-'); };
    var dues = function (n) { return (n < 10 ? '0' : '') + n; };
    var a_camp = function (d) { return d.getFullYear() + '-' + dues(d.getMonth() + 1) + '-' + dues(d.getDate()) + 'T' + dues(d.getHours()) + ':' + dues(d.getMinutes()); };
    var curt = function (d) { return new Intl.DateTimeFormat(idioma(), { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }).format(d); };
    var dia = function (mes, hora) { var d = new Date(); d.setDate(d.getDate() + mes); d.setHours(hora, 0, 0, 0); return d; };

    // Avui a la tarda (si encara no són les 5), demà, el cap de setmana i dilluns
    function opcions() {
        var ara = new Date(), w = ara.getDay(), O = [];
        if (ara.getHours() < 17) O.push(['avui', dia(0, 18)]);
        O.push(['dema', dia(1, 8)]);
        if (w >= 1 && w <= 4) O.push(['dissabte', dia(6 - w, 9)]);
        if (w !== 0) O.push(['dilluns', dia((8 - w) % 7 || 7, 8)]);
        O.push(['mes', dia(30, 8)]);
        return O;
    }

    function tria(fet) {
        var llista = $('<ul class="sn-menu">'), camp = $('<input type="datetime-local" class="form-control">').attr({ min: a_camp(new Date(Date.now() + 5 * 60000)), value: a_camp(dia(1, 8)), 'aria-label': L('triadata') }), finestra;
        var tanca = function (d) { finestra.dialog('close'); fet(d); };
        $.each(opcions(), function (_, o) {
            $('<li>').append($('<button type="button" class="sn-op">').append($('<span>').text(L('op_' + o[0])), $('<span class="sn-quan">').text(curt(o[1]))).on('click', function () { tanca(o[1]); })).appendTo(llista);
        });
        finestra = rcmail.simple_dialog($('<div class="sn-dialeg">').append(llista, $('<label class="sn-altra">').append($('<span>').text(L('triadata')), camp)), L('titol'), function () {
            var d = camp.val() ? new Date(camp.val()) : null;
            if (!d || isNaN(d.getTime()) || d.getTime() < Date.now() + 60000) { rcmail.display_message(L('datadolenta'), 'error'); camp.trigger('focus'); return false; }
            fet(d); return true;
        }, { button: L('posposa'), button_class: 'mainaction save', width: 420 });
        setTimeout(function () { llista.find('button').first().trigger('focus'); }, 60);
    }

    function posposa() {
        var dades = rcmail.selection_post_data();
        if (!dades._uid || rcmail.env.mailbox === rcmail.env.snooze_mail.folder) return;
        tria(function (d) { dades._quan = Math.floor(d.getTime() / 1000); rcmail.http_post('plugin.snooze_mail', dades, rcmail.set_busy(true, 'loading')); });
    }

    // Després de posposar o de tornar: es refà la llista i es tanca el correu obert
    rcmail.addEventListener('plugin.snooze_mail_done', function () {
        var r = window.parent && parent !== window && parent.rcmail ? parent.rcmail : rcmail;
        if (r.env.action === 'show' || rcmail.env.action === 'show') { r.list_mailbox(r.env.mailbox); return; }
        if (r.message_list) { r.show_contentframe(false); r.list_mailbox(r.env.mailbox, r.env.current_page); }
    });

    rcmail.addEventListener('init', function () {
        var pot = function () { return rcmail.env.mailbox !== rcmail.env.snooze_mail.folder && rcmail.env.mailbox !== rcmail.env.drafts_mailbox && rcmail.env.snooze_mail.skip.indexOf(rcmail.env.mailbox) < 0; };
        if (!rcmail.env.snooze_mail) return;
        rcmail.register_command('plugin.snooze_mail', posposa, !!rcmail.env.uid && pot());
        if (rcmail.message_list) rcmail.message_list.addEventListener('select', function (l) { rcmail.enable_command('plugin.snooze_mail', l.get_selection().length > 0 && pot()); });
        $('#sn-line').on('click', 'button', function () {
            var u = { _uid: rcmail.env.uid, _mbox: rcmail.env.mailbox };
            if ($(this).data('que') === 'torna') rcmail.http_post('plugin.snooze_mail.torna', u, rcmail.set_busy(true, 'loading'));
            else tria(function (d) { u._quan = Math.floor(d.getTime() / 1000); rcmail.http_post('plugin.snooze_mail', u, rcmail.set_busy(true, 'loading')); });
        });
    });
})();
