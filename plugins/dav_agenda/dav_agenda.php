<?php

/**
 * dav_agenda v1.0 — your CalDAV calendar inside the webmail, and the contacts of your CardDAV server in Roundcube's own address book
 *
 * The webmail never talks to the calendar server and does not have its password. Here only the database is read and written: the tables
 * dav_agenda_NAME_* are filled by sync.py, on the server. To save an event it is queued, the door is knocked (/run/dav-agenda-NAME.sock)
 * and the answer comes in less than a second, even if the calendar server is off.
 *
 * Which user has which calendar is in the table dav_agenda_accounts, written by the command dav-agenda. Names and comments are in Catalan.
 *
 * License: GPL-3.0-or-later
 */
class dav_agenda extends rcube_plugin
{
    public $task = '?(?!login|logout).*';

    public const TASCA = 'calendari';
    private const ERRORS = ['end_before_start', 'special_rule', 'gone', 'read_only', 'no_calendar', 'not_there', 'no_event', 'bad_data'];
    private const MAX_ICS = 1048576;

    /** @var rcmail */
    private $rc;
    /** @var rcube_db */
    private $db;
    /** @var array de qui és: name i zone */
    private $compte;

    public function init()
    {
        $this->rc = rcmail::get_instance();
        $this->load_config();
        // Cada usuari del webmail veu el seu calendari, i qui no en té cap no veu res
        if (!$this->rc->user || !$this->rc->user->ID || !($this->compte = $this->files('SELECT name, zone FROM dav_agenda_accounts WHERE user_id = ?', $this->rc->user->ID)[0] ?? null)
            || !preg_match('/^[a-z0-9]{1,20}$/', $this->compte['name'])) {
            return;
        }
        $this->register_action('plugin.dav_agenda.afegeix', [$this, 'afegeix']);      // abans de register_task: aquesta és del correu
        $this->register_task(self::TASCA);
        $this->register_action('index', [$this, 'pagina']);
        $this->register_action('dades', [$this, 'dades']);
        $this->register_action('mira', [$this, 'mira']);
        $this->register_action('desa', [$this, 'desa']);
        $this->register_action('decideix', [$this, 'decideix']);
        $this->add_hook('startup', [$this, 'startup']);
        if ($this->rc->task === 'mail' && in_array($this->rc->action, ['show', 'preview'], true)) {
            $this->add_hook('message_objects', [$this, 'message_objects']);
        }
    }

    public function startup($args)
    {
        if ($this->rc->output->type === 'html' && !$this->rc->output->framed) {
            $this->add_texts('localization/');
            $this->include_stylesheet('dav_agenda.css');
            $this->add_button(['command' => self::TASCA, 'class' => 'da-task', 'classsel' => 'da-task selected', 'innerclass' => 'inner', 'label' => 'dav_agenda.calendari', 'type' => 'link'], 'taskbar');
        }
        return $args;
    }

    private function bd()
    {
        return $this->db ?: $this->db = $this->rc->get_dbh();
    }

    /** Les taules són les del compte de qui mira */
    private function sql($q)
    {
        return str_replace('@@', 'dav_agenda_' . ($this->compte['name'] ?? '') . '_', $q);
    }

    private function files($q, ...$v)
    {
        $L = [];
        $r = $this->bd()->query($this->sql($q), ...$v);
        while ($r && ($f = $this->bd()->fetch_assoc($r))) {
            $L[] = $f;
        }
        return $L;
    }

    private function zona()
    {
        try {
            return new DateTimeZone($this->compte['zone']);
        } catch (Exception $e) {
            return new DateTimeZone('UTC');
        }
    }

    private function hora($s)
    {
        return (new DateTime('@' . (int) $s))->setTimezone($this->zona())->format('H:i');
    }

    public function pagina()
    {
        $this->add_texts('localization/', true);
        $this->include_script('dav_agenda.js');
        $this->rc->output->set_pagetitle($this->gettext('calendari'));
        $this->rc->output->set_env('dav_agenda', ['zona' => $this->zona()->getName(), 'dilluns' => ((int) $this->rc->config->get('dav_agenda_first_day', 1) % 7 + 7) % 7]);
        $this->rc->output->send('dav_agenda.calendari');
    }

    private function dia($k)
    {
        $d = rcube_utils::get_input_string($k, rcube_utils::INPUT_GPC);
        return preg_match('/^(\d{4})-(\d\d)-(\d\d)$/', $d, $m) && checkdate((int) $m[2], (int) $m[3], (int) $m[1]) ? $d : null;
    }

    /** Les cites entre dos dies, els calendaris i com va amb el servidor */
    public function dades()
    {
        $de = $this->dia('_de');
        $fins = $this->dia('_fins');
        if (!$de || !$fins || $fins < $de || strtotime($fins) - strtotime($de) > 430 * 86400) {
            $this->rc->output->show_message('internalerror', 'error');
            $this->rc->output->send();
        }
        $C = [];
        foreach ($this->files('SELECT id, nom, color, escriu, visible FROM @@calendaris ORDER BY id') as $c) {
            $C[] = ['id' => (int) $c['id'], 'nom' => $c['nom'], 'color' => preg_match('/^#[0-9a-f]{6}$/', $c['color']) ? $c['color'] : '#2f6fd6', 'escriu' => (bool) $c['escriu'], 'visible' => (bool) $c['visible']];
        }
        $L = [];
        foreach ($this->files("SELECT d.objecte, d.ini, d.fi, d.tot, d.d0, d.d1, d.marca, d.rep, COALESCE(d.fitxa, o.fitxa) AS fitxa, o.calendari, o.estat FROM @@dies d JOIN @@objectes o ON o.id = d.objecte JOIN @@calendaris c ON c.id = o.calendari
            WHERE c.visible = 1 AND o.estat <> 'deleted' AND d.d1 >= ? AND d.d0 <= ? ORDER BY d.d0, d.tot DESC, d.ini, d.id LIMIT 4000", $de, $fins) as $r) {
            $f = json_decode((string) $r['fitxa'], true) ?: [];
            $L[] = ['o' => (int) $r['objecte'], 'c' => (int) $r['calendari'], 'm' => $r['marca'], 'r' => (int) $r['rep'], 't' => (int) $r['tot'], 'd0' => $r['d0'], 'd1' => $r['d1'], 'h0' => $r['tot'] ? '' : $this->hora($r['ini']), 'h1' => $r['tot'] ? '' : $this->hora($r['fi']),
                'n' => (string) ($f['titol'] ?? ''), 'l' => (string) ($f['lloc'] ?? ''), 'a' => ($f['estat'] ?? '') === 'CANCELLED' ? 1 : 0, 'p' => $r['estat'] === 'clean' ? 0 : 1];
        }
        $K = [];
        foreach ($this->files("SELECT k, v FROM @@dades WHERE k IN ('estat', 'retingut_cal', 'retingut_con', 'esborra_cal', 'esborra_con')") as $r) {
            $K[$r['k']] = json_decode((string) $r['v'], true) ?: null;
        }
        $e = $K['estat'] ?? [];
        $P = [];      // coses per decidir
        if (!empty($K['retingut_cal']['n']) && empty($K['esborra_cal'])) {
            $P[] = ['que' => 'cal', 'n' => (int) $K['retingut_cal']['n'], 'nom' => (string) $K['retingut_cal']['nom']];
        }
        if (!empty($K['retingut_con']['n']) && empty($K['esborra_con'])) {
            $P[] = ['que' => ($K['retingut_con']['on'] ?? '') === 'server' ? 'con' : 'con_aqui', 'n' => (int) $K['retingut_con']['n'], 'nom' => ''];
        }
        $this->rc->output->command('plugin.da_dades', ['de' => $de, 'fins' => $fins, 'cites' => $L, 'calendaris' => $C, 'ara' => time(), 'decideix' => $P,
            'estat' => ['que' => (string) ($e['que'] ?? ''), 'be' => (int) ($e['be'] ?? 0), 'hora' => (int) ($e['hora'] ?? 0), 'pujar' => (int) ($this->files("SELECT COUNT(*) AS n FROM @@objectes WHERE estat <> 'clean'")[0]['n'] ?? 0)]]);
        $this->rc->output->send();
    }

    /** Han desaparegut moltes coses de cop: es tornen a posar, o s'esborren als dos llocs */
    public function decideix()
    {
        $que = rcube_utils::get_input_string('_que', rcube_utils::INPUT_POST);
        $si = rcube_utils::get_input_string('_si', rcube_utils::INPUT_POST) === '1';
        $r = $this->files("SELECT v FROM @@dades WHERE k = 'retingut_cal'");
        $id = $r ? (int) (json_decode((string) $r[0]['v'], true)['id'] ?? 0) : 0;
        if ($_SERVER['REQUEST_METHOD'] === 'POST' && in_array($que, ['cal', 'con', 'con_aqui'], true) && ($que !== 'cal' || $id)) {
            $this->bd()->query($this->sql('REPLACE INTO @@dades (k, v) VALUES (?, ?)'), $que === 'cal' ? 'esborra_cal' : 'esborra_con', json_encode($que === 'cal' ? ($si ? $id : -$id) : ($si ? 'si' : 'no')));
            $this->truca();
        }
        $this->add_texts('localization/');
        $this->rc->output->show_message($this->gettext($si ? 'decidit_si' : 'decidit_no'), 'confirmation');
        $this->rc->output->command('plugin.da_refes', []);
        $this->rc->output->send();
    }

    /** Tot el que diu una cita */
    public function mira()
    {
        $id = (int) rcube_utils::get_input_string('_id', rcube_utils::INPUT_GPC);
        $marca = rcube_utils::get_input_string('_marca', rcube_utils::INPUT_GPC);
        $r = $this->files("SELECT o.id, o.calendari, o.fitxa AS tota, d.fitxa, d.ini, d.fi, d.tot, d.d0, d.d1, d.marca, d.rep, c.nom, c.color, c.escriu FROM @@objectes o JOIN @@dies d ON d.objecte = o.id JOIN @@calendaris c ON c.id = o.calendari
            WHERE o.id = ? AND d.marca = ? AND o.estat <> 'deleted' LIMIT 1", $id, $marca);
        if (!$r) {
            $this->add_texts('localization/');
            $this->rc->output->show_message($this->gettext('jano'), 'warning');
            $this->rc->output->command('plugin.da_refes', []);
            $this->rc->output->send();
        }
        $r = $r[0];
        $tota = json_decode((string) $r['tota'], true) ?: [];
        $f = json_decode((string) $r['fitxa'], true) ?: $tota;
        $this->rc->output->command('plugin.da_cita', ['id' => (int) $r['id'], 'marca' => $r['marca'], 'rep' => (int) $r['rep'], 'calendari' => (int) $r['calendari'], 'nom_cal' => $r['nom'], 'color' => $r['color'], 'escriu' => (bool) $r['escriu'],
            'tot' => (int) $r['tot'], 'd0' => $r['d0'], 'd1' => $r['d1'], 'h0' => $r['tot'] ? '' : $this->hora($r['ini']), 'h1' => $r['tot'] ? '' : $this->hora($r['fi']), 'regla' => $tota['regla'] ?? null] + array_intersect_key($f, array_flip(['titol', 'lloc', 'notes', 'web', 'avis', 'estat', 'organitza', 'hi_van'])));
        $this->rc->output->send();
    }

    /** Qui vigila la porta engega la feina. No s'hi diu res: ja és a la base de dades */
    private function truca()
    {
        $s = @stream_socket_client('unix:///run/dav-agenda-' . $this->compte['name'] . '.sock', $e, $t, 2);
        if ($s) {
            fclose($s);
        }
    }

    /** Apunta una feina a la cua, truca a la porta i espera que estigui feta: [bé, text de l'error] */
    private function encua(array $x)
    {
        $j = json_encode($x, JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE);
        if ($j === false || !$this->bd()->query($this->sql('INSERT INTO @@cua (dades, quan) VALUES (?, ?)'), $j, time()) || !($id = $this->bd()->insert_id($this->sql('@@cua')))) {
            return [false, $this->gettext('nodesat')];
        }
        $this->truca();
        for ($i = 0; $i < 100; $i++) {
            usleep(100000);
            $r = $this->files('SELECT fet, error FROM @@cua WHERE id = ?', $id);
            if ($r && $r[0]['fet']) {
                return [(int) $r[0]['fet'] === 1, $r[0]['fet'] == 1 ? '' : $this->gettext(in_array($r[0]['error'], self::ERRORS, true) ? 'e_' . $r[0]['error'] : 'nodesat')];
            }
        }
        // Ningú no ha contestat: es treu de la cua, perquè no es faci d'aquí a una estona sense que ningú ho esperi
        $this->bd()->query($this->sql('DELETE FROM @@cua WHERE id = ? AND fet = 0'), $id);
        return [false, $this->gettext('nodesat')];
    }

    /** Crear, canviar, esborrar, o ensenyar i amagar un calendari */
    public function desa()
    {
        $this->add_texts('localization/');
        $x = json_decode(rcube_utils::get_input_string('_dades', rcube_utils::INPUT_POST, true), true);
        if ($_SERVER['REQUEST_METHOD'] !== 'POST' || !is_array($x) || !in_array($x['op'] ?? '', ['crea', 'canvia', 'esborra', 'mostra'], true)) {
            $this->rc->output->show_message('internalerror', 'error');
            $this->rc->output->send();
        }
        if (isset($x['titol']) && trim((string) $x['titol']) === '') {
            $x['titol'] = $this->gettext('sensetitol');
        }
        $x = array_intersect_key($x, array_flip(['op', 'id', 'marca', 'abast', 'calendari', 'titol', 'lloc', 'notes', 'tot', 'd0', 'd1', 'h0', 'h1', 'avis', 'regla', 'si']));
        [$be, $text] = $this->encua($x);
        if ($be && $x['op'] !== 'mostra') {
            $this->rc->output->show_message($this->gettext($x['op'] === 'esborra' ? 'esborrada' : 'desada'), 'confirmation');
        } elseif (!$be) {
            $this->rc->output->show_message($text ?: $this->gettext('nodesat'), 'error', null, true, 9000);
        }
        $this->rc->output->command('plugin.da_fet', ['be' => $be, 'op' => $x['op']]);
        $this->rc->output->send();
    }

    // --- Una cita que arriba per correu ---------------------------------------------------------------------------------

    private static function es_ics($p)
    {
        return in_array(strtolower((string) $p->mimetype), ['text/calendar', 'application/ics', 'text/x-vcalendar'], true) || preg_match('/\.ics$/i', (string) $p->filename);
    }

    /** El just per dir de què va: títol, quan és i si és una anul·lació. Qui l'entén de debò és sync.py */
    private function resum($t)
    {
        $t = preg_replace('/\r?\n[ \t]/', '', $t);
        if (!preg_match('/^BEGIN:VEVENT\r?$(.*?)^END:VEVENT/ms', $t, $m)) {
            return null;
        }
        $v = preg_replace('/^BEGIN:VALARM.*?^END:VALARM/ms', '', $m[1]);
        $camp = function ($k) use ($v) {
            return preg_match('/^' . $k . '((?:;(?:[^":;\r\n]|"[^"\r\n]*")*)*):([^\r\n]*)/mi', $v, $x) ? [$x[1], $x[2]] : ['', ''];
        };
        [$p, $d] = $camp('DTSTART');
        $quan = '';
        if (preg_match('/^(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)(Z?))?$/', trim($d), $x) && checkdate((int) $x[2], (int) $x[3], (int) $x[1])) {
            $z = $this->zona();
            if (!empty($x[7])) {
                $z = new DateTimeZone('UTC');
            } elseif (preg_match('/TZID="?([^";]+)/i', $p, $y)) {
                try {
                    $z = new DateTimeZone($y[1]);
                } catch (Exception $e) {
                    $z = $this->zona();       // noms de l'Outlook («Romance Standard Time»): gairebé sempre és l'hora d'aquí
                }
            }
            $dt = (new DateTime(sprintf('%s-%s-%s %s:%s', $x[1], $x[2], $x[3], $x[4] ?? '00', $x[5] ?? '00'), isset($x[4]) ? $z : $this->zona()))->setTimezone($this->zona());
            $abans = date_default_timezone_get();      // Roundcube 1.6 prints it in the time zone of PHP, and 1.7 in that of the date
            date_default_timezone_set($this->zona()->getName());
            $quan = $this->rc->format_date($dt, isset($x[4]) ? 'l j F Y, H:i' : 'l j F Y', false);
            date_default_timezone_set($abans);
        }
        $titol = trim(preg_replace(['/\\\\n/i', '/\\\\([,;\\\\])/'], [' ', '$1'], $camp('SUMMARY')[1]));
        return ['titol' => mb_substr($titol, 0, 200) ?: $this->gettext('sensetitol'), 'quan' => $quan, 'n' => preg_match_all('/^BEGIN:VEVENT/m', $t), 'anulla' => (bool) preg_match('/^METHOD:\s*CANCEL/mi', $t)];
    }

    public function message_objects($args)
    {
        $m = $args['message'] ?? null;
        if (!$m || empty($m->uid)) {
            return $args;
        }
        foreach ((array) $m->mime_parts as $id => $p) {
            if (!self::es_ics($p) || (int) $p->size > self::MAX_ICS) {
                continue;
            }
            $this->add_texts('localization/', true);
            $r = $this->resum((string) $m->get_part_body($id, true, self::MAX_ICS));
            if (!$r) {
                continue;
            }
            $this->include_stylesheet('dav_agenda.css');
            $this->include_script('dav_agenda.js');
            $q = $r['anulla'] ? 'anullada' : ($r['n'] > 1 ? 'duescites' : 'portacita');
            array_unshift($args['content'], html::div(['id' => 'da-convit', 'class' => 'da-convit', 'role' => 'note'],
                html::span('da-c-text', html::tag('b', [], rcube::Q($this->gettext($q))) . ' ' . rcube::Q($r['titol']) . ($r['quan'] ? html::span('da-c-quan', rcube::Q($r['quan'])) : ''))
                . html::tag('button', ['type' => 'button', 'class' => 'btn btn-secondary btn-sm', 'data-part' => $id], rcube::Q($this->gettext($r['anulla'] ? 'treula' : 'afegeixla')))));
            break;
        }
        return $args;
    }

    public function afegeix()
    {
        $this->add_texts('localization/');
        $uid = rcube_utils::get_input_string('_uid', rcube_utils::INPUT_POST);
        $mbox = rcube_utils::get_input_string('_mbox', rcube_utils::INPUT_POST, true);
        $part = rcube_utils::get_input_string('_part', rcube_utils::INPUT_POST);
        $m = $uid !== '' && $mbox !== '' && preg_match('/^[\w.]{1,40}$/', $part) ? new rcube_message($uid, $mbox) : null;
        $p = $m && $m->headers ? ($m->mime_parts[$part] ?? null) : null;
        $t = $p && self::es_ics($p) && (int) $p->size <= self::MAX_ICS ? (string) $m->get_part_body($part, true, self::MAX_ICS) : '';
        if (strpos($t, 'BEGIN:VCALENDAR') === false) {
            $this->rc->output->show_message($this->gettext('nocita'), 'error');
            $this->rc->output->send();
        }
        [$be, $text] = $this->encua(['op' => 'importa', 'ics' => $t]);
        $anulla = (bool) preg_match('/^METHOD:\s*CANCEL/mi', $t);
        $this->rc->output->show_message($be ? $this->gettext($anulla ? 'treta' : 'afegida') : ($text ?: $this->gettext('nodesat')), $be ? 'confirmation' : 'error');
        $this->rc->output->command('plugin.da_afegida', ['be' => $be, 'text' => $this->gettext($anulla ? 'treta' : 'afegida')]);
        $this->rc->output->send();
    }
}
