#!/usr/bin/env python3
"""Render ekranu w 1280 px i 390 px przez headless Chrome — bez dodatkowych bibliotek.

Użycie:
  python3 render_check.py ekran.html [katalog_na_zrzuty]
  python3 render_check.py --url http://127.0.0.1:5173/#/oferty [--url …] [--routes trasy.txt] [--wait "main h1"] [katalog_na_zrzuty]
  --max N  limit kontrolek w teście klikania (domyślnie 80; każda kontrolka = przeładowanie strony)

Wynik:   szerokość dokumentu dla obu szerokości (czy strona przewija się poziomo),
         czy fonty Archivo i Press Start 2P są ZADEKLAROWANE i ZAŁADOWANE (z polskimi znakami),
         zrzuty <nazwa>-1280.png i <nazwa>-390.png
         oraz test klikania: każdy przycisk, zakładka, checkbox i link „#” w <main> jest klikany
         na świeżo załadowanej stronie — kontrolka, po której nic się nie zmienia, jest zgłaszana jako MARTWA.
Kod wyjścia: 0 = OK, 1 = problemy (przewijanie, brak fontu, martwe kontrolki, audyt niedokończony), 2 = błąd uruchomienia.

Tryb pliku: widok 390 px jest renderowany w <iframe> (okno headless Chrome nie zwęża się poniżej ~500 px).
Tryb --url (aplikacje SPA: React, Vue, Svelte; uruchomiony serwer deweloperski lub podgląd):
  Chrome jest sterowany przez DevTools Protocol w JEDNEJ karcie — skrypty aplikacji działają,
  szerokość ustawia emulacja urządzenia, a audyt kliknięć przeładowuje adres przed każdą kontrolką.
  --routes: plik z adresami (jeden w linii, # = komentarz); --wait: selektor, na który czekamy po załadowaniu.
"""
import base64
import json
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

CANDIDATES = [
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser',
    'google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome',
]
MAX_CONTROLS = 80


def find_chrome():
    for c in CANDIDATES:
        p = c if os.path.isabs(c) else shutil.which(c)
        if p and os.path.exists(p):
            return p
    return None


# ---------- wspólne skrypty pomiaru (działają w dokumencie strony `d`) ----------
# Font jest OK tylko, gdy strona go deklaruje (@font-face / Google Fonts) i ściana fontu jest załadowana.
# document.fonts.check() zwraca true także dla fontu NIEZADEKLAROWANEGO — dlatego go nie używamy.
MEASURE_JS = r"""
async (d, W) => {
  const r = { width: W };
  try {
    await d.fonts.ready;
    await Promise.all([d.fonts.load('16px Archivo', 'ąęŻ'), d.fonts.load('10px "Press Start 2P"', 'łż0')]).catch(() => {});
    r.scrollWidth = d.documentElement.scrollWidth; r.height = d.documentElement.scrollHeight;
    const fam = n => [...d.fonts].filter(f => f.family.replace(/["']/g, '').trim().toLowerCase() === n.toLowerCase());
    const st = n => { const fs = fam(n); return !fs.length ? 'undeclared' : fs.some(f => f.status === 'loaded') ? 'loaded' : 'not-loaded'; };
    r.fonts = { archivo: st('Archivo'), pixel: st('Press Start 2P') };
    const wide = [...d.querySelectorAll('body *')].filter(e => { const b = e.getBoundingClientRect(); return b.right > W + 1 && getComputedStyle(e).position !== 'fixed' && !e.closest('.table-wrap,.tabs,.toc'); }).slice(0, 5);
    r.offenders = wide.map(e => e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\s+/).join('.') : '') + ' → ' + Math.round(e.getBoundingClientRect().right) + 'px');
  } catch (e) { r.error = String(e); }
  return r;
}"""

SNAP_JS = r"""
d => { const m = d.querySelector('main');
  const vals = [...d.querySelectorAll('input, select, textarea')].map(e => e.type === 'checkbox' || e.type === 'radio' ? (e.checked ? 1 : 0) : e.value).join('|');
  const overlays = [...d.querySelectorAll('dialog[open], .toasts, [role=dialog], [role=listbox], [role=menu]')].map(e => e.id + e.innerHTML.length).join('|');
  return (m ? m.innerHTML : d.body.innerHTML) + '|' + vals + '|' + overlays + '|' + d.defaultView.location.href; }"""

# Kontrolki do audytu i reguły pomijania (wspólne dla obu trybów)
PICK_JS = r"""
(d, i) => {
  const SEL = 'main button, main [role=tab], main a[href^="#"], main input[type=checkbox], main input[type=radio], main summary, main select';
  const all = d.querySelectorAll(SEL); const el = all[i];
  if (!el) return { skip: 'brak' , total: all.length };
  if (!el.getClientRects().length || el.getAttribute('aria-disabled') === 'true' || el.disabled) return { skip: 'ukryta/zablokowana', total: all.length };
  if (el.tagName === 'SELECT' || (el.type === 'radio' && el.checked)) return { skip: 'lista/zaznaczone', total: all.length };
  if (el.getAttribute('aria-pressed') === 'true' && el.closest('.tabs[role=group]')) return { skip: 'wybrana opcja', total: all.length };
  if (el.getAttribute('aria-current') && el.closest('.tabs, .toc, .app-nav')) return { skip: 'bieżąca pozycja', total: all.length };
  const tipId = el.getAttribute('aria-describedby'); if (tipId && d.getElementById(tipId) && d.getElementById(tipId).getAttribute('role') === 'tooltip') return { skip: 'podpowiedź', total: all.length };
  const form = el.closest('form');
  if (form && el.type === 'submit' && !form.hasAttribute('data-filter-for') && form.getAttribute('action')) return { skip: 'wysyła na serwer', total: all.length };
  const label = (el.textContent.trim() || el.getAttribute('aria-label') || (el.closest('label') || {}).textContent || el.value || '').replace(/\s+/g, ' ').trim().slice(0, 40);
  return { total: all.length, label: el.tagName.toLowerCase() + (el.type === 'checkbox' ? '[checkbox]' : '') + ' „' + label + '”' };
}"""


def parse_out(dom):
    """Wynik szukamy WYŁĄCZNIE w <pre id="out"> — źródło skryptu w zrzucie DOM nie może go udawać."""
    m = re.search(r'<pre id="out">(.*?)</pre>', dom or '', re.S)
    if not m or not m.group(1).strip():
        return None
    try:
        return json.loads(m.group(1).replace('&gt;', '>').replace('&lt;', '<').replace('&quot;', '"').replace('&amp;', '&'))
    except ValueError:
        return None


# ======================= tryb pliku =======================
WRAPPER = """<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;background:#888}iframe{border:0;display:block;background:#fff}</style></head>
<body><iframe id="f" src="SRC" style="width:WIDTHpx;height:HEIGHTpx"></iframe><pre id="out"></pre>
<script>
const f=document.getElementById('f'); const measure = MEASURE;
f.addEventListener('load', async () => {
  let r; try { r = await measure(f.contentDocument, WIDTH); } catch (e) { r = { width: WIDTH, error: String(e) }; }
  document.getElementById('out').textContent = JSON.stringify(r);
});
</script></body></html>"""


def run(chrome, args, timeout=180):
    return subprocess.run([chrome, '--headless=new', '--disable-gpu', '--hide-scrollbars',
                           '--allow-file-access-from-files', '--virtual-time-budget=15000', *args],
                          capture_output=True, text=True, timeout=timeout)


def check_file(chrome, html, width, outdir, tmp):
    src = 'file://' + os.path.abspath(html)
    base = os.path.splitext(os.path.basename(html))[0]
    wrap = os.path.join(tmp, f'wrap-{width}.html')
    page = WRAPPER.replace('MEASURE', MEASURE_JS).replace('SRC', src).replace('WIDTH', str(width))
    open(wrap, 'w').write(page.replace('HEIGHT', '1200'))
    res = parse_out(run(chrome, ['--window-size=%d,1200' % max(width, 520), '--dump-dom', 'file://' + wrap]).stdout) \
        or {'width': width, 'error': 'brak wyniku pomiaru (Chrome nie załadował strony?)'}
    h = min(int(res.get('height') or 1200), 12000)
    open(wrap, 'w').write(page.replace('HEIGHT', str(h)))
    shot = os.path.join(outdir, f'{base}-{width}.png')
    run(chrome, ['--window-size=%d,%d' % (max(width, 520), h), '--screenshot=' + shot, 'file://' + wrap])
    res['screenshot'] = shot if os.path.exists(shot) else None
    return res


AUDIT = r"""<!doctype html><html><head><meta charset="utf-8"></head><body>
<iframe id="f" style="width:1280px;height:900px;border:0"></iframe><pre id="out"></pre>
<script>
const SRC = "SRCURL", MAX = MAXN; const snap = SNAP; const pick = PICK;
const f = document.getElementById('f');
const load = () => new Promise(r => { f.onload = () => setTimeout(r, 300); f.src = SRC + '?t=' + Math.random(); });
const out = o => { document.getElementById('out').textContent = JSON.stringify(o); };
(async () => {
  let total = 0, tested = 0, dead = [], skipped = 0, done = false;
  try {
    await load(); total = f.contentDocument.querySelectorAll('main button, main [role=tab], main a[href^="#"], main input[type=checkbox], main input[type=radio], main summary, main select').length;
    out({ total, tested, dead, skipped, done, partial: true });
    for (let i = 0; i < total && i < MAX; i++) {
      await load(); const d = f.contentDocument; const p = pick(d, i);
      if (p.skip) { skipped++; continue; }
      tested++;
      const before = snap(d); const el = d.querySelectorAll('main button, main [role=tab], main a[href^="#"], main input[type=checkbox], main input[type=radio], main summary, main select')[i];
      try { el.click(); } catch (e) {}
      await new Promise(r => setTimeout(r, 200));
      let after; try { after = snap(f.contentDocument); } catch (e) { after = 'NAV'; }
      if (before === after) dead.push(p.label);
      out({ total, tested, dead, skipped, done, partial: true });
    }
    done = true;
  } catch (e) { out({ total, tested, dead, skipped, done, error: String(e) }); return; }
  out({ total, tested, dead, skipped, done, capped: total > MAX });
})();
</script></body></html>"""


def click_audit_file(chrome, html, tmp):
    wrap = os.path.join(tmp, 'audit.html')
    page = AUDIT.replace('SNAP', SNAP_JS).replace('PICK', PICK_JS).replace('MAXN', str(MAX_CONTROLS))
    open(wrap, 'w').write(page.replace('SRCURL', 'file://' + os.path.abspath(html)))
    try:
        out = run(chrome, ['--window-size=1300,950', '--virtual-time-budget=180000', '--dump-dom', 'file://' + wrap], timeout=300).stdout
    except subprocess.TimeoutExpired:
        return {'error': 'przekroczony czas'}
    return parse_out(out)


# ======================= tryb --url: minimalny klient Chrome DevTools Protocol =======================
class CDP:
    """Jedno połączenie WebSocket z kartą Chrome (RFC 6455, tylko ramki tekstowe) — bez zewnętrznych bibliotek."""

    def __init__(self, chrome, tmp):
        self.port = random.randint(20000, 40000)
        self.proc = subprocess.Popen([chrome, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
                                      '--remote-debugging-port=%d' % self.port, '--user-data-dir=' + os.path.join(tmp, 'profile'),
                                      '--window-size=1280,900', 'about:blank'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws = None
        for _ in range(100):
            try:
                tabs = json.load(urllib.request.urlopen('http://127.0.0.1:%d/json' % self.port, timeout=1))
                ws = next(t['webSocketDebuggerUrl'] for t in tabs if t.get('type') == 'page')
                break
            except Exception:
                time.sleep(0.1)
        if not ws:
            self.close()
            raise RuntimeError('Chrome nie wystawił portu DevTools')
        path = ws.split(str(self.port), 1)[1]
        self.sock = socket.create_connection(('127.0.0.1', self.port), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f'GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                           f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        resp = b''
        while b'\r\n\r\n' not in resp:
            resp += self.sock.recv(1024)
        if b' 101 ' not in resp.split(b'\r\n')[0]:
            raise RuntimeError('nieudane połączenie WebSocket z Chrome')
        self.buf = resp.split(b'\r\n\r\n', 1)[1]
        self.id = 0

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError('Chrome zamknął połączenie')
            self.buf += chunk
        data, self.buf = self.buf[:n], self.buf[n:]
        return data

    def _recv_msg(self):
        payload = b''
        while True:
            b1, b2 = self._recv_exact(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack('>H', self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._recv_exact(8))[0]
            payload += self._recv_exact(n)
            if b1 & 0x80:
                return json.loads(payload.decode('utf-8'))

    def send(self, method, params=None, timeout=60):
        self.id += 1
        data = json.dumps({'id': self.id, 'method': method, 'params': params or {}}).encode()
        head = bytes([0x81])
        n = len(data)
        head += bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('>H', n) if n < 65536 else bytes([0x80 | 127]) + struct.pack('>Q', n)
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
        end = time.time() + timeout
        while time.time() < end:
            msg = self._recv_msg()
            if msg.get('id') == self.id:
                if 'error' in msg:
                    raise RuntimeError(msg['error'].get('message'))
                return msg.get('result', {})
        raise RuntimeError('brak odpowiedzi Chrome: ' + method)

    def eval(self, expr, timeout=60):
        r = self.send('Runtime.evaluate', {'expression': expr, 'awaitPromise': True, 'returnByValue': True}, timeout)
        if r.get('exceptionDetails'):
            raise RuntimeError(r['exceptionDetails'].get('text', 'wyjątek w skrypcie'))
        return r.get('result', {}).get('value')

    def goto(self, url, wait_sel=None):
        self.send('Page.navigate', {'url': url})
        self.eval('new Promise(r => { if (document.readyState === "complete") r(); else addEventListener("load", () => r(), { once: true }); })')
        if wait_sel:
            ok = self.eval('new Promise(r => { const t = Date.now(); (function w() { if (document.querySelector(%s)) r(true); else if (Date.now() - t > 15000) r(false); else setTimeout(w, 100); })(); })' % json.dumps(wait_sel), 30)
            if not ok:
                raise RuntimeError('nie pojawił się selektor ' + wait_sel)
        self.eval('new Promise(r => setTimeout(r, 300))')

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except Exception:
            self.proc.kill()


def slug(url):
    s = re.sub(r'^https?://[^/]+', '', url)
    s = re.sub(r'[^A-Za-z0-9]+', '-', s).strip('-')
    return s or 'index'


def check_url(cdp, url, width, outdir, wait_sel):
    cdp.send('Emulation.setDeviceMetricsOverride', {'width': width, 'height': 900, 'deviceScaleFactor': 1, 'mobile': width < 600})
    cdp.goto(url, wait_sel)
    res = cdp.eval('(%s)(document, %d)' % (MEASURE_JS, width), 60)
    shot = os.path.join(outdir, f'{slug(url)}-{width}.png')
    h = min(int(res.get('height') or 900), 12000)
    data = cdp.send('Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': True,
                                               'clip': {'x': 0, 'y': 0, 'width': width, 'height': h, 'scale': 1}}, 120)['data']
    open(shot, 'wb').write(base64.b64decode(data))
    res['screenshot'] = shot
    return res


def click_audit_url(cdp, url, wait_sel):
    cdp.send('Emulation.setDeviceMetricsOverride', {'width': 1280, 'height': 900, 'deviceScaleFactor': 1, 'mobile': False})
    total = tested = skipped = 0
    dead = []
    try:
        cdp.goto(url, wait_sel)
        total = cdp.eval('(%s)(document, 0).total' % PICK_JS)
        for i in range(min(total, MAX_CONTROLS)):
            cdp.goto(url, wait_sel)
            p = cdp.eval('(%s)(document, %d)' % (PICK_JS, i))
            if p.get('skip'):
                skipped += 1
                continue
            tested += 1
            before = cdp.eval('(%s)(document)' % SNAP_JS)
            cdp.eval('(() => { const el = document.querySelectorAll(\'main button, main [role=tab], main a[href^="#"], main input[type=checkbox], main input[type=radio], main summary, main select\')[%d]; try { el.click(); } catch (e) {} })()' % i)
            cdp.eval('new Promise(r => setTimeout(r, 250))')
            after = cdp.eval('(%s)(document)' % SNAP_JS)
            if before == after:
                dead.append(p['label'])
    except Exception as e:
        return {'total': total, 'tested': tested, 'dead': dead, 'skipped': skipped, 'done': False, 'error': str(e)}
    return {'total': total, 'tested': tested, 'dead': dead, 'skipped': skipped, 'done': True, 'capped': total > MAX_CONTROLS}


# ======================= raport =======================
FONT_PL = {'loaded': 'OK', 'not-loaded': 'NIE ZAŁADOWANY', 'undeclared': 'NIEZADEKLAROWANY'}


def report_render(w, r):
    if 'error' in r:
        print(f'{w}px: BŁĄD — {r["error"]}')
        return True
    over = r['scrollWidth'] > w + 1
    fonts = r.get('fonts', {})
    fa, fp = fonts.get('archivo', 'undeclared'), fonts.get('pixel', 'undeclared')
    print(f'{w}px: szerokość dokumentu {r["scrollWidth"]}px {"— PRZEWIJA SIĘ POZIOMO" if over else "(OK)"}; '
          f'fonty: Archivo {FONT_PL.get(fa, fa)}, Press Start 2P {FONT_PL.get(fp, fp)}; zrzut: {r.get("screenshot")}')
    if over and r.get('offenders'):
        print('   wystają: ' + '; '.join(r['offenders']))
    if fa != 'loaded' or fp != 'loaded':
        print('   fonty: dołącz fonts.css systemu (pliki lokalne) albo link do Google Fonts — bez tego tekst ma font zastępczy.')
    return over or fa != 'loaded' or fp != 'loaded'


def report_audit(a):
    if not a:
        print('Test klikania: NIE ZAKOŃCZYŁ SIĘ (brak wyniku) — sprawdź kontrolki ręcznie.')
        return True
    print(f'Test klikania: {a.get("tested", 0)} z {a.get("total", 0)} kontrolek klikniętych, pominięte: {a.get("skipped", 0)}, bez żadnego efektu: {len(a.get("dead", []))}')
    for d in a.get('dead', []):
        print('   MARTWA ' + d)
    bad = bool(a.get('dead'))
    if a.get('capped'):
        print(f'   uwaga: sprawdzono pierwsze {MAX_CONTROLS} kontrolek z {a["total"]} — resztę sprawdź ręcznie.')
    if not a.get('done', True):
        print('   AUDYT NIE ZAKOŃCZYŁ SIĘ' + (f' ({a["error"]})' if a.get('error') else '') + ' — wynik niepełny, sprawdź ręcznie.')
        bad = True
    return bad


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(2)
    urls, wait_sel, rest = [], None, []
    i = 0
    while i < len(args):
        a = args[i]
        if a == '--url':
            urls.append(args[i + 1]); i += 2
        elif a == '--routes':
            urls += [l.strip() for l in open(args[i + 1], encoding='utf-8') if l.strip() and not l.strip().startswith('#')]; i += 2
        elif a == '--wait':
            wait_sel = args[i + 1]; i += 2
        elif a == '--max':
            global MAX_CONTROLS
            MAX_CONTROLS = int(args[i + 1]); i += 2
        else:
            rest.append(a); i += 1
    chrome = find_chrome()
    if not chrome:
        print('Nie znaleziono Chrome/Chromium — obejrzyj ekran ręcznie w 1280 i 390 px.')
        sys.exit(2)
    bad = False
    with tempfile.TemporaryDirectory() as tmp:
        if urls:
            outdir = rest[0] if rest else os.getcwd()
            os.makedirs(outdir, exist_ok=True)
            try:
                cdp = CDP(chrome, tmp)
            except Exception as e:
                print('Nie udało się uruchomić Chrome w trybie DevTools:', e)
                sys.exit(2)
            try:
                for url in urls:
                    print(f'== {url}')
                    for w in (1280, 390):
                        try:
                            bad |= report_render(w, check_url(cdp, url, w, outdir, wait_sel))
                        except Exception as e:
                            print(f'{w}px: BŁĄD — {e}'); bad = True
                    bad |= report_audit(click_audit_url(cdp, url, wait_sel))
            finally:
                cdp.close()
        else:
            if not rest:
                print(__doc__)
                sys.exit(2)
            html = rest[0]
            outdir = rest[1] if len(rest) > 1 else os.path.dirname(os.path.abspath(html))
            os.makedirs(outdir, exist_ok=True)
            for w in (1280, 390):
                bad |= report_render(w, check_file(chrome, html, w, outdir, tmp))
            bad |= report_audit(click_audit_file(chrome, html, tmp))
    print('Obejrzyj zrzuty — skrypt nie oceni układu ani nakładania się elementów.')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
