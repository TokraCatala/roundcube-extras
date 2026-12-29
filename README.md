# tk-roundcube-extras

Three plugins for [Roundcube](https://roundcube.net) 1.6 and 1.7, and an installer that asks about each one, so you only get the ones you want.

[Llegeix-ho en català](README.ca.md)

| Plugin | What it does |
| --- | --- |
| [**sender_check**](#sender_check) | A line on every message says who really wrote it: if the sender is verified, if they had written to you before and, in Junk, why it is there |
| [**snooze_mail**](#snooze_mail) | A message leaves the inbox and comes back, as new, on the day you choose |
| [**dav_agenda**](#dav_agenda) | Your calendar inside the webmail, and your contacts in its address book, from Synology, Nextcloud, Radicale or any other CalDAV and CardDAV server |

They work with the Elastic skin, light and dark, on a computer and on a phone, and with the keyboard. They speak English, Catalan and Spanish.

![The calendar inside Roundcube](docs/dav_agenda.png)

## Install

On the server where Roundcube is:

```
git clone https://github.com/TokraCatala/tk-roundcube-extras.git
cd tk-roundcube-extras
sudo ./install.sh
```

It finds Roundcube by itself and asks about the plugins one by one. Each plugin is tried right after it is installed: if it does not work there, everything goes back to how it was and it tells you why.

| Command | |
| --- | --- |
| `sudo ./install.sh` | Asks what you want |
| `sudo ./install.sh snooze_mail` | Only that one, or several: `sender_check snooze_mail dav_agenda` |
| `sudo ./install.sh --all` | The three of them |
| `sudo ./install.sh --remove snooze_mail` | Removes it. Without a name, it asks |
| `sudo ./install.sh --status` | What is installed, and if it works |
| `--path /var/www/roundcube` | Where Roundcube is, if it is not found |
| `--web www-data` | The user that runs PHP for the webmail, if the guess is wrong |
| `--yes` | No questions |

**To update**, run `git pull` and then the installer again. Your settings are kept.

**What it touches.** It copies each plugin to `plugins/` and adds one marked block at the end of `config/config.inc.php`. What each plugin adds outside Roundcube is explained below, and `--remove` takes all of it away.

**Without root**, for example in shared hosting, run `./install.sh` as the owner of Roundcube: sender_check and snooze_mail work. dav_agenda needs root.

## sender_check

![A verified sender that writes for the first time](docs/sender_check.png)

On top of each message, it can say:

- **Verified** or **Could not be verified**: if the domain of the sender really signed the message.
- **First time they write to you**, or how many times they had written before and how many messages you sent them.
- **Unsubscribe**, in newsletters from a verified sender.
- To which of your addresses it was sent, if you have several and turn it on (`sender_check_original_to`).
- In Junk, why it is there, in plain words:

![Why a message is in Junk](docs/sender_check-junk.png)

It checks nothing by itself: it reads what your own mail server wrote when the message came in. It does not connect to anywhere and it does not store anything.

**Until you tell it which header it can trust, it only says if it is the first time.** That is on purpose: anybody can write a header that says «verified» in their own message. Only choose one of these if *your* server writes it in *all* incoming mail:

| In `plugins/sender_check/config.inc.php` | |
| --- | --- |
| `sender_check_source = 'spamassassin'` | Reads `X-Spam-Status`. It is the only one that can also explain why a message is in Junk |
| `sender_check_source = 'authres'` | Reads `Authentication-Results`, from OpenDKIM, OpenDMARC, Rspamd and others. Write in `sender_check_authserv_id` the name your server puts first in that header |

## snooze_mail

![Choosing when a message comes back](docs/snooze_mail.png)

Press **Snooze**, choose when, and the message goes to a folder. That day it comes back to the inbox: on top, unread, and identical, byte by byte. If you open it in the folder, it tells you when it will come back and lets you change the day or bring it back now.

**Who brings it back.** The webmail does, while somebody has it open. If the installer runs on the mail server itself, with Dovecot 2.4 or later, it offers to add a small task (`snooze-return.timer`) that does it every five minutes even if nobody has the webmail open.

**Where the day is saved.** In the arrival date that IMAP keeps for each message, minus ten years, because Dovecot does not accept dates in the future. There is no database and the message itself is not changed. If you remove the plugin, the messages are still in their folder and you can move them by hand.

## dav_agenda

![A week, in dark mode](docs/dav_agenda-dark.png)

- Month, week and list. You can add, change and delete events, all-day events and events that repeat.
- An invitation that comes by mail can be added to the calendar with one click:

![An event that came by mail](docs/dav_agenda-mail.png)

- The contacts go to Roundcube's own address book, so they are suggested when you write. What you change there goes to the server too.
- If the calendar server is off you can go on working: the changes are uploaded when it is back.
- If many events or contacts disappear at once, nothing is deleted: it asks you what to do.

**It needs** root, systemd 249 or later, Python 3.9 or later, and a Roundcube that keeps its data in a MariaDB on the same server. The installer adds three Python packages from your distribution (`icalendar`, `recurring-ical-events` and `pymysql`), a system user, a few tables in Roundcube's database and two small services.

**To connect an account**, once for each person:

```
sudo dav-agenda connect
```

It asks for the Roundcube user, the address of the calendar server, the login and the password; it tries them, and only then saves them.

| Server | Address |
| --- | --- |
| Synology (Calendar and Contacts packages) | `https://nas.example.com:5001` |
| Nextcloud | `https://cloud.example.com/remote.php/dav` |
| Radicale | `https://dav.example.com` |

It has to be `https` with a valid certificate, unless that server is on this same machine.

| Command | |
| --- | --- |
| `sudo dav-agenda status` | How each account is going |
| `sudo dav-agenda sync NAME` | Does it now |
| `sudo dav-agenda books NAME` | Which address book it uses, and how to choose another one |
| `sudo dav-agenda log NAME` | What it had to decide by itself, for example if the same event changed on both sides |
| `sudo dav-agenda disconnect NAME` | The calendar disappears from the webmail. Nothing is deleted on the server, and the contacts stay in the webmail |

**The webmail never has the password of your calendar server**, and never connects to it. It only reads and writes in its own database. A separate system user, that can do nothing else, does the synchronisation: every ten minutes, and right after you save something. The password is in a file that only root can read. It is a good idea to make a password, or a user, only for this.

**What it does not do:**

- One account, and one address book, for each webmail user.
- It does not show tasks, and it does not answer invitations.
- It saves the reminders, but it is your phone that shows them, not the webmail.
- Unusual repetitions, like «the last Friday of each month», are shown well but have to be changed on the server.
- It does not work with MySQL, PostgreSQL or SQLite.

## Tested with

Ubuntu 26.04, Roundcube 1.7.7 and 1.6.15, PHP 8.5, MariaDB 11.8, Dovecot 2.4.2, SpamAssassin 4.0. The calendar and the contacts, with Radicale 3.6 and DAViCal 1.1. Other systems and servers should work, but I have not tried them: if you do, tell me how it went.

## Security

If you find a security problem, please do not open an issue: see [SECURITY.md](SECURITY.md).

## License

[GPL-3.0-or-later](LICENSE). The names and the comments inside the code are mostly in Catalan.
