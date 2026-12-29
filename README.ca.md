# tk-roundcube-extras

Tres connectors per al [Roundcube](https://roundcube.net) 1.6 i 1.7, i un instal·lador que pregunta per cadascun, perquè només hi posis els que vols.

[Read it in English](README.md)

| Connector | Què fa |
| --- | --- |
| [**sender_check**](#sender_check) | Una línia a cada correu diu qui l'ha escrit de debò: si el remitent està verificat, si ja t'havia escrit abans i, a Spam, per què hi és |
| [**snooze_mail**](#snooze_mail) | Un correu surt de la safata i torna, com si fos nou, el dia que tries |
| [**dav_agenda**](#dav_agenda) | El teu calendari dins del webmail, i els teus contactes a la seva llibreta, des d'una Synology, un Nextcloud, un Radicale o qualsevol altre servidor CalDAV i CardDAV |

Van amb el tema Elastic, clar i fosc, a l'ordinador i al mòbil, i també amb el teclat. Parlen català, castellà i anglès.

![El calendari dins del Roundcube](docs/dav_agenda.png)

## Instal·lar-los

Al servidor on hi ha el Roundcube:

```
git clone https://github.com/TokraCatala/tk-roundcube-extras.git
cd tk-roundcube-extras
sudo ./install.sh
```

Troba el Roundcube tot sol i pregunta pels connectors un per un. Cada connector es prova just després de posar-lo: si allà no va, tot torna a com estava i et diu per què. L'instal·lador parla en anglès.

| Ordre | |
| --- | --- |
| `sudo ./install.sh` | Pregunta què vols |
| `sudo ./install.sh snooze_mail` | Només aquest, o uns quants: `sender_check snooze_mail dav_agenda` |
| `sudo ./install.sh --all` | Tots tres |
| `sudo ./install.sh --remove snooze_mail` | El treu. Sense nom, pregunta |
| `sudo ./install.sh --status` | Què hi ha instal·lat, i si va bé |
| `--path /var/www/roundcube` | On és el Roundcube, si no el troba |
| `--web www-data` | L'usuari que executa el PHP del webmail, si no l'encerta |
| `--yes` | Sense preguntes |

**Per actualitzar**, fes `git pull` i torna a passar l'instal·lador. La configuració es conserva.

**Què toca.** Copia cada connector a `plugins/` i afegeix un bloc marcat al final de `config/config.inc.php`. El que cada connector posa fora del Roundcube està explicat més avall, i `--remove` ho treu tot.

**Sense root**, per exemple en un allotjament compartit, passa `./install.sh` com a propietari del Roundcube: sender_check i snooze_mail hi van. dav_agenda necessita root.

## sender_check

![Un remitent verificat que escriu per primer cop](docs/sender_check.png)

A dalt de cada correu pot dir:

- **Verificat** o **No s'ha pogut verificar**: si el domini del remitent ha signat el correu de debò.
- **Primer cop que t'escriu**, o quants cops t'havia escrit i quants li has escrit tu.
- **Dona't de baixa**, als butlletins d'un remitent verificat.
- A quina de les teves adreces l'han enviat, si en tens més d'una i ho actives (`sender_check_original_to`).
- A Spam, per què hi és, dit clar:

![Per què un correu és a Spam](docs/sender_check-junk.png)

No comprova res pel seu compte: llegeix el que el teu servidor de correu va escriure quan el correu va arribar. No es connecta enlloc i no desa res.

**Fins que no li dius de quina capçalera es pot fiar, només diu si és el primer cop.** És expressament: qualsevol pot escriure una capçalera que digui «verificat» al seu propi correu. Tria una d'aquestes només si l'escriu el *teu* servidor a *tots* els correus que entren:

| A `plugins/sender_check/config.inc.php` | |
| --- | --- |
| `sender_check_source = 'spamassassin'` | Llegeix `X-Spam-Status`. És l'única que també pot explicar per què un correu és a Spam |
| `sender_check_source = 'authres'` | Llegeix `Authentication-Results`, de l'OpenDKIM, l'OpenDMARC, l'Rspamd i altres. Escriu a `sender_check_authserv_id` el nom que el teu servidor hi posa al principi |

## snooze_mail

![Triar quan torna un correu](docs/snooze_mail.png)

Prem **Posposa**, tria quan, i el correu va a una carpeta. Aquell dia torna a la safata: a dalt de tot, sense llegir, i idèntic fins a l'últim byte. Si l'obres a la carpeta et diu quan tornarà, i et deixa canviar el dia o portar-lo ara.

**Qui el torna.** El webmail, mentre algú el té obert. Si l'instal·lador s'executa al servidor de correu mateix, amb un Dovecot 2.4 o posterior, ofereix posar-hi una petita tasca (`snooze-return.timer`) que ho fa cada cinc minuts encara que ningú tingui el webmail obert.

**On desa el dia.** A la data d'arribada que l'IMAP guarda de cada correu, menys deu anys, perquè el Dovecot no accepta dates del futur. No hi ha cap base de dades i el correu no es toca. Si treus el connector, els correus continuen a la seva carpeta i els pots moure a mà.

## dav_agenda

![Una setmana, en mode fosc](docs/dav_agenda-dark.png)

- Mes, setmana i llista. Pots afegir, canviar i esborrar cites, també de tot el dia i de les que es repeteixen.
- Una invitació que arriba per correu es pot afegir al calendari amb un clic:

![Una cita que ha arribat per correu](docs/dav_agenda-mail.png)

- Els contactes van a la llibreta del Roundcube mateix, i per això surten quan escrius. El que hi canvies també va al servidor.
- Si el servidor del calendari està apagat pots continuar treballant: els canvis pugen quan torna.
- Si desapareixen moltes cites o molts contactes de cop, no s'esborra res: et pregunta què s'ha de fer.

**Necessita** root, systemd 249 o posterior, Python 3.9 o posterior, i un Roundcube que tingui les dades en un MariaDB del mateix servidor. L'instal·lador hi posa tres paquets de Python de la teva distribució (`icalendar`, `recurring-ical-events` i `pymysql`), un usuari del sistema, unes quantes taules a la base de dades del Roundcube i dos petits serveis.

**Per connectar un compte**, un cop per a cada persona:

```
sudo dav-agenda connect
```

Demana l'usuari del Roundcube, l'adreça del servidor del calendari, l'usuari i la contrasenya; ho prova, i només llavors ho desa.

| Servidor | Adreça |
| --- | --- |
| Synology (paquets Calendar i Contacts) | `https://nas.example.com:5001` |
| Nextcloud | `https://cloud.example.com/remote.php/dav` |
| Radicale | `https://dav.example.com` |

Ha de ser `https` i amb un certificat vàlid, si no és que aquest servidor és a la mateixa màquina.

| Ordre | |
| --- | --- |
| `sudo dav-agenda status` | Com va cada compte |
| `sudo dav-agenda sync NOM` | Ho fa ara mateix |
| `sudo dav-agenda books NOM` | Quina llibreta fa servir, i com triar-ne una altra |
| `sudo dav-agenda log NOM` | El que ha hagut de decidir tot sol, per exemple si la mateixa cita ha canviat als dos llocs |
| `sudo dav-agenda disconnect NOM` | El calendari desapareix del webmail. Al servidor no s'esborra res, i els contactes es queden al webmail |

**El webmail no té mai la contrasenya del servidor del calendari**, i no s'hi connecta. Només llegeix i escriu a la seva base de dades. La sincronització la fa un usuari a part, que no pot fer res més: cada deu minuts, i just després de desar alguna cosa. La contrasenya és en un fitxer que només pot llegir root. És bona idea fer una contrasenya, o un usuari, només per a això.

**El que no fa:**

- Un sol compte, i una sola llibreta, per a cada usuari del webmail.
- No ensenya les tasques, i no respon invitacions.
- Desa els avisos, però qui te'ls ensenya és el mòbil, no el webmail.
- Les repeticions especials, com «l'últim divendres de cada mes», es veuen bé però s'han de canviar al servidor.
- No va amb MySQL, PostgreSQL ni SQLite.

## Amb què s'ha provat

Ubuntu 26.04, Roundcube 1.7.7 i 1.6.15, PHP 8.5, MariaDB 11.8, Dovecot 2.4.2 i SpamAssassin 4.0. El calendari i els contactes, amb Radicale 3.6 i DAViCal 1.1. En altres sistemes i servidors hauria d'anar bé, però no ho he provat: si ho fas, digue'm com ha anat.

## Seguretat

Si trobes un problema de seguretat, no obris cap incidència pública: mira [SECURITY.md](SECURITY.md).

## Llicència

[GPL-3.0-or-later](LICENSE). Els noms i els comentaris de dins del codi són gairebé tots en català.
