<?php

/**
 * snooze_mail v1.0 — snooze a message: it leaves the inbox and comes back, as new, on the day you choose
 *
 * The message goes to a folder and keeps the day it must come back in its IMAP arrival date (not inside: text and headers stay identical).
 * Dovecot does not accept dates in the future, so ten years are taken off (DESFAS). No database is needed, and if the plugin is removed the
 * messages are still in the folder and can be moved by hand.
 *
 * Who brings them back: the webmail itself while it is open, or snooze-return on the server, which does it even if nobody has it open.
 *
 * License: GPL-3.0-or-later
 */
class snooze_mail extends rcube_plugin
{
    public $task = 'mail';

    /** Deu anys, en segons. El mateix número és a snooze-return */
    public const DESFAS = 315360000;
    private const MAX_DIES = 400;

    /** @var rcmail */
    private $rc;
    /** @var string la carpeta on esperen */
    private $carpeta;

    public function init()
    {
        $this->rc = rcmail::get_instance();
        $this->load_config();
        $H = (array) $this->rc->config->get('snooze_mail_hosts', []);
        if (($H && !in_array(strtolower($_SESSION['storage_host'] ?? ''), array_map('strtolower', $H), true)) || !$this->rc->user || !$this->rc->user->ID) {
            return;
        }
        $this->carpeta = (string) $this->rc->config->get('snooze_mail_folder', 'Snoozed');
        rcube_storage::$folder_types[] = 'snoozed';
        $this->rc->config->set('snoozed_mbox', $this->carpeta);
        $this->add_hook('refresh', [$this, 'toca']);
        if ($this->rc->action === '') {
            $this->add_hook('startup', [$this, 'toca']);
        }
        $this->register_action('plugin.snooze_mail', [$this, 'posposa']);
        $this->register_action('plugin.snooze_mail.torna', [$this, 'torna']);
        $this->add_hook('render_mailboxlist', [$this, 'render_mailboxlist']);

        if (in_array($this->rc->action, ['', 'show', 'preview'])) {
            $this->add_hook('message_objects', [$this, 'message_objects']);
            $this->add_texts('localization/', true);
            $this->include_stylesheet('snooze_mail.css');
            $this->include_script('snooze_mail.js');
            $this->rc->output->set_env('snooze_mail', ['folder' => $this->carpeta, 'skip' => array_values((array) $this->rc->config->get('snooze_mail_skip', []))]);
            $this->add_button(['type' => 'link', 'label' => 'boto', 'command' => 'plugin.snooze_mail', 'class' => 'button sn-button disabled', 'classact' => 'button sn-button',
                'width' => 32, 'height' => 32, 'title' => 'botoajuda', 'domain' => $this->ID, 'innerclass' => 'inner'], 'toolbar');
        }
    }

    /** Icona de rellotge i nom a la llista de carpetes */
    public function render_mailboxlist($p)
    {
        foreach ($p['list'] as $k => $c) {
            if (($c['id'] ?? '') === $this->carpeta) {
                $p['list'][$k]['class'] = 'sn-folder';
            }
        }
        return $p;
    }

    private function quan($ts)
    {
        return $this->rc->format_date($ts, 'D j/n, H:i');
    }

    /** Dins de «Posposats», cada correu diu quan torna */
    public function message_objects($args)
    {
        $m = $args['message'] ?? null;
        if (!$m || ($m->folder ?? '') !== $this->carpeta) {
            return $args;
        }
        $ts = (strtotime((string) ($m->headers->internaldate ?? '')) ?: 0) + self::DESFAS;
        $t = $ts > time() ? $this->gettext(['name' => 'tornara', 'vars' => ['quan' => $this->quan($ts)]]) : $this->gettext('araja');
        if ($ts > time() + self::MAX_DIES * 86400) {
            // S'hi ha mogut a mà, des del mòbil o arrossegant-lo: porta la data de quan va arribar
            $t = $this->gettext('sensedia');
        }
        array_unshift($args['content'], html::div(['id' => 'sn-line', 'class' => 'sn-line', 'role' => 'note'],
            html::span('sn-text', rcube::Q($t))
            . html::tag('button', ['type' => 'button', 'class' => 'btn btn-secondary btn-sm', 'data-que' => 'torna'], rcube::Q($this->gettext('tornaara')))
            . html::tag('button', ['type' => 'button', 'class' => 'btn btn-secondary btn-sm', 'data-que' => 'canvia'], rcube::Q($this->gettext('canviadata')))));
        return $args;
    }

    /**
     * Torna a la safata els que ja toquen. Ho fa el webmail mentre és obert, com a molt cada quatre minuts. Amb snooze-return al servidor no cal,
     * però si passen vint minuts i un correu encara és aquí és que no va: llavors també ho fa el webmail.
     */
    public function toca($args)
    {
        $k = 'snooze_mail_' . md5(($_SESSION['storage_host'] ?? '') . '|' . ($_SESSION['username'] ?? ''));
        $ara = time();
        $marge = $this->rc->config->get('snooze_mail_worker', false) ? 1200 : 0;
        if (($_SESSION[$k] ?? 0) > $ara - 240) {
            return $args;
        }
        $_SESSION[$k] = $ara;
        $s = $this->rc->get_storage();
        if (!$s->is_connected() && !$this->rc->storage_connect() || !$s->folder_exists($this->carpeta)) {
            return $args;
        }
        $oberta = $s->get_folder();
        // La cerca de l'IMAP només entén de dies: se n'agafen de més, i després es mira l'hora de cada un
        $L = $s->search_once($this->carpeta, 'UNDELETED BEFORE ' . gmdate('j-M-Y', $ara - self::DESFAS + 2 * 86400));
        foreach (is_object($L) && !$L->is_error() ? array_slice($L->get(), 0, 50) : [] as $uid) {
            $h = $s->get_message_headers($uid, $this->carpeta);
            $t = $h ? (int) strtotime((string) ($h->internaldate ?? '')) : 0;
            if ($t && $t + self::DESFAS <= $ara - $marge) {
                $this->passa($s, $uid, $this->carpeta, 'INBOX', $ara, false);
            }
        }
        if ($oberta !== null && $oberta !== '') {
            $s->set_folder($oberta);
        }
        return $args;
    }

    private function prepara_carpeta($s)
    {
        if (!$s->folder_exists($this->carpeta) && !$s->create_folder($this->carpeta, true)) {
            return false;
        }
        if (!$s->folder_exists($this->carpeta, true)) {
            $s->subscribe([$this->carpeta]);
        }
        return true;
    }

    /**
     * Copia el correu a una carpeta, idèntic, amb una altra data d'arribada, i només llavors treu l'original.
     */
    private function passa($s, $uid, $de, $a, $ts, $vist)
    {
        $h = $s->get_message_headers($uid, $de);
        if (!$h) {
            return false;
        }
        $f = tempnam($this->rc->config->get('temp_dir', sys_get_temp_dir()), 'tkp');
        $fp = $f ? fopen($f, 'w+') : false;
        if (!$fp) {
            return false;
        }
        $s->set_folder($de);
        $s->get_raw_body($uid, $fp);
        fflush($fp);
        $mida = (int) ftell($fp);
        fclose($fp);
        $be = false;
        // Si no ha arribat sencer, no es toca res
        if ($mida > 0 && (!$h->size || $mida >= $h->size)) {
            $M = [];
            foreach (['ANSWERED', 'FLAGGED', 'FORWARDED'] as $k) {
                if (!empty($h->flags[$k])) {
                    $M[] = $k;
                }
            }
            if ($vist && !empty($h->flags['SEEN'])) {
                $M[] = 'SEEN';
            }
            $be = (bool) $s->save_message($a, $f, '', true, $M, date('d-M-Y H:i:s O', $ts));
        }
        @unlink($f);
        return $be && $s->delete_message($uid, $de);
    }

    public function posposa()
    {
        $this->add_texts('localization/');
        $ts = (int) rcube_utils::get_input_string('_quan', rcube_utils::INPUT_POST);
        $s = $this->rc->get_storage();
        $n = 0;
        $mal = 0;

        if ($ts < time() + 60 || $ts > time() + self::MAX_DIES * 86400) {
            $this->rc->output->show_message($this->gettext('datadolenta'), 'error');
            $this->rc->output->send();
        }
        if (!$this->prepara_carpeta($s)) {
            $this->rc->output->show_message($this->gettext('error'), 'error');
            $this->rc->output->send();
        }
        foreach (rcmail_action::get_uids(null, null, $multi, rcube_utils::INPUT_POST) as $mbox => $uids) {
            if (!is_array($uids) || count($uids) > 200) {
                $this->rc->output->show_message($this->gettext('massa'), 'error');
                $this->rc->output->send();
            }
            foreach ($uids as $uid) {
                $this->passa($s, $uid, (string) $mbox, $this->carpeta, $ts - self::DESFAS, true) ? $n++ : $mal++;
            }
        }
        $this->acaba($n, $mal, $this->gettext(['name' => $n == 1 ? 'posposat1' : 'posposats', 'vars' => ['n' => $n, 'quan' => $this->quan($ts)]]));
    }

    public function torna()
    {
        $this->add_texts('localization/');
        $uid = rcube_utils::get_input_string('_uid', rcube_utils::INPUT_POST);
        $be = preg_match('/^\d+$/', $uid) && $this->passa($this->rc->get_storage(), $uid, $this->carpeta, 'INBOX', time(), false);
        $this->acaba((int) $be, (int) !$be, $this->gettext('tornat'));
    }

    private function acaba($n, $mal, $text)
    {
        if ($mal) {
            $this->rc->output->show_message($this->gettext('error'), 'error');
        } elseif ($n) {
            $this->rc->output->show_message($text, 'confirmation');
        }
        $this->rc->output->command('plugin.snooze_mail_done', ['n' => $n]);
        $this->rc->output->send();
    }
}
