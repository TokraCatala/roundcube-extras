#!/bin/bash
# tk-roundcube-extras — installs, updates and removes the plugins you choose
#
#   sudo ./install.sh                      asks about each one
#   sudo ./install.sh snooze_mail          only that one (or several: sender_check snooze_mail dav_agenda)
#   sudo ./install.sh --all                the three of them
#   sudo ./install.sh --remove [NAME...]   removes them
#   sudo ./install.sh --status             what is installed, and if it works
#
#   --path DIR   where Roundcube is, if it is not found by itself
#   --web USER   the user that runs PHP for the webmail, if the guess is wrong
#   --yes        no questions: takes the answer in capitals
#
# Nothing is left half done: each plugin is tried right after installing it, and if it does not work everything goes back to how it was.
# License: GPL-3.0-or-later
set -u
export LC_ALL=C.UTF-8 PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
umask 022
HERE=$(dirname "$(readlink -f "$0")")
ALL="sender_check snooze_mail dav_agenda"
declare -A WHAT=(
  [sender_check]="Who wrote this: a line on each message says if the sender is verified and if it is the first time"
  [snooze_mail]="Snooze: a message leaves the inbox and comes back on the day you choose"
  [dav_agenda]="Calendar and contacts, from Synology, Nextcloud, Radicale or any CalDAV/CardDAV server")
DO=install RC="" WEB="" YES="" CHOSEN="" ROOT=""
[ "$(id -u)" = 0 ] && ROOT=1

say() { printf '%s\n' "$*"; }
good() { printf '  \033[32mOK\033[0m    %s\n' "$*"; }
bad() { printf '  \033[31mFAIL\033[0m  %s\n' "$*"; }
note() { printf '        %s\n' "$*"; }
die() { printf '%s\n' "$*" >&2; exit 1; }
yes_no() { # question, default (Y/N)
  local a o; [ "$2" = Y ] && o='[Y/n]' || o='[y/N]'
  if [ -n "$YES" ]; then [ "$2" = Y ]; return; fi
  [ -t 0 ] || die "This needs an answer: $1 (or use --yes)"
  while :; do read -r -p "$1 $o " a || return 1; case ${a:-$2} in [YySs]*) return 0 ;; [Nn]*) return 1 ;; esac; done
}
ask() { # question, default -> $REPLY
  REPLY=$2; [ -n "$YES" ] && return 0; [ -t 0 ] || die "This needs an answer: $1 (or use --yes)"
  read -r -p "$1 [${2:-nothing}] " REPLY; REPLY=${REPLY:-$2}
}

while [ $# -gt 0 ]; do case $1 in
  --all) CHOSEN=$ALL ;;
  --remove) DO=remove ;;
  --status) DO=status ;;
  --yes | -y) YES=1 ;;
  --path) RC=${2:-}; shift ;;
  --web) WEB=${2:-}; shift ;;
  --help | -h) sed -n '2,16s/^# \{0,1\}//p' "$0"; exit 0 ;;
  sender_check | snooze_mail | dav_agenda) CHOSEN="$CHOSEN $1" ;;
  *) die "I do not know «$1». See: $0 --help" ;;
esac; shift; done

# --- Where Roundcube is -----------------------------------------------------------------------------------------------------
is_rc() { [ -f "$1/program/include/iniset.php" ] && [ -f "$1/config/config.inc.php" ] && [ -d "$1/plugins" ]; }
find_rc() {
  local d c L=() S=" "
  if [ -n "$RC" ]; then RC=$(readlink -f "$RC"); is_rc "$RC" || die "There is no working Roundcube in $RC"; return; fi
  for d in /var/lib/roundcube /usr/share/roundcube /usr/share/roundcubemail /usr/share/webapps/roundcubemail /var/www/* /var/www/html/* /var/www/*/* /srv/www/* /srv/http/* /opt/* /home/*/public_html /home/*/public_html/* /home/*/domains/*/public_html /home/*/domains/*/public_html/*; do
    is_rc "$d" || continue; c=$(readlink -f "$d/config/config.inc.php"); case "$S" in *" $c "*) continue ;; esac; S="$S$c "; L+=("$d")
  done
  case ${#L[@]} in
    0) die "Roundcube was not found. Say where it is: $0 --path /var/www/roundcube" ;;
    1) RC=${L[0]} ;;
    *) say "There is more than one Roundcube:"; for d in "${!L[@]}"; do say "  $((d + 1)). ${L[$d]}"; done; [ -z "$YES" ] || die "Say which one with --path"
       ask "Which one?" 1; [[ $REPLY =~ ^[0-9]+$ ]] && [ "$REPLY" -ge 1 ] && [ "$REPLY" -le ${#L[@]} ] || die "That is not in the list"; RC=${L[$((REPLY - 1))]} ;;
  esac
}
find_rc
command -v php >/dev/null || die "The php command is missing (package php-cli)"
php -r 'exit(PHP_VERSION_ID < 70400 ? 1 : 0);' || die "PHP 7.4 or later is needed"
VER=$(sed -n "s/.*RCMAIL_VERSION'*, *'\([^']*\)'.*/\1/p" "$RC/program/include/iniset.php" | head -1)
case $VER in 1.[67].* | 1.[89].* | [2-9].*) ;; *) die "Roundcube 1.6 or later is needed, and this one is ${VER:-unknown}" ;; esac
CC=$(readlink -f "$RC/config/config.inc.php")
own() { stat -Lc %U "$1" 2>/dev/null; }
[ -n "$WEB" ] || for d in temp logs; do WEB=$(own "$RC/$d"); [ -n "$WEB" ] && [ "$WEB" != root ] && [ "$WEB" != UNKNOWN ] && break; done
if [ -n "$ROOT" ]; then getent passwd "$WEB" >/dev/null && [ "$WEB" != root ] || die "I cannot tell which user runs the webmail. Say it with --web"; else WEB=$(id -un); fi
# Each file is written by the owner of its folder: root never writes where another user could have left a link
as() { local u=$1; shift; if [ -n "$ROOT" ] && [ "$u" != root ]; then runuser -u "$u" -- "$@"; else "$@"; fi; }
PO=$(own "$RC/plugins"); CO=$(own "$(dirname "$CC")")
T=$(mktemp -d) || exit 1; trap 'rm -rf "${T:?}"' EXIT; chmod 755 "$T"
mkdir -m 700 "$T/own" || exit 1      # the configuration has passwords: its copies go here, where nobody else can look
PHPWEB() { as "$WEB" env HOME=/tmp php -d display_errors=stderr -d error_reporting=E_ERROR "$@"; }

# --- Roundcube's configuration: one marked block, at the end ------------------------------------------------------------------
A='// >>> roundcube-extras'; Z='// <<< roundcube-extras'
as "$CO" test -r "$CC" || die "I cannot read $CC"
enabled() { as "$CO" sed -n "\|^$A|,\|^$Z|p" "$CC" | grep -oE "'(sender_check|snooze_mail|dav_agenda)'" | tr -d "'"; }
is_on() { enabled | grep -qx "$1" && [ -f "$RC/plugins/$1/$1.php" ]; }
set_enabled() { # the plugins that must be on
  local n p l=""; for p in "$@"; do l="$l'$p', "; done
  as "$CO" cat "$CC" >"$T/own/old" || return 1
  sed -e "\|^$A|,\|^$Z|d" "$T/own/old" | php -r '$t = rtrim(stream_get_contents(STDIN)); if (substr($t, -2) === "?>") { $t = rtrim(substr($t, 0, -2)); } echo $t, "\n";' >"$T/own/new"
  [ -z "$l" ] || printf '%s\n%s\n%s\n' "$A" "\$config['plugins'] = array_values(array_unique(array_merge((array) (\$config['plugins'] ?? []), [${l%, }])));" "$Z" >>"$T/own/new"
  php -l "$T/own/new" >/dev/null 2>&1 || return 1
  cmp -s "$T/own/old" "$T/own/new" && return 0
  as "$CO" sh -c 'cat >"$1"' _ "$CC" <"$T/own/new" 2>/dev/null && as "$CO" cat "$CC" | cmp -s - "$T/own/new" && return 0
  as "$CO" sh -c 'cat >"$1"' _ "$CC" <"$T/own/old"; return 1      # a full disk, for example
}
put_plugin() { # name: copies it, and keeps its config.inc.php if there was one
  local p=$1 d=$RC/plugins/$1
  as "$PO" sh -c '[ ! -d "$1" ] || { rm -rf "$1.old"; mv "$1" "$1.old"; }' _ "$d" || return 1
  tar -C "$HERE/plugins" --owner=0 --group=0 -cf - "$p" | as "$PO" sh -c 'umask 022; tar -C "$1" --no-same-owner --no-same-permissions -xf -' _ "$RC/plugins" || return 1
  if [ -f "$d.old/config.inc.php" ]; then as "$PO" cp -p "$d.old/config.inc.php" "$d/config.inc.php"; else as "$PO" cp "$d/config.inc.php.dist" "$d/config.inc.php"; NEWCONF=1; fi
}
drop_old() { as "$PO" rm -rf "$RC/plugins/${1:?}.old"; }
back_plugin() { as "$PO" sh -c 'rm -rf "$1"; [ ! -d "$1.old" ] || mv "$1.old" "$1"' _ "$RC/plugins/${1:?}"; }
conf_set() { # plugin, key, PHP value already written as PHP
  as "$PO" php -r '$f = $argv[1]; $t = file_get_contents($f); $n = preg_replace_callback("/^\\\$config\\[\x27" . $argv[2] . "\x27\\] = .*;\$/m", function () use ($argv) { return "\$config[\x27" . $argv[2] . "\x27] = " . $argv[3] . ";"; }, $t, 1, $k); if ($k !== 1) { exit(1); } file_put_contents($f, $n);' "$RC/plugins/$1/config.inc.php" "$2" "$3"
}
php_str() { php -r 'echo var_export($argv[1], true);' "$1"; }
reload_php() { # opcache may keep the old files for a while
  local u; [ -n "$ROOT" ] && command -v systemctl >/dev/null || return 0
  for u in $(systemctl list-units --plain --no-legend --state=active 'php*fpm*.service' 2>/dev/null | awk '{print $1}'); do systemctl reload "$u" 2>/dev/null; done; return 0
}
cat >"$T/check.php" <<'PHP'
<?php
// Starts Roundcube from the command line, as the web user, and loads the plugins with it
$_SERVER['REMOTE_ADDR'] = '127.0.0.1'; define('INSTALL_PATH', rtrim($argv[1], '/') . '/'); chdir(INSTALL_PATH);
require INSTALL_PATH . 'program/include/iniset.php';
$rc = rcmail::get_instance(0, 'cli');
if (($argv[2] ?? '') === '--db') {
    $d = rcube_db::parse_dsn($rc->config->get('db_dsnw')); $h = $d['hostspec'] ?? '';
    echo json_encode(['type' => $d['phptype'] ?? '', 'local' => !empty($d['socket']) || in_array($h, ['', 'localhost', '127.0.0.1', '::1'], true), 'db' => $d['database'] ?? '', 'prefix' => (string) $rc->config->get('db_prefix'), 'book' => (string) $rc->config->get('address_book_type', 'sql')]), "\n"; exit;
}
$on = (array) $rc->config->get('plugins');
foreach (array_slice($argv, 2) as $p) {
    if (!in_array($p, $on)) { fwrite(STDERR, "$p is not in the list of plugins\n"); exit(1); }
    require_once INSTALL_PATH . "plugins/$p/$p.php"; $x = new $p($rc->plugins); $x->load_config();
    if ($p === 'dav_agenda') { $r = $rc->get_dbh()->query('SELECT COUNT(*) AS n FROM dav_agenda_accounts'); if ($rc->get_dbh()->is_error() || !$rc->get_dbh()->fetch_assoc($r)) { fwrite(STDERR, "the webmail cannot read its tables\n"); exit(1); } }
}
echo "fine\n";
PHP
chmod 644 "$T/check.php"
works() { WHY=$(PHPWEB "$T/check.php" "$RC" "$@" 2>&1 >"$T/out" | grep -v '^$' | tail -1 | cut -c1-200); grep -qx fine "$T/out"; }

# --- The server side ------------------------------------------------------------------------------------------------------------
UNITS=/etc/systemd/system
has_systemd() { [ -n "$ROOT" ] && [ -d /run/systemd/system ]; }
worker_on() { [ -n "$ROOT" ] && systemctl -q is-active snooze-return.timer 2>/dev/null; }
worker_can() { # says why not
  WHY="that needs this installer to run as root, with systemd, on the same server as Dovecot"; has_systemd && command -v doveadm >/dev/null && command -v dovecot >/dev/null || return 1
  local v a b; v=$(dovecot --version 2>/dev/null | head -1 | grep -oE '^[0-9]+\.[0-9]+'); a=${v%%.*} b=${v#*.}; WHY="that needs Dovecot 2.4 or later, and this is ${v:-unknown}"; [ -n "$v" ] && { [ "$a" -gt 2 ] || { [ "$a" = 2 ] && [ "$b" -ge 4 ]; }; } || return 1
  WHY="that needs Python 3"; command -v python3 >/dev/null
}
worker_folder() { sed -n 's/^FOLDER="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' /etc/default/snooze-return 2>/dev/null | tail -1; }
worker_put() { # folder
  install -m 755 "$HERE/server/snooze_mail/snooze-return" /usr/local/sbin/snooze-return && install -m 644 "$HERE/server/snooze_mail/snooze-return.service" "$HERE/server/snooze_mail/snooze-return.timer" $UNITS/ || return 1
  if [ ! -f /etc/default/snooze-return ]; then printf '# The same folder as snooze_mail_folder in the plugin\nFOLDER="%s"\n# Empty: all the users Dovecot can list\nUSERS=""\n' "$1" >/etc/default/snooze-return
  elif [ "$(worker_folder)" != "$1" ]; then { grep -v '^FOLDER=' /etc/default/snooze-return; printf 'FOLDER="%s"\n' "$1"; } >"$T/worker" && cat "$T/worker" >/etc/default/snooze-return; note "snooze-return now looks at the folder $1"; fi
  systemctl daemon-reload; systemctl start snooze-return.service && systemctl enable --now snooze-return.timer >/dev/null 2>&1
}
worker_drop() { [ -n "$ROOT" ] || return 0; systemctl disable --now snooze-return.timer >/dev/null 2>&1; rm -f /usr/local/sbin/snooze-return $UNITS/snooze-return.service $UNITS/snooze-return.timer /etc/default/snooze-return; systemctl daemon-reload 2>/dev/null; return 0; }

agenda_can() { # says why not
  has_systemd || { WHY="it needs root and systemd"; return 1; }
  local v; v=$(systemctl --version | sed -n '1s/^systemd \([0-9]*\).*/\1/p'); [ "${v:-0}" -ge 249 ] || { WHY="it needs systemd 249 or later, and this is ${v:-unknown}"; return 1; }
  PHPWEB "$T/check.php" "$RC" --db >"$T/db.json" 2>/dev/null; j() { php -r '$d = json_decode(file_get_contents($argv[1]), true); echo is_bool($d[$argv[2]] ?? "") ? (int) $d[$argv[2]] : ($d[$argv[2]] ?? "");' "$T/db.json" "$1"; }
  [ "$(j type)" = mysql ] && [ "$(j local)" = 1 ] || { WHY="Roundcube must keep its data in a MariaDB on this same server"; return 1; }
  DB=$(j db); PRE=$(j prefix); [[ $DB =~ ^[A-Za-z0-9_-]+$ && $PRE =~ ^[A-Za-z0-9_]*$ ]] || { WHY="the name of the database is not one I can handle"; return 1; }
  if [ -f /etc/dav-agenda/site.json ]; then v=$(php -r '$d = json_decode(file_get_contents("/etc/dav-agenda/site.json"), true); echo ($d["db"] ?? ""), " ", ($d["users"] ?? "");'); [ "$v" = "$DB ${PRE}users" ] || { WHY="on this server it already works for another Roundcube, the one that uses the database ${v%% *}"; return 1; }; fi
  command -v mariadb >/dev/null && mariadb -N -e 'SELECT VERSION()' 2>/dev/null | grep -q MariaDB || { WHY="root must be able to open MariaDB (MySQL is not supported)"; return 1; }
  SOCK=$(mariadb -N -e 'SELECT @@socket' 2>/dev/null)
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null || { WHY="it needs Python 3.9 or later"; return 1; }
}
agenda_libs() { python3 -I -c 'import icalendar, recurring_ical_events, pymysql' 2>/dev/null; }
agenda_put() {
  local f
  if ! agenda_libs; then
    if command -v apt-get >/dev/null; then note "Installing three Python packages…"; apt-get install -y -q --no-install-recommends python3-icalendar python3-recurring-ical-events python3-pymysql </dev/null >"$T/apt" 2>&1 || { WHY="the Python packages: $(grep -m1 '^E:' "$T/apt" | cut -c1-150)"; return 1; }; fi
    agenda_libs || { WHY="these Python packages are missing: icalendar, recurring-ical-events and pymysql"; return 1; }
  fi
  getent passwd dav-agenda >/dev/null || useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin dav-agenda || { WHY="the user dav-agenda"; return 1; }
  install -d -m 755 /usr/local/lib/dav-agenda && install -m 755 "$HERE/server/dav_agenda/sync.py" /usr/local/lib/dav-agenda/ && install -m 644 "$HERE/server/dav_agenda/tables.sql" "$HERE/server/dav_agenda/grants.sql" /usr/local/lib/dav-agenda/ && install -m 755 "$HERE/server/dav_agenda/dav-agenda" /usr/local/sbin/ || { WHY="copying the files"; return 1; }
  for f in dav-agenda@.service dav-agenda-sync@.service dav-agenda-sync@.timer; do install -m 644 "$HERE/server/dav_agenda/$f" "$UNITS/$f"; done
  sed "s/@WEBGROUP@/$(id -gn "$WEB")/" "$HERE/server/dav_agenda/dav-agenda@.socket" >"$UNITS/dav-agenda@.socket"; chmod 644 "$UNITS/dav-agenda@.socket"
  mariadb "$DB" <"$HERE/server/dav_agenda/accounts.sql" 2>"$T/sql" || { WHY="the database: $(tail -1 "$T/sql" | cut -c1-150)"; return 1; }
  install -d -m 750 -g dav-agenda /etc/dav-agenda
  php -r 'echo json_encode(["db" => $argv[1], "users" => $argv[2] . "users", "contacts" => $argv[2] . "contacts", "socket" => $argv[3]]), "\n";' "$DB" "$PRE" "$SOCK" >/etc/dav-agenda/site.json; chmod 600 /etc/dav-agenda/site.json
  systemctl daemon-reload; for f in $(agenda_names); do systemctl restart "dav-agenda@$f.socket" "dav-agenda-sync@$f.timer"; done; return 0
}
agenda_names() { local d; for d in /etc/dav-agenda/*/config.json; do [ -f "$d" ] && basename "$(dirname "$d")"; done; }
agenda_drop() {
  [ -n "$ROOT" ] && [ -x /usr/local/sbin/dav-agenda ] || return 0
  local n db; for n in $(agenda_names); do dav-agenda disconnect "$n"; done
  db=$(php -r 'echo json_decode((string) @file_get_contents("/etc/dav-agenda/site.json"), true)["db"] ?? "";'); [[ $db =~ ^[A-Za-z0-9_-]+$ ]] && mariadb "$db" -e 'DROP TABLE IF EXISTS dav_agenda_accounts'
  mariadb -e "DROP USER IF EXISTS 'dav-agenda'@localhost" 2>/dev/null
  rm -f "$UNITS/dav-agenda@.service" "$UNITS/dav-agenda-sync@.service" "$UNITS/dav-agenda@.socket" "$UNITS/dav-agenda-sync@.timer" /usr/local/sbin/dav-agenda /etc/dav-agenda/site.json; rm -rf /usr/local/lib/dav-agenda; rmdir /etc/dav-agenda 2>/dev/null
  systemctl daemon-reload; userdel dav-agenda 2>/dev/null; return 0
}

# --- One by one --------------------------------------------------------------------------------------------------------------------
install_one() {
  local p=$1 was; NEWCONF=""; WHY=""; was=$(enabled); say; say "$p"
  if [ "$p" = dav_agenda ]; then agenda_can || { bad "It cannot be installed here: $WHY"; return 1; }; agenda_put || { bad "$WHY"; [ -n "$(agenda_names)" ] || agenda_drop; return 1; }; fi
  [ ! -L "$RC/plugins/$p" ] || { bad "$RC/plugins/$p is a link: I do not touch it"; return 1; }
  put_plugin "$p" || { back_plugin "$p"; bad "I cannot write in $RC/plugins"; return 1; }
  if [ -n "$NEWCONF" ]; then "setup_$p"; fi
  # shellcheck disable=SC2046
  if set_enabled $(printf '%s\n%s\n' "$was" "$p" | sort -u) && works $(enabled); then drop_old "$p"; reload_php; good "$p is installed"
  else
    # shellcheck disable=SC2086
    set_enabled $was; back_plugin "$p"; [ "$p" != snooze_mail ] || is_on "$p" || worker_drop; [ "$p" != dav_agenda ] || is_on "$p" || agenda_drop; reload_php; bad "It does not work here: ${WHY:-the configuration of Roundcube}. Everything is as before"; return 1
  fi
  case $p in
    snooze_mail) snooze_worker ;;
    dav_agenda) if [ -z "$(agenda_names)" ]; then if [ -z "$YES" ] && yes_no "        Connect a calendar account now?" Y; then dav-agenda connect || note "You can try again later with: sudo dav-agenda connect"; else note "To connect an account: sudo dav-agenda connect"; fi; fi ;;
  esac
}
setup_sender_check() {
  local v
  note "It can also say if a sender is verified, and why a message is in Junk. For that, it must trust a header that YOUR server writes."
  if yes_no "        Does SpamAssassin check ALL the mail that comes in to this server?" N; then conf_set sender_check sender_check_source "'spamassassin'"
  else ask "        Does your server write Authentication-Results? Type the name it puts first, or leave it empty:" ""; v=$REPLY; if [[ $v =~ ^[A-Za-z0-9.-]+$ ]]; then conf_set sender_check sender_check_source "'authres'"; conf_set sender_check sender_check_authserv_id "$(php_str "$v")"; else note "Then it will only say if it is the first time they write to you. You can change it in plugins/sender_check/config.inc.php"; fi; fi
}
setup_snooze_mail() {
  if worker_on && [ -n "$(worker_folder)" ]; then REPLY=$(worker_folder); note "The folder will be $REPLY, the one that snooze-return already looks at on this server"; else ask "        Name of the folder where they wait:" Snoozed; fi
  [[ $REPLY =~ ^[^\'\"\\/.*%[:cntrl:]]{1,60}$ && $REPLY != -* ]] || { note "That name is not valid: it will be Snoozed"; REPLY=Snoozed; }
  conf_set snooze_mail snooze_mail_folder "$(php_str "$REPLY")"
}
setup_dav_agenda() { yes_no "        Does the week start on Monday?" Y || conf_set dav_agenda dav_agenda_first_day 0; }
snooze_worker() { # it asks only the first time; later, it puts back what was chosen
  local f w; w=$(PHPWEB -r 'include $argv[1]; echo empty($config["snooze_mail_worker"]) ? "" : 1;' "$RC/plugins/snooze_mail/config.inc.php")
  if ! worker_can; then [ -z "$NEWCONF" ] || note "Messages will come back while somebody has the webmail open. They could also come back at any time, but $WHY"; return; fi
  if worker_on || [ -n "$w" ] || { [ -n "$NEWCONF" ] && yes_no "        Bring them back even if nobody has the webmail open? It adds a task to this server" Y; }; then
    f=$(PHPWEB -r 'include $argv[1]; echo $config["snooze_mail_folder"] ?? "Snoozed";' "$RC/plugins/snooze_mail/config.inc.php")
    if worker_put "$f"; then conf_set snooze_mail snooze_mail_worker true; reload_php; good "snooze-return checks every five minutes"; else worker_drop; conf_set snooze_mail snooze_mail_worker false; bad "The task does not work here ($(journalctl -u snooze-return.service -n 1 -o cat --no-pager 2>/dev/null | cut -c1-150)). The webmail will bring them back while it is open"; fi
  fi
}
remove_one() {
  local p=$1; say; say "$p"
  if ! is_on "$p" && [ ! -d "$RC/plugins/$p" ]; then note "It was not installed"; return; fi
  # shellcheck disable=SC2046
  set_enabled $(enabled | grep -vx "$p") || { bad "I cannot change $CC"; return 1; }
  case $p in snooze_mail) worker_drop; note "The messages that were waiting are still in their folder: move them by hand" ;; dav_agenda) agenda_drop ;; esac
  as "$PO" rm -rf "$RC/plugins/${p:?}"; reload_php; good "$p is removed"
}

say "Roundcube $VER in $RC (PHP runs as $WEB)"
bads=0
case $DO in
  install)
    if [ -z "$CHOSEN" ]; then
      say "Choose what you want. You can run this again to add or remove any of them."
      for p in $ALL; do say; say "$p — ${WHAT[$p]}"; if is_on "$p"; then yes_no "  It is already installed. Update it?" Y; else yes_no "  Install it?" N; fi && CHOSEN="$CHOSEN $p"; done
      [ -n "$CHOSEN" ] || { say; say "Nothing to do."; exit 0; }
    fi
    PHPWEB "$T/check.php" "$RC" >"$T/out" 2>"$T/err"; grep -qx fine "$T/out" || die "This Roundcube does not start from the command line, so I cannot check anything. Nothing was changed. It says: $(grep -v '^$' "$T/err" | tail -1 | cut -c1-200)"
    for p in $CHOSEN; do install_one "$p" || bads=$((bads + 1)); done ;;
  remove)
    if [ -z "$CHOSEN" ]; then for p in $ALL; do is_on "$p" && yes_no "Remove $p?" N && CHOSEN="$CHOSEN $p"; done; [ -n "$CHOSEN" ] || { say "Nothing to do."; exit 0; }; fi
    for p in $CHOSEN; do remove_one "$p" || bads=$((bads + 1)); done ;;
  status)
    for p in $ALL; do if is_on "$p"; then if works "$p"; then good "$p"; else bad "$p: $WHY"; bads=1; fi; else note "$p is not installed"; fi; done
    if is_on snooze_mail; then worker_on && note "snooze-return is on" || note "snooze-return is not installed: messages come back while the webmail is open"; fi
    if is_on dav_agenda && [ -n "$ROOT" ]; then dav-agenda status || bads=1; fi ;;
esac
say; [ $bads = 0 ] && say "Done." || say "Done, with $bads problem(s)."
[ $bads = 0 ]
