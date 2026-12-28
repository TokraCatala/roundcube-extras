#!/usr/bin/python3
"""sync.py 1.0 — calendar and contacts between Roundcube (dav_agenda plugin) and a CalDAV/CardDAV server

It runs in two ways, always as a system user that can do nothing else. The webmail only talks to the database: it does not have the
password of the calendar server and never connects to it.

  --cua    dav-agenda@NAME.service. When somebody saves an event in the webmail: done in less than a second, even if the server is off.
           It has no network and no password. When it ends, it starts the other one
  --sinc   dav-agenda-sync@NAME.service, and also every ten minutes: uploads the changes and downloads the others
  --prova  only connects and says what it finds

If the same thing changed on both sides, the one on the server wins and the other is kept in the notes. If many disappear at once, nothing is
deleted: it asks. If the password is rejected it does not insist, because some servers would block this one.

Names and comments are in Catalan. License: GPL-3.0-or-later
"""
import base64, copy, hashlib, http.client, json, os, re, socket, ssl, sys, time, unicodedata, uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, time as hora_, timedelta, timezone
from urllib.parse import quote, unquote, urljoin, urlsplit
from zoneinfo import ZoneInfo
import icalendar, pymysql, recurring_ical_events
from icalendar import Alarm, Calendar, Event, vRecur
VERSIO = '1.0'
CONFIG = os.environ.get('DAV_AGENDA_CONFIG', '')
DIA = 86400; UTC = timezone.utc; ZONA = UTC; ENRERE, ENDAVANT = 730, 1100      # quants dies es despleguen les cites que es repeteixen
D = '{DAV:}'; C = '{urn:ietf:params:xml:ns:caldav}'; A = '{urn:ietf:params:xml:ns:carddav}'; CS = '{http://calendarserver.org/ns/}'; I = '{http://apple.com/ns/ical/}'
for p, u in (('D', D), ('C', C), ('A', A), ('CS', CS), ('I', I)): ET.register_namespace(p, u[1:-1])

def massa(n, de, minim, part): return n > max(minim, de * part) or n >= 3 and n * 2 > de      # n'han desaparegut tantes de cop que es pregunta abans d'esborrar res

class Avis(ValueError):
    """Una cosa que l'usuari ha d'entendre: un codi, i el webmail hi posa el text en la seva llengua."""
class Falla(Exception):
    """que: 'offline' (no contesta), 'password', 'certificate', 'forbidden' (no deixa passar aquest servidor), 'address', 'empty' (hi entra, però no hi ha res compartit) o 'other'."""
    def __init__(self, que, text=''): super().__init__(text or que); self.que = que

# --- La base de dades ----------------------------------------------------------------------------------------------------------
class Base:
    def __init__(self, c):
        self.p, self.c = c['prefix'], c.get('contacts', 'contacts')
        if not re.fullmatch(r'\w{1,40}', self.p) or not re.fullmatch(r'\w{1,60}', self.c): raise SystemExit('Bad table names')
        self.b = pymysql.connect(unix_socket=c.get('socket', '/run/mysqld/mysqld.sock'), user=c.get('usuari_bd', 'dav-agenda'), database=c['bd'], charset='utf8mb4', autocommit=True, cursorclass=pymysql.cursors.DictCursor)
    def q(self, q): return q.replace('@@', self.p).replace('@C@', self.c)      # cada compte té les seves taules
    def __call__(self, q, *v):
        with self.b.cursor() as k: k.execute(self.q(q), v or None); return k.fetchall()
    def nou(self, q, *v):
        with self.b.cursor() as k: k.execute(self.q(q), v); return k.lastrowid
    def dada(self, k, v=None):
        if v is None: r = self('SELECT v FROM @@dades WHERE k=%s', k); return json.loads(r[0]['v']) if r else None
        self('REPLACE INTO @@dades VALUES(%s,%s)', k, json.dumps(v, ensure_ascii=False))
    def sol(self):
        """Que la cua i la sincronització no toquin la mateixa cita alhora."""
        b = self
        class Pany:
            def __enter__(s): b('SELECT GET_LOCK("@@", 20)')
            def __exit__(s, *_): b('SELECT RELEASE_LOCK("@@")')
        return Pany()
    def nota(self, que, text, dades=''):
        self('INSERT INTO @@notes(quan,que,text,dades) VALUES(%s,%s,%s,%s)', int(time.time()), que, text[:300], dades[:200000]); self('DELETE FROM @@notes WHERE quan<%s', int(time.time()) - 120 * DIA)

# --- CalDAV i CardDAV: el just per llegir, pujar i esborrar ----------------------------------------------------------------------
class Dav:
    def __init__(self, base, usuari, clau):
        u = urlsplit(base)
        self.segur = u.scheme == 'https'      # sense xifrar, només dins d'aquesta mateixa màquina
        if not self.segur and (u.scheme != 'http' or u.hostname not in ('localhost', '127.0.0.1', '::1')) or not u.hostname or u.username: raise Falla('address', 'It must start with https://')
        self.host, self.port, self.cami = u.hostname, u.port or (443 if self.segur else 80), u.path or '/'; self.h = None; self.codis = set(); self.auth = 'Basic ' + base64.b64encode(('%s:%s' % (usuari, clau)).encode()).decode()
    def demana(self, metode, cami, cos=None, cap=(), salts=3):
        for cop in (1, 2):
            nova = self.h is None
            try:
                if nova: self.h = http.client.HTTPSConnection(self.host, self.port, timeout=25, context=ssl.create_default_context()) if self.segur else http.client.HTTPConnection(self.host, self.port, timeout=25)
                H = {'Authorization': self.auth, 'User-Agent': 'dav-agenda/' + VERSIO, 'Accept': '*/*', **dict(cap)}
                if isinstance(cos, str): cos = cos.encode()
                self.h.request(metode, cami, cos, H); r = self.h.getresponse(); t = r.read(30_000_001); break
            except ssl.SSLCertVerificationError: self.h = None; raise Falla('certificate', 'The certificate is not valid')
            except (OSError, http.client.HTTPException) as e:
                self.h = None
                if nova or cop == 2: raise Falla('offline', type(e).__name__)      # si la connexió era vella, es prova un cop més
        if len(t) > 30_000_000: raise Falla('other', 'Answer too big')
        self.codis.add(r.status)
        if r.status == 401: raise Falla('password')
        if r.status in (301, 302, 307, 308) and r.headers.get('Location'):
            u = urlsplit(urljoin('%s://%s:%d%s' % ('https' if self.segur else 'http', '[%s]' % self.host if ':' in self.host else self.host, self.port, cami), r.headers['Location']))
            if salts < 1 or u.hostname != self.host: raise Falla('address', 'It leads somewhere else')
            return self.demana(metode, u.path + ('?' + u.query if u.query else ''), cos, cap, salts - 1)
        if r.status in (502, 503, 504): raise Falla('offline', 'HTTP %d' % r.status)
        return r.status, r.headers, t
    def xml(self, metode, cami, arrel, fondaria='0'):
        """[(href, {propietat: element})] d'un PROPFIND o un REPORT. None si no ho admet."""
        k, _, t = self.demana(metode, cami, b'<?xml version="1.0" encoding="utf-8"?>' + ET.tostring(arrel), [('Depth', fondaria), ('Content-Type', 'application/xml; charset=utf-8')])
        if k in (403, 404, 405, 409, 410, 415, 500, 501): return None
        if k != 207 or b'<!DOCTYPE' in t[:2000] or b'<!ENTITY' in t: raise Falla('other', 'HTTP %d' % k)
        try: X = ET.fromstring(t)
        except ET.ParseError: raise Falla('other', 'Answer not understood')
        R = []
        for r in X.iter(D + 'response'):
            P = {}
            for ps in r.findall(D + 'propstat'):
                if ' 200' in (ps.findtext(D + 'status') or ' 200'):
                    for p in ps.findall(D + 'prop'): P.update({e.tag: e for e in p})
            h = (r.findtext(D + 'href') or '').strip(); R.append((urlsplit(h).path if '://' in h else h, P))
        return R
    def props(self, cami, noms, fondaria='0'):
        x = ET.Element(D + 'propfind'); p = ET.SubElement(x, D + 'prop')
        for n in noms: ET.SubElement(p, n)
        return self.xml('PROPFIND', cami, x, fondaria)
def per_que(dav): return 'forbidden' if 403 in dav.codis and not dav.codis & {200, 207} else 'empty'      # tot són 403: no deixa passar aquest servidor
def igual(a, b): return unquote(a).rstrip('/') == unquote(b).rstrip('/')
def hrefs(e): return [urlsplit(h.text.strip()).path if '://' in h.text else h.text.strip() for h in e.iter(D + 'href') if h.text] if e is not None else []

def colleccions(dav, mena):
    """Els calendaris ('cal') o les llibretes ('con') que aquest usuari veu: [{href, nom, color, escriu, marca}]"""
    casa, tipus = (C + 'calendar-home-set', C + 'calendar') if mena == 'cal' else (A + 'addressbook-home-set', A + 'addressbook'); b = dav.cami if dav.cami.endswith('/') else dav.cami + '/'
    usu = quote(getattr(dav, 'usuari', ''), safe='@'); prova = [b]
    if b == '/': prova = (['/caldav/%s/' % usu, '/caldav.php/%s/' % usu, '/.well-known/caldav'] if mena == 'cal' else ['/carddav/%s/' % usu, '/addressbooks/users/%s/' % usu, '/.well-known/carddav']) + ['/']
    vol = [D + 'resourcetype', D + 'displayname', CS + 'getctag', D + 'sync-token', D + 'current-user-privilege-set', I + 'calendar-color', C + 'supported-calendar-component-set']; R = {}
    for cami in prova:
        x = dav.props(cami, [D + 'current-user-principal', casa, D + 'resourcetype'])
        if not x: continue
        cases = hrefs(x[0][1].get(casa))
        for pr in hrefs(x[0][1].get(D + 'current-user-principal')) if not cases else []:
            y = dav.props(pr, [casa]); cases += hrefs(y[0][1].get(casa)) if y else []
        for c in dict.fromkeys(cases + [cami]):
            for h, P in dav.props(c, vol, '1') or []:
                t = P.get(D + 'resourcetype')
                if t is None or t.find(tipus) is None or t.find(C + 'schedule-inbox') is not None or h in R: continue
                comp = [e.get('name', '').upper() for e in P[C + 'supported-calendar-component-set']] if C + 'supported-calendar-component-set' in P else []
                if mena == 'cal' and comp and 'VEVENT' not in comp: continue
                pv = P.get(D + 'current-user-privilege-set'); drets = {e.tag for e in pv.iter()} if pv is not None else None; m = P.get(CS + 'getctag') if P.get(CS + 'getctag') is not None else P.get(D + 'sync-token'); col = (P[I + 'calendar-color'].text or '') if I + 'calendar-color' in P else ''
                R[h] = dict(href=h, nom=((P[D + 'displayname'].text or '') if D + 'displayname' in P else '').strip()[:200] or unquote(h.rstrip('/').rsplit('/', 1)[-1])[:200], color=col.strip()[:7].lower() if re.match(r'#[0-9A-Fa-f]{6}', col.strip()) else '',
                            escriu=int(not drets or bool(drets & {D + 'all', D + 'write', D + 'write-content', D + 'bind'})), marca=(m.text or '')[:190] if m is not None else '')
        if R: return sorted(R.values(), key=lambda x: x['href'])
    k = max(dav.codis, default=0)
    if k >= 500: raise Falla('other', 'HTTP %d' % k)
    return []
def llista(dav, href):
    """{href: etag} de tot el que hi ha a una col·lecció."""
    x = dav.props(href, [D + 'getetag', D + 'resourcetype', D + 'getcontenttype'], '1')
    if x is None: raise Falla('address', 'It is gone')
    return {h: (P[D + 'getetag'].text or '').strip() if D + 'getetag' in P else '' for h, P in x if not igual(h, href) and (P.get(D + 'resourcetype') is None or P[D + 'resourcetype'].find(D + 'collection') is None)}
def baixa(dav, href, H, mena):
    """[(href, etag, text)]. De vint en vint: a alguns servidors no els agraden les peticions grosses."""
    dada = C + 'calendar-data' if mena == 'cal' else A + 'address-data'
    for i in range(0, len(H), 20):
        x = ET.Element((C + 'calendar-multiget') if mena == 'cal' else (A + 'addressbook-multiget')); p = ET.SubElement(x, D + 'prop'); ET.SubElement(p, D + 'getetag'); ET.SubElement(p, dada)
        for h in H[i:i + 20]: ET.SubElement(x, D + 'href').text = h
        r = dav.xml('REPORT', href, x, '1'); tinc = set()
        for h, P in r or []:
            o = next((q for q in H[i:i + 20] if igual(q, h)), None)
            if o and dada in P and P[dada].text: tinc.add(o); yield o, (P[D + 'getetag'].text or '').strip() if D + 'getetag' in P else '', P[dada].text
        for h in [h for h in H[i:i + 20] if h not in tinc]:      # si no admet la petició de grup, d'un en un
            k, cap, t = dav.demana('GET', h)
            if k == 200: yield h, (cap.get('ETag') or '').strip(), t.decode('utf-8', 'replace')
def puja(dav, href, text, etag, mena):
    """(codi, etag nou)"""
    k, cap, _ = dav.demana('PUT', href, text, [('Content-Type', 'text/calendar; charset=utf-8' if mena == 'cal' else 'text/vcard; charset=utf-8'), ('If-Match', etag) if etag else ('If-None-Match', '*')]); return k, (cap.get('ETag') or '').strip()

# --- Entendre una cita ---------------------------------------------------------------------------------------------------------------
def net(s, n=500): return re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', str(s if s is not None else '')).strip()[:n]
def es_dia(x): return isinstance(x, date) and not isinstance(x, datetime)
def fix(x, z): return x if es_dia(x) or x.tzinfo else x.replace(tzinfo=z)
def principi(e): return e['DTSTART'].dt
def final(e):
    a = principi(e)
    if 'DTEND' in e: return e['DTEND'].dt
    if 'DURATION' in e: return a + e['DURATION'].dt
    return a + timedelta(days=1) if es_dia(a) else a
def marca_de(x, z):
    """El nom d'un dia concret d'una cita que es repeteix: la data i l'hora que li tocaven."""
    return x.strftime('%Y%m%d') if es_dia(x) else fix(x, z).astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')
def de_marca(s, com, z):
    if es_dia(com): return datetime.strptime(s[:8], '%Y%m%d').date()
    return datetime.strptime(s, '%Y%m%dT%H%M%SZ').replace(tzinfo=UTC).astimezone(fix(com, z).tzinfo)
def regla(e):
    """La repetició, si és de les senzilles que el webmail sap canviar: {freq, cada, fins, cops}; si no, {complexa: True}."""
    r = e.get('RRULE')
    if r is None: return {'complexa': True} if 'RDATE' in e else None
    if isinstance(r, list) or 'RDATE' in e: return {'complexa': True}
    a = principi(e); K = {k.upper(): [str(x) for x in (v if isinstance(v, list) else [v])] for k, v in r.items()}; f = K.get('FREQ', [''])[0].upper(); dies = ['MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU'][a.weekday()]
    sobra = set(K) - {'FREQ', 'INTERVAL', 'UNTIL', 'COUNT', 'WKST'}
    if sobra and not (f == 'WEEKLY' and sobra == {'BYDAY'} and K['BYDAY'] == [dies] or f == 'MONTHLY' and sobra == {'BYMONTHDAY'} and K['BYMONTHDAY'] == [str(a.day)] or f == 'YEARLY' and sobra <= {'BYMONTH', 'BYMONTHDAY'} and K.get('BYMONTH', [str(a.month)]) == [str(a.month)] and K.get('BYMONTHDAY', [str(a.day)]) == [str(a.day)]) or f not in ('DAILY', 'WEEKLY', 'MONTHLY', 'YEARLY'):
        return dict(complexa=True, freq=f)
    u = r.get('UNTIL'); u = u[0] if isinstance(u, list) else u
    return dict(freq=f, cada=int(K.get('INTERVAL', ['1'])[0]), fins=(u if es_dia(u) else u.astimezone(ZONA) if u.tzinfo else u).strftime('%Y-%m-%d') if u else '', cops=int(K['COUNT'][0]) if 'COUNT' in K else 0)
def avis_de(e):
    """Minuts abans, si té un sol avís senzill; None si no en té; 'altres' si en té de complicats."""
    L = [a for a in e.subcomponents if a.name == 'VALARM']
    if not L: return None
    t = L[0].get('TRIGGER'); t = t.dt if t is not None else None
    return int(-t.total_seconds() // 60) if len(L) == 1 and isinstance(t, timedelta) and t <= timedelta(0) and str(L[0]['TRIGGER'].params.get('RELATED', 'START')).upper() == 'START' else 'altres'
def persona(x): return net(re.sub(r'(?i)^mailto:', '', str(x)), 200)
def fitxa(e):
    P = e.get('ATTENDEE', []); P = P if isinstance(P, list) else [P]; o = e.get('ORGANIZER')
    return dict(titol=net(e.get('SUMMARY')), lloc=net(e.get('LOCATION')), notes=net(e.get('DESCRIPTION'), 8000), web=net(e.get('URL')) if re.match(r'https?://', str(e.get('URL', ''))) else '', avis=avis_de(e), estat=net(e.get('STATUS'), 20).upper(),
                organitza=net(o.params.get('CN') or persona(o), 200) if o is not None else '', hi_van=[dict(nom=net(p.params.get('CN') or persona(p), 200), com=net(p.params.get('PARTSTAT', ''), 20).upper()) for p in P[:60]])
def entén(ics):
    """(calendari, cita principal, [canvis d'un sol dia]) o None si no hi ha cap cita."""
    c = Calendar.from_ical(ics); E = [e for e in c.walk('VEVENT') if 'DTSTART' in e]
    if not E: return None
    m = next((e for e in E if 'RECURRENCE-ID' not in e), None); return c, m, [e for e in E if 'RECURRENCE-ID' in e]
def segon(x, z): return int(datetime.combine(x, hora_(0), z).timestamp()) if es_dia(x) else int(fix(x, z).timestamp())
def raonable(c):
    """Una cita feta amb mala idea pot voler dir milions de dies («cada segon»): només es despleguen les que una persona faria."""
    n = 0
    for e in c.walk('VEVENT'):
        n += 1 + sum(len(q.dts) for k in ('RDATE', 'EXDATE') for q in (e.get(k) if isinstance(e.get(k), list) else [e[k]] if k in e else []))
        for r in e.get('RRULE') if isinstance(e.get('RRULE'), list) else [e['RRULE']] if 'RRULE' in e else []:
            K = {k.upper(): v if isinstance(v, list) else [v] for k, v in r.items()}
            if str((K.get('FREQ') or [''])[0]).upper() not in ('DAILY', 'WEEKLY', 'MONTHLY', 'YEARLY') or sum(len(K.get(k, [])) for k in ('BYHOUR', 'BYMINUTE', 'BYSECOND', 'BYSETPOS')) > 6 or any(int(x) < 1 for k in ('INTERVAL', 'COUNT') for x in K.get(k, [])): return False
    return n <= 3000
def desplega(ics, z, ara):
    """Tots els dies d'una cita: [(comença, acaba, tot el dia, dia0, dia1, marca, es repeteix, fitxa si és diferent)]"""
    T = entén(ics)
    if not T: return []
    c, m, O = T; R = []; rep = m is not None and ('RRULE' in m or 'RDATE' in m)
    def fila(e, marca, f):
        a, b = principi(e), final(e); tot = es_dia(a)
        if tot and not es_dia(b): b = b.date()
        if (b <= a) if tot else (fix(b, z) < fix(a, z)): b = a + timedelta(days=1) if tot else a
        d0 = a if tot else fix(a, z).astimezone(z).date(); d1 = b - timedelta(days=1) if tot else max(d0, (fix(b, z).astimezone(z) - timedelta(seconds=1)).date() if fix(b, z) > fix(a, z) else d0)
        R.append((segon(a, z), segon(b, z), int(tot), d0, d1, marca, int(rep), f))
    if not rep or not raonable(c):
        for e in ([m] if m is not None else []) + O[:500]: fila(e, marca_de(e['RECURRENCE-ID'].dt, z) if 'RECURRENCE-ID' in e else '', None if e is m else fitxa(e))
        return R
    ini, fi = ara - timedelta(days=ENRERE), ara + timedelta(days=ENDAVANT); seus = {marca_de(e['RECURRENCE-ID'].dt, z): e for e in O}
    try: S = recurring_ical_events.of(c, components=['VEVENT'])
    except TypeError: S = recurring_ical_events.of(c)      # versions 2: només entén de cites
    for e in S.between(ini, fi):
        k = marca_de(e['RECURRENCE-ID'].dt if 'RECURRENCE-ID' in e else principi(e), z); fila(e, k, fitxa(seus[k]) if k in seus else None)
        if len(R) >= 4000: break
    return R

# --- Canviar una cita ------------------------------------------------------------------------------------------------------------------
def moment(d, h, tot, z): return date.fromisoformat(d) if tot else datetime.combine(date.fromisoformat(d), hora_.fromisoformat(h), z)
def posa(e, k, v):
    e.pop(k, None)
    if v not in (None, ''): e.add(k, v)
def posa_camps(e, x, a, b, z):
    """Els camps del formulari. La resta de coses que porti la cita (assistents, colors, dades d'altres programes) es queda com està."""
    posa(e, 'SUMMARY', net(x.get('titol')) or 'Untitled'); posa(e, 'LOCATION', net(x.get('lloc'))); posa(e, 'DESCRIPTION', net(x.get('notes'), 8000)); e.pop('DURATION', None); posa(e, 'DTSTART', a); posa(e, 'DTEND', b)
    if x.get('avis', 'igual') != 'igual':
        e.subcomponents = [s for s in e.subcomponents if s.name != 'VALARM']
        if x['avis'] is not None: v = Alarm(); v.add('action', 'DISPLAY'); v.add('description', net(x.get('titol')) or 'Reminder'); v.add('trigger', timedelta(minutes=-int(x['avis']))); e.add_component(v)
    ara = datetime.now(UTC).replace(microsecond=0); posa(e, 'LAST-MODIFIED', ara); posa(e, 'DTSTAMP', ara); posa(e, 'SEQUENCE', int(e.get('SEQUENCE', 0)) + 1)
def posa_regla(e, r, a, z):
    e.pop('RRULE', None)
    if not r: return
    k = dict(freq=r['freq'])
    if int(r.get('cada') or 1) > 1: k['interval'] = int(r['cada'])
    if r.get('fins'): f = date.fromisoformat(r['fins']); k['until'] = f if es_dia(a) else datetime.combine(f, hora_(23, 59, 59), z).astimezone(UTC)
    elif r.get('cops'): k['count'] = int(r['cops'])
    e.add('RRULE', vRecur(k))
def interval(x, z):
    tot = bool(x.get('tot')); a = moment(x['d0'], x.get('h0') or '00:00', tot, z); b = moment(x['d1'] or x['d0'], x.get('h1') or x.get('h0') or '00:00', tot, z)
    if b < a: raise Avis('end_before_start')
    return a, b + timedelta(days=1) if tot else b
def crea(x, z):
    a, b = interval(x, z); c = Calendar(); c.add('prodid', '-//roundcube-extras//dav_agenda %s//EN' % VERSIO); c.add('version', '2.0'); e = Event(); u = str(uuid.uuid4()); e.add('uid', u); e.add('created', datetime.now(UTC).replace(microsecond=0)); posa_camps(e, dict({'avis': None}, **x), a, b, z)
    if isinstance(x.get('regla'), dict): posa_regla(e, x['regla'], a, z)
    c.add_component(e); return u, tanca(c)
def tanca(c):
    """Hi posa la definició de les zones horàries que falti, i ho torna en text."""
    if hasattr(c, 'add_missing_timezones'): c.add_missing_timezones()
    return c.to_ical().decode('utf-8')
def llista_de(e, k):
    v = e.get(k); v = v if isinstance(v, list) else [v] if v is not None else []; return [t.dt for q in v for t in q.dts]
def canvia(ics, x, z):
    c, m, O = entén(ics); a, b = interval(x, z); rep = m is not None and ('RRULE' in m or 'RDATE' in m); marca = x.get('marca') or ''
    if not rep or m is None: posa_camps(m if m is not None else O[0], x, a, b, z); isinstance(x.get('regla'), dict) and m is not None and posa_regla(m, x['regla'], a, z); return tanca(c)
    r0 = de_marca(marca, principi(m), z); seu = next((e for e in O if marca_de(e['RECURRENCE-ID'].dt, z) == marca), None)
    if x.get('abast') == 'un':
        if seu is None:
            seu = copy.deepcopy(m); [seu.pop(k, None) for k in ('RRULE', 'RDATE', 'EXDATE', 'EXRULE')]; seu.add('RECURRENCE-ID', r0); c.add_component(seu)
        posa_camps(seu, x, a, b, z); return tanca(c)
    # Tota la sèrie: el que s'ha mogut aquest dia, es mou a tots
    vell = principi(seu) if seu is not None else r0; m0 = principi(m); dd = (a if es_dia(a) else a.date()) - (vell if es_dia(vell) else fix(vell, z).astimezone(z).date()); nova = isinstance(x.get('regla'), dict) or x.get('regla') is None and 'regla' in x
    cx = regla(m) or {}
    if cx.get('complexa') and (dd.days or es_dia(a) != es_dia(m0)): raise Avis('special_rule')
    dia0 = (m0 if es_dia(m0) else fix(m0, z).astimezone(z).date()) + dd; n0 = dia0 if es_dia(a) else datetime.combine(dia0, a.time(), z); mou = n0 != m0; posa_camps(m, x, n0, n0 + (b - a), z)
    def trasllada(t):
        if es_dia(n0): return (t if es_dia(t) else fix(t, z).astimezone(z).date()) + dd
        return datetime.combine((t if es_dia(t) else fix(t, z).astimezone(z).date()) + dd, a.time(), z)
    if nova: posa_regla(m, x['regla'], n0, z)
    elif 'UNTIL' in (m.get('RRULE') or {}) and es_dia(n0) != es_dia(m0): posa_regla(m, cx, n0, z)
    if mou:
        ex = [trasllada(t) for t in llista_de(m, 'EXDATE')]; m.pop('EXDATE', None); ex and m.add('EXDATE', ex)
        for e in O: posa(e, 'RECURRENCE-ID', trasllada(e['RECURRENCE-ID'].dt))
    c.subcomponents = [s for s in c.subcomponents if s is not seu or seu is None]      # el dia des d'on s'ha canviat torna a ser com els altres
    if x.get('regla') is None and 'regla' in x: c.subcomponents = [s for s in c.subcomponents if s not in O]; m.pop('EXDATE', None)
    return tanca(c)
def treu_dia(ics, marca, z):
    """Treu un sol dia d'una sèrie. None si ja no en queda cap."""
    c, m, O = entén(ics); c.subcomponents = [s for s in c.subcomponents if not (s in O and marca_de(s['RECURRENCE-ID'].dt, z) == marca)]
    if m is None: return tanca(c) if [e for e in O if marca_de(e['RECURRENCE-ID'].dt, z) != marca] else None
    ex = llista_de(m, 'EXDATE') + [de_marca(marca, principi(m), z)]; m.pop('EXDATE', None); m.add('EXDATE', ex); ara = datetime.now(UTC).replace(microsecond=0); posa(m, 'LAST-MODIFIED', ara); posa(m, 'DTSTAMP', ara); posa(m, 'SEQUENCE', int(m.get('SEQUENCE', 0)) + 1); return tanca(c)

# --- La còpia local de les cites --------------------------------------------------------------------------------------------------------
class Agenda:
    def __init__(self, bd, z): self.bd, self.z = bd, z
    def dies(self, i, ics):
        self.bd('DELETE FROM @@dies WHERE objecte=%s', i)
        try: L = desplega(ics, self.z, datetime.now(self.z))
        except Exception as e: self.bd.nota('strange', "An event could not be understood and will not show in the webmail (%s)" % type(e).__name__, ics); return
        with self.bd.b.cursor() as k: k.executemany(self.bd.q('INSERT INTO @@dies(objecte,ini,fi,tot,d0,d1,marca,rep,fitxa) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)'), [(i,) + t[:7] + (json.dumps(t[7], ensure_ascii=False) if t[7] else None,) for t in L]) if L else None
    def desa(self, cal, ics, href=None, etag=None, estat='clean', i=None):
        """Desa una cita i en torna el número."""
        try:
            T = entén(ics); m = (T[1] if T[1] is not None else T[2][0]) if T else None; uid = net((m if m is not None else Calendar.from_ical(ics).walk()[-1]).get('UID'), 250); f = dict(fitxa(m), regla=regla(m) if T[1] is not None else None) if m is not None else None
        except Exception: T = f = None; uid = net((re.search(r'(?m)^UID[^:]*:(.*)$', ics) or ['', ''])[1], 250)
        v = (cal, uid or hashlib.sha1(ics.encode()).hexdigest(), href, etag, ics, estat, json.dumps(f, ensure_ascii=False) if f else None, int(time.time()))
        if i: self.bd('UPDATE @@objectes SET calendari=%s,uid=%s,href=%s,etag=%s,ics=%s,estat=%s,fitxa=%s,quan=%s,cops=0,rev=rev+1 WHERE id=%s', *v, i)
        else: i = self.bd.nou('INSERT INTO @@objectes(calendari,uid,href,etag,ics,estat,fitxa,quan) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)', *v)
        self.dies(i, ics) if f else self.bd('DELETE FROM @@dies WHERE objecte=%s', i); return i
    def esborra(self, i): self.bd('DELETE FROM @@dies WHERE objecte=%s', i); self.bd('DELETE FROM @@objectes WHERE id=%s', i)

    # El que demana el webmail
    def fes(self, x):
        z = self.z; op = x.get('op'); o = self.bd("SELECT o.*, c.escriu FROM @@objectes o JOIN @@calendaris c ON c.id=o.calendari WHERE o.id=%s AND o.estat<>'deleted'", int(x['id'])) if x.get('id') else (); o = o[0] if o else None
        if op == 'mostra': self.bd('UPDATE @@calendaris SET visible=%s WHERE id=%s', int(bool(x.get('si'))), int(x['calendari'])); return
        if op in ('canvia', 'esborra'):
            if not o: raise Avis('gone')
            if not o['escriu']: raise Avis('read_only')
            nou = canvia(o['ics'], x, z) if op == 'canvia' else treu_dia(o['ics'], x.get('marca') or '', z) if x.get('abast') == 'un' else None
            if nou: self.desa(o['calendari'], nou, o['href'], o['etag'], 'changed' if o['href'] else 'new', o['id'])
            elif o['href']: self.bd("UPDATE @@objectes SET estat='deleted', cops=0, rev=rev+1 WHERE id=%s", o['id']); self.bd('DELETE FROM @@dies WHERE objecte=%s', o['id'])
            else: self.esborra(o['id'])
            return
        c = self.bd('SELECT * FROM @@calendaris WHERE escriu=1 ORDER BY id=%s DESC, id LIMIT 1', int(x.get('calendari') or 0))
        if not c: raise Avis('no_calendar')
        if op == 'crea': self.desa(c[0]['id'], crea(x, z)[1], estat='new'); return
        if op == 'importa':      # una cita que ha arribat per correu. Si diu que s'anul·la, es treu
            g = Calendar.from_ical(x['ics'])
            if str(g.get('METHOD', '')).upper() == 'CANCEL':
                n = 0
                for e in g.walk('VEVENT'):
                    for v in self.bd("SELECT o.id FROM @@objectes o JOIN @@calendaris c ON c.id=o.calendari WHERE o.uid=%s AND o.estat<>'deleted' AND c.escriu=1", net(e.get('UID'), 250)): self.fes(dict(op='esborra', id=v['id'], **(dict(abast='un', marca=marca_de(e['RECURRENCE-ID'].dt, z)) if 'RECURRENCE-ID' in e else {}))); n += 1
                if not n: raise Avis('not_there')
                return
            g.pop('METHOD', None); g.subcomponents = [s for s in g.subcomponents if s.name in ('VEVENT', 'VTIMEZONE')]; U = {}
            for e in g.walk('VEVENT'): U.setdefault(net(e.get('UID'), 250) or str(uuid.uuid4()), []).append(e)
            if not U or len(U) > 200: raise Avis('no_event')
            for uid, E in U.items():
                n = Calendar(); n.add('prodid', '-//roundcube-extras//dav_agenda %s//EN' % VERSIO); n.add('version', '2.0'); [n.add_component(s) for s in g.subcomponents if s.name == 'VTIMEZONE']; [(posa(e, 'UID', uid), n.add_component(e)) for e in E]
                v = self.bd("SELECT * FROM @@objectes WHERE uid=%s AND estat<>'deleted' ORDER BY calendari=%s DESC LIMIT 1", uid, c[0]['id'])
                self.desa(v[0]['calendari'], tanca(n), v[0]['href'], v[0]['etag'], 'changed' if v[0]['href'] else 'new', v[0]['id']) if v else self.desa(c[0]['id'], tanca(n), estat='new')
            return
        raise Avis('unknown')
    def cua(self):
        n = 0
        while True:
            L = self.bd('SELECT * FROM @@cua WHERE fet=0 ORDER BY id LIMIT 20')
            if not L: break
            for q in L:
                e = ''
                try:
                    with self.bd.sol(): self.fes(json.loads(q['dades']))
                except Avis as x: e = str(x)[:290]
                except (ValueError, KeyError, TypeError, OverflowError): e = 'bad_data'
                except Exception as x: e = 'failed'; print('%s: %s' % (type(x).__name__, str(x)[:200]), file=sys.stderr)
                self.bd('UPDATE @@cua SET fet=%s, error=%s, dades=%s WHERE id=%s', 2 if e else 1, e, q['dades'] if e else '', q['id']); n += 1
        self.bd('DELETE FROM @@cua WHERE fet>0 AND quan<%s', int(time.time()) - 7 * DIA); return n

    # Amb el servidor de calendaris
    def sincronitza(self, dav):
        L = colleccions(dav, 'cal')
        if not L: raise Falla(per_que(dav))
        V = {c['href']: c for c in self.bd('SELECT * FROM @@calendaris')}; COLORS = ['#2f6fd6', '#1f8a4c', '#b4540a', '#8e44ad', '#0b7a86', '#c0392b', '#6b6b6b']
        for c in L:
            v = V.pop(c['href'], None)
            if v: self.bd('UPDATE @@calendaris SET nom=%s, escriu=%s, color=IF(%s<>"",%s,color) WHERE id=%s', c['nom'], c['escriu'], c['color'], c['color'], v['id']); c.update(id=v['id'], abans=v['marca'])
            else: k = self.bd('SELECT COUNT(*) AS n FROM @@calendaris')[0]['n']; c.update(id=self.bd.nou('INSERT INTO @@calendaris(href,nom,color,escriu) VALUES(%s,%s,%s,%s)', c['href'], c['nom'], c['color'] or COLORS[k % len(COLORS)], c['escriu']), abans=None)
        for v in V.values():      # un calendari que ja no es comparteix
            p = self.bd("SELECT COUNT(*) AS n FROM @@objectes WHERE calendari=%s AND estat<>'clean'", v['id'])[0]['n']
            if p: self.bd.nota('calendar', 'The calendar “%s” is gone, and it had %d changes waiting to be uploaded' % (v['nom'], p), json.dumps([o['ics'] for o in self.bd("SELECT ics FROM @@objectes WHERE calendari=%s AND estat<>'clean'", v['id'])]))
            [self.esborra(o['id']) for o in self.bd('SELECT id FROM @@objectes WHERE calendari=%s', v['id'])]; self.bd('DELETE FROM @@calendaris WHERE id=%s', v['id'])
        for c in L: self.un(dav, c)
    def un(self, dav, c):
        bd = self.bd; pujats = 0
        for o in bd("SELECT * FROM @@objectes WHERE calendari=%s AND estat<>'clean' AND cops<6 ORDER BY id", c['id']):
            nom = (json.loads(o['fitxa']) if o['fitxa'] else {}).get('titol') or 'untitled'; pujats += 1
            if o['estat'] == 'deleted':
                k = dav.demana('DELETE', o['href'], None, [('If-Match', o['etag'])] if o['etag'] else [])[0]
                if k in (200, 202, 204, 404, 410): self.esborra(o['id'])
                elif k == 412: bd.nota('conflict', '“%s”: deleted here, but it had changed on the server. It stays there' % nom, o['ics']); bd("UPDATE @@objectes SET estat='clean', etag='' WHERE id=%s", o['id'])
                else: self.no_pot(o, nom, k)
                continue
            href = o['href'] or c['href'].rstrip('/') + '/' + quote(re.sub(r'[^A-Za-z0-9._@-]', '-', o['uid'])[:120] or str(uuid.uuid4()), safe='@') + '.ics'; k, et = puja(dav, href, o['ics'], o['etag'] if o['href'] else '', 'cal')
            if k in (200, 201, 204):      # si mentrestant s'ha tornat a canviar aquí, es queda per pujar; si s'ha esborrat, s'esborra allà
                bd("UPDATE @@objectes SET estat=IF(rev=%s,'clean',estat), href=%s, etag=%s, cops=0 WHERE id=%s", o['rev'], href, et, o['id'])
                if not bd('SELECT id FROM @@objectes WHERE id=%s', o['id']): dav.demana('DELETE', href)
            elif k == 412 and o['href'] and dav.demana('GET', o['href'])[0] in (404, 410): bd("UPDATE @@objectes SET estat='new', href=NULL, etag=NULL, rev=rev+1 WHERE id=%s", o['id'])      # allà l'havien esborrada: es torna a crear
            elif k == 412: bd.nota('conflict', '“%s” had also changed on the server: that one wins' % nom, o['ics']); bd("UPDATE @@objectes SET estat='clean', href=%s, etag='' WHERE id=%s", href, o['id'])
            elif k in (404, 410) and o['href']: bd("UPDATE @@objectes SET estat='new', href=NULL, etag=NULL WHERE id=%s", o['id'])      # allà l'havien esborrada i aquí s'ha canviat: es torna a crear
            else: self.no_pot(o, nom, k)
        if c['marca'] and c['marca'] == c['abans'] and not pujats: return
        H = llista(dav, c['href']); T = {o['href']: o for o in bd('SELECT id,href,etag,estat,rev FROM @@objectes WHERE calendari=%s AND href IS NOT NULL', c['id'])}; per = {unquote(h): h for h in T}
        vol = [h for h, e in H.items() if unquote(h) not in per or not e or T[per[unquote(h)]]['etag'] != e and T[per[unquote(h)]]['estat'] == 'clean']; falta = [T[h] for u, h in per.items() if u not in {unquote(x) for x in H} and T[h]['estat'] == 'clean']
        for h, e, ics in baixa(dav, c['href'], vol, 'cal'):
            o = T[per[unquote(h)]] if unquote(h) in per else None
            with bd.sol():
                if not o or bd('SELECT id FROM @@objectes WHERE id=%s AND rev=%s', o['id'], o['rev']): self.desa(c['id'], ics, h, e or H.get(h, ''), 'clean', o['id'] if o else None)
        moltes = massa(len(falta), len(T), 10, .3)
        if moltes and bd.dada('esborra_cal') == -c['id']:      # l'usuari ha dit que no: es tornen a pujar
            for o in falta: bd("UPDATE @@objectes SET estat='new', href=NULL, etag=NULL, cops=0, rev=rev+1 WHERE id=%s", o['id'])
            falta = []; moltes = False
        if moltes and bd.dada('esborra_cal') != c['id']: bd.dada('retingut_cal', dict(id=c['id'], nom=c['nom'], n=len(falta), de=len(T), hora=int(time.time()))); return      # es pregunta abans
        for o in falta:
            with bd.sol():
                for q in bd('SELECT fitxa, ics FROM @@objectes WHERE id=%s AND rev=%s', o['id'], o['rev']):
                    if q['fitxa']: bd.nota('deleted', '“%s” was deleted on the server, and here too' % (json.loads(q['fitxa']).get('titol') or 'Untitled'), q['ics'])
                    self.esborra(o['id'])
        if (bd.dada('retingut_cal') or {}).get('id') == c['id']: bd.dada('retingut_cal', {}); bd.dada('esborra_cal', 0)
        bd('UPDATE @@calendaris SET marca=%s WHERE id=%s', c['marca'] if not pujats else '', c['id'])
    def no_pot(self, o, nom, k):
        self.bd('UPDATE @@objectes SET cops=cops+1 WHERE id=%s', o['id'])
        if o['cops'] >= 5: self.bd.nota('rejected', '“%s”: the server does not take it (code %d). It is only here' % (nom, k), o['ics'])

# --- Contactes ----------------------------------------------------------------------------------------------------------------------------
# Els camps que el Roundcube porta. La resta de la targeta del servidor no es toca mai
SEUS = {'FN', 'N', 'ORG', 'NICKNAME', 'EMAIL', 'ADR', 'BDAY', 'TEL', 'URL', 'NOTE', 'TITLE', 'PHOTO', 'X-DEPARTMENT', 'X-GENDER', 'X-MAIDENNAME', 'X-ANNIVERSARY', 'X-ASSISTANT', 'X-MANAGER', 'X-SPOUSE', 'X-JABBER', 'X-ICQ', 'X-MSN', 'X-AIM', 'X-YAHOO', 'X-SKYPE', 'X-SKYPE-USERNAME'}
def linies(t): return [l for l in re.sub(r'\r?\n[ \t]', '', t.replace('\r\n', '\n')).split('\n') if l.strip()]
def camp(l):
    """(nom sense el grup, paràmetres, valor)"""
    m = re.match(r'(?:[\w-]+\.)?([\w-]+)((?:;(?:[^":;]|"[^"]*")*)*):(.*)$', l, re.S); return (m.group(1).upper(), m.group(2), m.group(3)) if m else ('', '', '')
def cos_de(t): return [l for l in linies(t) if camp(l)[0] not in ('', 'BEGIN', 'END', 'VERSION')]
def valors(t, k): return [camp(l)[2] for l in cos_de(t) if camp(l)[0] == k]
def treu_escapat(s): return re.sub(r'\\([\\,;:nN])', lambda m: ' ' if m.group(1) in 'nN' else m.group(1), s).strip()
def trossos(s): return [treu_escapat(x) for x in re.split(r'(?<!\\);', s)]
def fes_vcard(L): return '\r\n'.join(['BEGIN:VCARD', 'VERSION:3.0'] + L + ['END:VCARD'])
def plega(t):
    """Línies de 75 octets com a molt, com demana la norma."""
    R = []
    for l in t.split('\r\n'):
        b = l.encode(); R.append(b[:75])
        i = 75
        while len(R[-1]) and i < len(b) + 1 and (R[-1][-1:] and (b[i:i + 1] and b[i] & 0xC0 == 0x80)): R[-1] = R[-1][:-1]; i -= 1
        while i < len(b):
            j = min(i + 74, len(b))
            while j < len(b) and b[j] & 0xC0 == 0x80: j -= 1
            R.append(b' ' + b[i:j]); i = j
    return b'\r\n'.join(R).decode() + '\r\n'
def emails(t): return list(dict.fromkeys(e for e in (treu_escapat(v) for v in valors(t, 'EMAIL')) if '@' in e))
def nom_de(t):
    n = treu_escapat((valors(t, 'FN') or [''])[0]); N = (trossos((valors(t, 'N') or [''])[0]) + [''] * 5)[:5]
    return n or ' '.join(x for x in (N[3], N[1], N[2], N[0], N[4]) if x) or treu_escapat((valors(t, 'ORG') or [''])[0]).replace(';', ' ').strip() or (emails(t) or [''])[0], N[1], N[0]
def resum(t): return hashlib.sha1('\n'.join(sorted('%s:%s' % (camp(l)[0], camp(l)[2]) for l in cos_de(t) if camp(l)[0] in SEUS and camp(l)[2].strip(' ;'))).encode()).hexdigest()
def es_grup(t): return any(v.strip().lower() == 'group' for k in ('KIND', 'X-ADDRESSBOOKSERVER-KIND') for v in valors(t, k))
L1 = dict(zip('äâàåáãæçéêëèïîìíñöôòøõóüûùúýÿ', 'aaaaaaaceeeeiiiinoooooouuuuyy')); L2 = dict(zip('ąáâäćçčéęëěíîłľĺńňóôöŕřśšşťţůúűüźžżý', 'aaaaccceeeeiilllnnooorrsssttuuuuzzzy'))
def normal(s):
    """Les paraules tal com les desa el Roundcube (rcube_utils::normalize_string): si no, el seu cercador no trobaria el contacte."""
    s = re.sub('[\U00010000-\U0010ffff]', '?', s); M = None
    for cs, m in (('latin-1', L1), ('iso8859-2', L2)):
        try: s.encode(cs); M = dict(m, **{'ß': 'ss', 'ae': 'a', 'oe': 'o', 'ue': 'u'}); break
        except UnicodeEncodeError: pass
    T = re.sub(r'(^|\s+)\w(\s+|$)', ' ', re.sub(r'(\d)[-.\s]+(\d)', r'\1\2', re.sub('[\\s;,"\'/+-]+', ' ', s))).split()
    return [re.sub('ae|oe|ue|.', lambda k: M.get(k.group(), k.group()), x.lower(), flags=re.S) if M else x.lower() for x in T]
def paraules(t):
    L = list(nom_de(t)) + [' '.join(trossos(v)) if k in ('N', 'ORG', 'ADR') else treu_escapat(v) for k in ('N', 'ORG', 'NICKNAME', 'TITLE', 'EMAIL', 'TEL', 'ADR', 'URL', 'NOTE', 'X-DEPARTMENT', 'X-MAIDENNAME') for v in valors(t, k)]
    return ' '.join(dict.fromkeys(w for v in L if len(v.encode()) >= 3 for w in normal(v)))[:60000]
def fusiona(nas, rc):
    """La targeta del servidor amb els camps que s'han canviat al webmail. El que el Roundcube no coneix es queda."""
    return fes_vcard([l for l in cos_de(nas) if camp(l)[0] not in SEUS | {'REV'}] + [re.sub(r'^[\w-]+\.(?=[\w-]+[;:])', '', l) if camp(l)[0] != 'X-ABLABEL' else l for l in cos_de(rc) if camp(l)[0] in SEUS and camp(l)[2].strip(' ;')])
def ajunta(nas, rc):
    """Primer cop, i és la mateixa persona: la del servidor, més els correus i els telèfons que només hi ha al webmail."""
    te = {e.lower() for e in emails(nas)} | {re.sub(r'\D', '', v)[-9:] for v in valors(nas, 'TEL')}; mes = [l for l in cos_de(rc) if camp(l)[0] == 'EMAIL' and treu_escapat(camp(l)[2]).lower() not in te or camp(l)[0] == 'TEL' and re.sub(r'\D', '', camp(l)[2])[-9:] not in te]
    return fes_vcard(cos_de(nas) + mes) if mes else nas

class Contactes:
    def __init__(self, bd, usuari): self.bd, self.u = bd, usuari
    def del_webmail(self):
        R = {r['contact_id']: r for r in self.bd('SELECT contact_id, del, vcard, name, email, firstname, surname FROM @C@ WHERE user_id=%s', self.u)}
        for r in R.values():
            if not r['vcard'] or not cos_de(r['vcard']): r['vcard'] = fes_vcard(['N:%s;%s;;;' % (r['surname'], r['firstname']), 'FN:' + (r['name'] or '')] + ['EMAIL;TYPE=INTERNET:' + e for e in (r['email'] or '').split(',') if e])
        return R
    def escriu(self, i, vcard):
        """Al webmail, igual que ho faria el Roundcube."""
        n, nom, cog = nom_de(vcard); t = fes_vcard(cos_de(vcard)); v = (n[:128], ','.join(emails(t)), nom[:128], cog[:128], t, ' ' + paraules(t))
        if i: self.bd('UPDATE @C@ SET changed=NOW(), del=0, name=%s, email=%s, firstname=%s, surname=%s, vcard=%s, words=%s WHERE contact_id=%s AND user_id=%s', *v, i, self.u); return i
        return self.bd.nou('INSERT INTO @C@(changed,del,name,email,firstname,surname,vcard,words,user_id) VALUES(NOW(),0,%s,%s,%s,%s,%s,%s,%s)', *v, self.u)
    def lliga(self, i, href, etag, nas, rc): self.bd('REPLACE INTO @@contactes(contact_id,href,etag,vcard,r_nas,r_rc) VALUES(%s,%s,%s,%s,%s,%s)', i, href, etag, nas, resum(nas), resum(rc))
    def sincronitza(self, dav, volgut=''):
        bd = self.bd; L = [c for c in colleccions(dav, 'con')]
        if not L: raise Falla(per_que(dav))
        c = next((x for x in L if igual(x['href'], volgut)), None)
        if not c:
            n = {x['href']: len(llista(dav, x['href'])) for x in L}; c = max(L, key=lambda x: (x['escriu'], n[x['href']]))
        abans = bd.dada('llibreta') or {}; bd.dada('llibretes', [dict(href=x['href'], nom=x['nom'], escriu=x['escriu']) for x in L]); primer = not igual(abans.get('href', ''), c['href'])
        if primer: bd('DELETE FROM @@contactes')
        RC = self.del_webmail(); T = {r['contact_id']: r for r in bd('SELECT * FROM @@contactes')}
        H = llista(dav, c['href']); per = {unquote(t['href']): i for i, t in T.items()}; hi = {unquote(h) for h in H}
        # 1. Què ha canviat a cada banda
        nas = {h: (e or H.get(h, ''), t) for h, e, t in baixa(dav, c['href'], [h for h, e in H.items() if unquote(h) not in per or not e or T[per[unquote(h)]]['etag'] != e], 'con')}; nas = {h: v for h, v in nas.items() if not es_grup(v[1]) and cos_de(v[1])}
        fora = [i for i, t in T.items() if unquote(t['href']) not in hi]; aqui = [i for i in T if i not in RC or RC[i]['del']]; viu = max(1, len(T)); vist = bd.dada('esborra_con') or ''
        if vist == 'no':      # ni els uns ni els altres: els del servidor es tornen a pujar i els d'aquí es recuperen
            [bd('DELETE FROM @@contactes WHERE contact_id=%s', i) for i in fora]; [bd('UPDATE @C@ SET del=0, changed=NOW() WHERE contact_id=%s AND user_id=%s', i, self.u) for i in aqui if i in RC]
            for i in aqui:
                if i not in RC: bd('DELETE FROM @@contactes WHERE contact_id=%s', i)
            bd.dada('retingut_con', {}); bd.dada('esborra_con', ''); return self.sincronitza(dav, volgut)
        if massa(len(fora), viu, 5, .2) and vist != 'si': bd.dada('retingut_con', dict(on='server', n=len(fora), de=viu, hora=int(time.time()))); fora = []
        elif massa(len(aqui), viu, 5, .2) and vist != 'si': bd.dada('retingut_con', dict(on='webmail', n=len(aqui), de=viu, hora=int(time.time()))); aqui = []; T = {i: t for i, t in T.items() if i in RC and not RC[i]['del']}
        else:
            if bd.dada('retingut_con'): bd.dada('retingut_con', {}); bd.dada('esborra_con', '')
        n = dict(baixats=0, pujats=0, esborrats=0); N = bd.dada('con_rebutjats') or {}; ara_no = {}
        def rebutjat(i, t, k):
            """El servidor no l'admet: s'apunta, i al cap de sis cops no s'hi torna fins que canviï."""
            v = N.get(str(i)) or {}; s = resum(t); c_ = v.get('c', 0) + 1 if v.get('r') == s else 1; ara_no[str(i)] = dict(r=s, c=c_, k=k)
            if c_ == 3: bd.nota('rejected', 'The contact “%s”: the server does not take it (code %d). It is only here' % (nom_de(t)[0], k), t)
        def cansat(i, t):
            v = N.get(str(i)) or {}
            if v.get('c', 0) < 6 or v.get('r') != resum(t): return False
            ara_no[str(i)] = v; return True
        # 2. El primer cop: la mateixa persona a tots dos llocs, no es duplica
        lliures = [i for i, r in RC.items() if not r['del'] and i not in T]
        for h, (e, t) in list(nas.items()):
            if unquote(h) in per: continue
            m = {x.lower() for x in emails(t)}; nm = nom_de(t)[0].casefold(); i = next((i for i in lliures if m & {x.lower() for x in emails(RC[i]['vcard'])}), None) or next((i for i in lliures if nm and nom_de(RC[i]['vcard'])[0].casefold() == nm), None)
            if i is None: continue
            lliures.remove(i); j = ajunta(t, RC[i]['vcard']); bd.nota('merged', '“%s” was on both sides: now it is one contact' % nom_de(t)[0], RC[i]['vcard'])
            if j != t and c['escriu']:
                k, et = puja(dav, h, plega(j), e, 'con')
                if k in (200, 201, 204): e, t = et, j; n['pujats'] += 1
            self.escriu(i, t); self.lliga(i, h, e, t, t); del nas[h]
        # 3. De el servidor cap aquí
        for h, (e, t) in nas.items():
            i = per.get(unquote(h))
            if i is None: i = self.escriu(None, t); self.lliga(i, h, e, t, t); n['baixats'] += 1; continue
            r = RC.get(i); v = T[i]; mou = resum(t) != v['r_nas']; meu = r and not r['del'] and resum(r['vcard']) != v['r_rc']
            if mou and meu: bd.nota('conflict', 'The contact “%s” changed here and on the server: the one there wins' % nom_de(t)[0], r['vcard'])
            if r is None or r['del']:
                if not mou: bd('UPDATE @@contactes SET etag=%s WHERE contact_id=%s', e, i); continue      # esborrat aquí i allà igual: s'esborra al pas 4
                bd.nota('conflict', 'The contact “%s” was deleted here, but it changed on the server: it is back' % nom_de(t)[0], '')
                if r is None: bd('DELETE FROM @@contactes WHERE contact_id=%s', i); i = None
                i = self.escriu(i, t); self.lliga(i, h, e, t, t); n['baixats'] += 1; i in aqui and aqui.remove(i); continue
            if mou: self.escriu(i, t); self.lliga(i, h, e, t, t); r['vcard'] = t; n['baixats'] += 1
            else: bd('UPDATE @@contactes SET etag=%s, vcard=%s WHERE contact_id=%s', e, t, i)
        for i in fora:
            r = RC.get(i); v = T.get(i)
            if v and r and not r['del'] and resum(r['vcard']) != v['r_rc']: bd('DELETE FROM @@contactes WHERE contact_id=%s', i); lliures.append(i); continue      # esborrat allà i canviat aquí: es torna a pujar
            if r and not r['del']: bd('UPDATE @C@ SET del=1, changed=NOW() WHERE contact_id=%s AND user_id=%s', i, self.u); bd.nota('deleted', 'The contact “%s” was deleted on the server, and here too' % (r['name'] or r['email']), r['vcard']); n['esborrats'] += 1
            bd('DELETE FROM @@contactes WHERE contact_id=%s', i)
        # 4. D'aquí cap al servidor. Es torna a llegir el que hi ha al webmail: el que s'hi acaba d'escriure no és cap canvi
        if c['escriu']:
            RC = self.del_webmail()
            T = {r['contact_id']: r for r in bd('SELECT * FROM @@contactes')}
            for i in aqui:
                if i not in T: continue
                k = dav.demana('DELETE', T[i]['href'], None, [('If-Match', T[i]['etag'])] if T[i]['etag'] else [])[0]
                if k in (200, 202, 204, 404, 410): bd('DELETE FROM @@contactes WHERE contact_id=%s', i); bd.nota('deleted', 'The contact “%s” was deleted here, and on the server too' % nom_de(T[i]['vcard'])[0], T[i]['vcard']); n['esborrats'] += 1
            for i, v in T.items():
                r = RC.get(i)
                if not r or r['del'] or i in fora or resum(r['vcard']) == v['r_rc'] or any(unquote(v['href']) == unquote(h) for h in nas) or cansat(i, r['vcard']): continue
                t = fusiona(v['vcard'], r['vcard']); k, e = puja(dav, v['href'], plega(t), v['etag'], 'con')
                if k in (200, 201, 204): self.lliga(i, v['href'], e, t, r['vcard']); n['pujats'] += 1
                elif k != 412: rebutjat(i, r['vcard'], k)      # 412: ha canviat allà mentrestant, i ja es baixarà
            for i in lliures:
                if i not in RC or RC[i]['del'] or cansat(i, RC[i]['vcard']): continue
                t = RC[i]['vcard']; u = (valors(t, 'UID') or [''])[0].strip()
                if not u or any((valors(x['vcard'], 'UID') or [''])[0].strip() == u for x in T.values()): u = str(uuid.uuid4())
                t = fes_vcard(['UID:' + u] + [l for l in cos_de(t) if camp(l)[0] not in ('UID', 'REV', 'CATEGORIES')])
                if not valors(t, 'FN') or not treu_escapat(valors(t, 'FN')[0]): t = fes_vcard([l for l in cos_de(t) if camp(l)[0] != 'FN'] + ['FN:' + re.sub(r'([\\,;])', r'\\\1', nom_de(t)[0] or 'Unnamed')])
                href = c['href'].rstrip('/') + '/' + quote(re.sub(r'[^A-Za-z0-9._-]', '-', u)[:120]) + '.vcf'; k, e = puja(dav, href, plega(t), '', 'con')
                if k in (200, 201, 204): self.lliga(i, href, e, t, RC[i]['vcard']); n['pujats'] += 1
                else: rebutjat(i, RC[i]['vcard'], k)
        if ara_no != N: bd.dada('con_rebutjats', ara_no)
        bd.dada('llibreta', dict(href=c['href'], nom=c['nom'], escriu=c['escriu'], n=bd('SELECT COUNT(*) AS n FROM @@contactes')[0]['n'])); return n

# --- Tot plegat ------------------------------------------------------------------------------------------------------------------------------
def atén():
    """Qui ha trucat des del webmail: només es penja, perquè el que vol ja és a la cua."""
    n = int(os.environ.get('LISTEN_FDS') or 0)
    for fd in range(3, 3 + n):
        s = socket.socket(fileno=fd); s.setblocking(False)
        try:
            while True: s.accept()[0].close()
        except OSError: pass
def clau():
    try:
        with open(os.path.join(os.environ['CREDENTIALS_DIRECTORY'], 'key'), encoding='utf-8') as f: return f.read().strip('\r\n')
    except (OSError, KeyError): return ''
def main():
    global ZONA
    que = sys.argv[1] if len(sys.argv) > 1 else '--sinc'
    with open(CONFIG) as f: c = json.load(f)
    ZONA = ZoneInfo(c.get('zona') or 'UTC')
    if que == '--prova':      # només mirar, sense tocar res: ho demana la pàgina abans de desar res
        R = {}
        try:
            for mena, url in (('cal', c.get('calendaris')), ('con', c.get('contactes'))):
                if url: d = Dav(url, c['usuari'], clau()); d.usuari = c['usuari']; L = colleccions(d, mena); R[mena] = [dict(nom=x['nom'], escriu=x['escriu'], href=x['href'], n=len(llista(d, x['href']))) for x in L]
            print(json.dumps(R if any(R.values()) else dict(que=per_que(d), text='', fins=R), ensure_ascii=False))
        except Falla as x: print(json.dumps(dict(que=x.que, text=str(x)[:200], fins=R), ensure_ascii=False))
        except Exception as x: print(json.dumps(dict(que='other', text='%s: %s' % (type(x).__name__, str(x)[:150]), fins=R), ensure_ascii=False))
        return 0
    if que == '--cua': atén()
    bd = Base(c); z = ZONA; ag = Agenda(bd, z)
    if que == '--cua': n = ag.cua(); print('%d from the queue' % n); return 0
    e = bd.dada('estat') or {}; ara = time.time()
    if e.get('desplegat', 0) < ara - DIA:      # un cop al dia, la finestra de les que es repeteixen es mou
        for o in bd("SELECT DISTINCT o.id FROM @@objectes o JOIN @@dies d ON d.objecte=o.id WHERE d.rep=1"):
            with bd.sol():
                for q in bd("SELECT ics FROM @@objectes WHERE id=%s AND estat<>'deleted'", o['id']): ag.dies(o['id'], q['ics'])
        e['desplegat'] = ara
    if e.get('que') == 'password' and e.get('config') == c.get('hora'): bd.dada('estat', e); print('Stopped: the password is not valid'); return 0      # no s'insisteix
    e.update(config=c.get('hora'), hora=ara); r = {}; buits = []
    try:
        for volta in range(3):
            for mena, url in (('cal', c.get('calendaris')), ('con', c.get('contactes'))):
                if not url or volta and (mena == 'con' or mena in buits): continue
                d = Dav(url, c['usuari'], clau()); d.usuari = c['usuari']
                try: r[mena] = ag.sincronitza(d) if mena == 'cal' else Contactes(bd, int(c['usuari_webmail'])).sincronitza(d, c.get('llibreta', ''))
                except Falla as x:
                    if x.que != 'empty': raise
                    buits.append(mena)      # no hi ha cap calendari compartit, o cap llibreta: l'altra cosa continua
            if not bd("SELECT id FROM @@objectes WHERE estat<>'clean' AND cops=0 LIMIT 1"): break      # res de nou mentrestant
        e['buits'] = buits; perdut = 'cal' in buits and bd('SELECT id FROM @@calendaris LIMIT 1') or 'con' in buits and bd.dada('llibreta') or len(buits) == 2      # abans hi eren
        if perdut: raise Falla('empty')
        e.update(be=ara, que='', text='', fallades=0, buits=buits)
    except Falla as x: e.update(que=x.que, text=str(x)[:200], fallades=e.get('fallades', 0) + 1)
    except Exception as x: e.update(que='other', text='%s: %s' % (type(x).__name__, str(x)[:150]), fallades=e.get('fallades', 0) + 1); print('%s at line %s' % (e['text'], x.__traceback__.tb_lineno), file=sys.stderr)
    e['n'] = dict(calendaris=bd('SELECT COUNT(*) AS n FROM @@calendaris')[0]['n'], cites=bd("SELECT COUNT(*) AS n FROM @@objectes WHERE estat<>'deleted' AND fitxa IS NOT NULL")[0]['n'], per_pujar=bd("SELECT COUNT(*) AS n FROM @@objectes WHERE estat<>'clean'")[0]['n'], con_rebutjats=len(bd.dada('con_rebutjats') or {})); bd.dada('estat', e)
    print('Done' if not e['que'] else 'Failed: %s %s' % (e['que'], e['text']), r.get('con') or ''); return 0
if __name__ == '__main__': sys.exit(main())
