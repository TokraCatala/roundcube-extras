<?php

/**
 * sender_check v1.0 — a line on top of every message: is the sender verified, is it the first time they write to you,
 * which of your addresses they used and, in Junk, why it is there
 *
 * It checks nothing by itself: it reads what your own mail server wrote when the message came in. It connects to nowhere and stores nothing.
 * See config.inc.php.dist: until you say which header can be trusted, it only tells if it is the first time.
 *
 * License: GPL-3.0-or-later
 */
class sender_check extends rcube_plugin
{
    public $task = 'mail';

    /** @var rcmail */
    private $rc;

    /** Regla de l'antispam => motiu. L'ordre és el d'importància: se'n diuen tres com a màxim. */
    private const MOTIUS = [
        '/^DMARC_(REJECT|QUARANTINE|REJ|QUAR|FAIL_REJECT|FAIL_QUARANTINE)$/' => 'm_domini',
        '/^SH_ZRD_/' => 'm_estrenat',
        '/^RCVD_IN_SH_AUTHBL|^SH_AUTHBL/' => 'm_robat',
        '/PHISH/' => 'm_phishing',
        '/^BAYES_(80|95|99|999)$/' => 'm_bayes',
        '/^(URIBL_(?!.*(BLOCKED|WHITE|ZERO))|SH_DBL)/' => 'm_enllac',
        '/^RCVD_IN_(?!.*(WHITE|DNSWL|MSPIKE_(H|WL)|VALIDITY_(SAFE|CERTIFIED)|BLOCKED|IADB|ZEN_BLOCKED))/' => 'm_llista',
        '/^(SPF_FAIL|SPF_SOFTFAIL|DKIM_INVALID|DKIM_ADSP_ALL)$/' => 'm_firma',
        '/^FREEMAIL_FORGED_REPLYTO$|^FORGED_/' => 'm_respostes',
        '/^(BITCOIN|PDS_BTC|.*_BTC|.*BITCOIN)/' => 'm_cripto',
        '/^(LOTS_OF_MONEY|ADVANCE_FEE|MONEY_|.*LOTTERY|MILLION_)/' => 'm_diners',
        '/(_NTLD|_TLD)($|_)/' => 'm_tld',
        '/^HTML_IMAGE_ONLY|^HTML_IMAGE_RATIO/' => 'm_imatge',
        '/^SUBJ_ALL_CAPS$/' => 'm_majuscules',
        '/^(RDNS_NONE|HELO_|RCVD_HELO)/' => 'm_servidor',
    ];

    private const DEFECTE = ['sender_check_source' => '', 'sender_check_authserv_id' => '', 'sender_check_hosts' => ['localhost', '127.0.0.1', '::1'],
        'sender_check_original_to' => false, 'sender_check_rules' => [], 'sender_check_impersonation' => ''];

    private function conf($k)
    {
        return $this->rc->config->get($k, self::DEFECTE[$k]);
    }

    public function init()
    {
        $this->rc = rcmail::get_instance();
        $this->load_config();
        $this->register_action('plugin.sender_check', [$this, 'action_historial']);

        if (in_array($this->rc->action, ['show', 'preview'])) {
            $this->add_hook('storage_init', [$this, 'storage_init']);
            $this->add_hook('message_objects', [$this, 'message_objects']);
            $this->add_texts('localization/', ['primer', 'primeraqui', 'conegut1', 'conegut', 'heuescrit']);
            $this->include_stylesheet('sender_check.css');
            $this->include_script('sender_check.js');
        }
    }

    public function storage_init($p)
    {
        $p['fetch_headers'] = trim(($p['fetch_headers'] ?? '') . ' X-SPAM-STATUS AUTHENTICATION-RESULTS X-ORIGINAL-TO LIST-UNSUBSCRIBE');
        return $p;
    }

    /** El compte obert és d'un servidor teu? Amb identity_switch pot ser un altre: allà les capçaleres no són de fiar. */
    private function local()
    {
        return in_array(strtolower($_SESSION['storage_host'] ?? ''), array_map('strtolower', (array) $this->conf('sender_check_hosts')), true);
    }

    /** El primer valor d'una capçalera: el que hi posa el servidor va sempre davant del que pugui portar el correu. */
    private static function primera($headers, $nom)
    {
        $v = $headers->others[strtolower($nom)] ?? '';
        return trim(preg_replace('/\s+/', ' ', is_array($v) ? (string) reset($v) : (string) $v));
    }

    /**
     * Authentication-Results (RFC 8601). Només val la primera, i només si porta el nom del nostre servidor.
     * @return bool|null null si no en diu res
     */
    private static function authres($v, $servidor, $domini)
    {
        do {
            $v = preg_replace('/\((?:[^()\\\\]|\\\\.)*\)/', ' ', $v, -1, $n);      // un comentari pot portar un punt i coma
        } while ($n);
        $P = explode(';', (string) $v);
        if ($servidor === '' || $domini === '' || strtolower((string) strtok(trim(array_shift($P)), " \t")) !== strtolower($servidor)) {
            return null;
        }
        $be = null;
        foreach ($P as $p) {
            $p = trim($p);
            if (preg_match('/^dmarc\s*=\s*(pass|fail)\b/i', $p, $m)) {
                return strtolower($m[1]) === 'pass';
            }
            if (preg_match('/^dkim\s*=\s*pass\b/i', $p) && preg_match('/\bheader\.(?:d\s*=\s*|i\s*=\s*[^@\s]*@)([a-z0-9.-]+)/i', $p, $m)
                && ($domini === strtolower($m[1]) || substr($domini, -strlen($m[1]) - 1) === '.' . strtolower($m[1]))) {
                $be = true;
            } elseif (preg_match('/^(dkim|spf|dmarc)\s*=/i', $p)) {
                $be = $be ?? false;
            }
        }
        return $be;
    }

    private static function adreca($text)
    {
        $L = rcube_mime::decode_address_list($text, 1, true);
        $a = strtolower(trim((string) (reset($L)['mailto'] ?? '')));
        return preg_match('/^[^\s"\\\\<>(){}%*\x00-\x20\x7f-\xff]{1,64}@[a-z0-9.-]{3,190}$/', $a) ? $a : '';
    }

    private function meves()
    {
        $A = [strtolower((string) $this->rc->get_user_name())];
        foreach ((array) $this->rc->user->list_emails() as $i) {
            $A[] = strtolower((string) ($i['email'] ?? ''));
        }
        return $A;
    }

    private function es_carpeta($nom, $carpeta)
    {
        $c = (string) $this->rc->config->get($nom . '_mbox');
        return $c !== '' && $c === $carpeta;
    }

    public function message_objects($args)
    {
        $m = $args['message'] ?? null;
        if (!$m || empty($m->headers)) {
            return $args;
        }
        $carpeta = (string) ($m->folder ?? '');
        $de = self::adreca((string) $m->headers->from);
        if ($de === '' || in_array($de, $this->meves(), true) || $this->es_carpeta('sent', $carpeta) || $this->es_carpeta('drafts', $carpeta)
            || $this->es_carpeta('scheduled', $carpeta)) {
            return $args;
        }

        $local = $this->local();
        $spam = $this->es_carpeta('junk', $carpeta);
        $font = $local ? (string) $this->conf('sender_check_source') : '';
        $estat = $font === 'spamassassin' ? self::primera($m->headers, 'x-spam-status') : '';
        $proves = preg_match('/\btests=([A-Z0-9_, ]*)/', $estat, $r) ? preg_split('/[\s,]+/', $r[1], -1, PREG_SPLIT_NO_EMPTY) : [];
        $punts = preg_match('/\bscore=(-?[\d.]+) required=([\d.]+)/', $estat, $r) ? [(float) $r[1], (float) $r[2]] : null;
        $T = [];

        // 1. Verificat? Ho diu la firma del domini del remitent (DKIM o DMARC), no el nom que hi surt
        $marca = (string) $this->conf('sender_check_impersonation');
        $fals = $marca !== '' ? array_values((array) preg_filter($marca, '$1', $proves)) : [];
        $bo = $font === 'authres' ? self::authres(self::primera($m->headers, 'authentication-results'), (string) $this->conf('sender_check_authserv_id'), substr(strrchr($de, '@'), 1))
            : ($proves ? (bool) array_intersect(['DMARC_PASS', 'DKIM_VALID_AU'], $proves) && !preg_grep('/^DMARC_(REJECT|QUARANTINE|REJ|QUAR|FAIL)/', $proves) : null);
        if ($fals) {
            $T[] = $this->xip('mal', $this->gettext(['name' => 'fals', 'vars' => ['qui' => self::marca($fals[0])]]));
        } elseif ($bo) {
            $T[] = $this->xip('ok', $this->gettext('verificat'), $this->gettext(['name' => 'verificat_ajuda', 'vars' => ['domini' => substr(strrchr($de, '@'), 1)]]));
        } elseif ($bo === false) {
            $T[] = $this->xip('avis', $this->gettext('noverificat'), $this->gettext('noverificat_ajuda'));
        }

        // 2. Primer cop o conegut: es demana a part, quan el correu ja és obert
        $T[] = html::span(['class' => 'sc-xip', 'id' => 'sc-historial', 'hidden' => true], '');

        // 3. A quina de les teves adreces
        $a = $local && $this->conf('sender_check_original_to') ? self::adreca(self::primera($m->headers, 'x-original-to')) : '';
        if ($a !== '' && !in_array($a, $this->meves(), true)) {
            $T[] = $this->xip('', $this->gettext(['name' => 'adreca', 'vars' => ['adreca' => $a]]), $this->gettext('adreca_ajuda'));
        }

        // 4. Per què és a Spam
        if ($spam && $estat !== '') {      // si no se sap per què hi és, no es diu
            $L = [];
            foreach ((array) $this->conf('sender_check_rules') + self::MOTIUS as $p => $k) {
                if (count($L) < 3 && preg_grep($p, $proves)) {
                    $L[] = isset(array_flip(self::MOTIUS)[$k]) ? $this->gettext($k) : (string) $k;
                }
            }
            if ($punts && $punts[0] >= $punts[1]) {
                $t = $this->gettext(['name' => 'spam_punts', 'vars' => ['punts' => $this->num($punts[0]), 'calen' => $this->num($punts[1])]]);
            } elseif ($fals) {
                $t = $this->gettext('spam_fals');
            } else {
                $t = $this->gettext('spam_teu');
                $L = [];
            }
            $T[] = html::span(['class' => 'sc-text'], rcube::Q(trim($t . ' ' . ($L ? implode(' ', $L) : ''))));
        } elseif (!$spam && $bo && ($u = $this->baixa($m->headers))) {
            $T[] = html::a(['class' => 'sc-xip', 'href' => $u, 'target' => '_blank', 'rel' => 'noopener noreferrer nofollow', 'title' => $this->gettext('baixa_ajuda')], rcube::Q($this->gettext('baixa')));
        }

        array_unshift($args['content'], html::div(['id' => 'sc-line', 'class' => 'sc-line', 'role' => 'note', 'aria-label' => $this->gettext('titol')], implode('', $T)));
        return $args;
    }

    /** L'enllaç per donar-se de baixa d'un butlletí, només per https */
    private function baixa($headers)
    {
        if (preg_match_all('/<\s*(https:\/\/[^<>\s"\']{5,1900})\s*>/i', self::primera($headers, 'list-unsubscribe'), $r)) {
            foreach ($r[1] as $u) {
                if (filter_var($u, FILTER_VALIDATE_URL) && parse_url($u, PHP_URL_USER) === null) {
                    return $u;
                }
            }
        }
        return '';
    }

    /** ENDESA → Endesa; BBVA es queda igual */
    private static function marca($c)
    {
        return strlen($c) <= 4 ? $c : ucfirst(strtolower(str_replace('_', ' ', $c)));
    }

    private function num($n)
    {
        return str_replace('.', $this->gettext('coma'), (string) round($n, 1));
    }

    private function xip($nivell, $text, $ajuda = '')
    {
        return html::span(['class' => 'sc-xip' . ($nivell ? ' sc-' . $nivell : ''), 'title' => $ajuda ?: null], rcube::Q($text));
    }

    /** Quants cops t'ha escrit abans i quants li has escrit tu. Només compta: no torna cap correu. */
    public function action_historial()
    {
        $uid = rcube_utils::get_input_string('_uid', rcube_utils::INPUT_POST);
        $mbox = rcube_utils::get_input_string('_mbox', rcube_utils::INPUT_POST, true);
        $s = $this->rc->get_storage();
        $h = preg_match('/^\d+$/', $uid) && $mbox !== '' ? $s->get_message_headers($uid, $mbox) : null;
        $de = $h ? self::adreca((string) $h->from) : '';
        $r = ['uid' => $uid, 'mbox' => $mbox, 'rebuts' => null, 'enviats' => 0];

        if ($de !== '') {
            $r['rebuts'] = 0;
            $no = array_filter(array_map(fn ($c) => (string) $this->rc->config->get($c . '_mbox'), ['drafts', 'scheduled']));
            $enviats = (string) $this->rc->config->get('sent_mbox');
            $brossa = (string) $this->rc->config->get('junk_mbox');
            $fi = microtime(true) + 3;
            foreach (array_slice($s->list_folders_subscribed('', '*', 'mail'), 0, 60) as $c) {
                if (in_array($c, $no, true) || microtime(true) > $fi) {
                    continue;
                }
                if ($c === $enviats) {
                    $r['enviats'] += $this->compta($s, $c, 'OR HEADER TO "' . $de . '" HEADER CC "' . $de . '"');
                } elseif ($c !== $brossa || $c === $mbox) {
                    $r['rebuts'] += $this->compta($s, $c, 'HEADER FROM "' . $de . '"');
                }
            }
            $r['rebuts'] = max(0, $r['rebuts'] - 1);      // aquest mateix no compta
        }

        $this->rc->output->command('plugin.sender_check', $r);
        $this->rc->output->send();
    }

    private function compta($s, $carpeta, $que)
    {
        $x = $s->search_once($carpeta, 'UNDELETED ' . $que);
        return is_object($x) && !$x->is_error() ? $x->count() : 0;
    }
}
