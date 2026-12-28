/* sender_check v1.0 — once the message is open, asks how many times this sender wrote before. GPL-3.0-or-later */
(function () {
    if (!window.rcmail) return;
    rcmail.addEventListener('plugin.sender_check', function (r) {
        var x = document.getElementById('sc-historial');
        if (!x || r.rebuts === null || String(r.uid) !== String(rcmail.env.uid)) return;
        var t = function (k, n) { return rcmail.get_label(k, 'sender_check').replace('$n', n); };
        if (!r.rebuts && !r.enviats) { x.className += ' sc-avis'; x.textContent = t('primer', 0); }
        else if (!r.rebuts) x.textContent = t('primeraqui', r.enviats);
        else x.textContent = (r.rebuts === 1 ? t('conegut1', 1) : t('conegut', r.rebuts)) + (r.enviats ? t('heuescrit', r.enviats) : '');
        x.hidden = false;
    });
    rcmail.addEventListener('init', function () {
        if (rcmail.env.uid && document.getElementById('sc-historial')) rcmail.http_post('plugin.sender_check', { _uid: rcmail.env.uid, _mbox: rcmail.env.mailbox });
    });
})();
