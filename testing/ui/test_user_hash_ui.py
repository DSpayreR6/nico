"""Browser-Test: Schalter „Als Hash speichern“ an der Benutzerkarte
(Martin, 2026-12-28).

Geprüft (die Karte allein, über renderAllUsers / getAllUsers):
  1. Neuer Benutzer: Schalter an; eingegebenes Passwort wird beim
     Verlassen des Felds zum Hash, das Feld leert sich und sagt „gesetzt“,
     getAllUsers liefert nur den Hash.
  2. Klartext aus der Datei: Schalter aus, Passwort sichtbar wie bisher,
     getAllUsers liefert es unverändert (NiCo ändert nichts von sich aus).
  3. Hash aus der Datei: Schalter an, Feld leer mit „gesetzt“; Schalter aus
     ohne neues Passwort → Hinweis, der Hash bleibt.
  4. Beide in der Datei: bleiben beide, bis das Passwort geändert wird.
  5. Speichern mit dem Cursor noch im Feld (kein change): flushPasswordHashes
     hasht vorher, nie Klartext.
  6. Passwort-Schalter aus: weder Passwort noch Hash.
  7. Hash aus: Passwort als Text lesbar, an: Punkte.
  8. Alle Karten starten zu, eine neu angelegte geht auf.
  9. Validator-Fenster: mehr als fünf Namen als aufklappbare Liste, bis
     fünf keine.
 10. Echte Tasten (Martin, 2026-12-30: „Verlassen hat nichts bewirkt“):
     beim Tippen steht die Zeile mit Hinweis in der Code-Vorschau, beim
     Verlassen der Hash; ohne Benutzernamen sagt die Karte, warum im Code
     nichts steht; der Platzhalter ist nie in dem, was gespeichert wird.

Start wie die anderen Browser-Tests (testing/ui/README.md), Profil standard.
"""
import os, pathlib, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8883))  # run_all.py gives each test its own
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)
opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1600,1200"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

H = "$y$j9T$WCHAtcDfhYwYDlut29gnj.$S0/nOWvtira8k91uUOUq7OSfRDHSKy.kHczKp.kzTQ9"

def render(**user):
    d.execute_script("renderAllUsers([Object.assign({username:'anna', groups:[]}, arguments[0])]);", user)

def users():
    u = d.execute_script("return getAllUsers()[0];")
    return u["initial_password"], u["hashed_password"]

def js(code):
    return d.execute_script("const c = document.querySelector('#users-list .extra-user-card');"
                            "const pw = c.querySelector('.eu-password'), sw = c.querySelector('.eu-hash');"
                            + code)

def type_pw(text, change=True):
    js(f"pw.value = {text!r}; pw.dispatchEvent(new Event('input', {{bubbles:true}}));"
       + ("pw.dispatchEvent(new Event('change', {bubbles:true}));" if change else ""))

try:
    d.get(f"http://127.0.0.1:{PORT}/"); uiwait.settle(d, 4)
    set_text = d.execute_script("return t('field.userPassSet');")

    print("1. Neuer Benutzer")
    render(initial_password="", hashed_password="")
    js("c.querySelector('.eu-has-password').checked = true;"
       "c.querySelector('.eu-has-password').dispatchEvent(new Event('change', {bubbles:true}));")
    check("Schalter an", js("return sw.checked;") is True)
    type_pw("geheim"); uiwait.after(d, 2)
    ip, hp = users()
    check("nur der Hash", ip == "" and hp.startswith("$y$"), (ip, hp))
    check("Feld leer, sagt „gesetzt“", js("return [pw.value, pw.placeholder];") == ["", set_text],
          js("return [pw.value, pw.placeholder];"))

    print("2. Klartext aus der Datei")
    render(initial_password="klar", hashed_password="")
    check("Schalter aus, Passwort sichtbar", js("return [sw.checked, pw.value];") == [False, "klar"],
          js("return [sw.checked, pw.value];"))
    check("unverändert zurück", users() == ("klar", ""), users())

    print("3. Hash aus der Datei")
    render(initial_password="", hashed_password=H)
    check("Schalter an, Feld leer mit „gesetzt“",
          js("return [sw.checked, pw.value, pw.placeholder];") == [True, "", set_text])
    check("Hash bleibt", users() == ("", H), users())
    js("sw.checked = false; sw.dispatchEvent(new Event('change', {bubbles:true}));")
    check("aus: Hinweis sichtbar",
          js("return !c.querySelector('.eu-hash-off').classList.contains('hidden');") is True)
    check("aus ohne neues Passwort: Hash bleibt", users() == ("", H), users())
    type_pw("neu")
    check("aus mit neuem Passwort: Klartext statt Hash", users() == ("neu", ""), users())

    print("4. Beide in der Datei")
    render(initial_password="klar", hashed_password=H)
    check("beide bleiben", users() == ("klar", H), users())
    type_pw("anders")
    check("geändert: nur noch der Klartext", users() == ("anders", ""), users())

    print("5. Speichern mit dem Cursor im Feld")
    render(initial_password="", hashed_password=H)
    type_pw("nochmal", change=False)
    check("vorher: kein Klartext, alter Hash", users() == ("", H), users())
    d.execute_script("return flushPasswordHashes();")
    ip, hp = users()
    check("danach: neuer Hash", ip == "" and hp.startswith("$y$") and hp != H, (ip, hp))

    print("6. Passwort-Schalter aus")
    js("c.querySelector('.eu-has-password').checked = false;"
       "c.querySelector('.eu-has-password').dispatchEvent(new Event('change', {bubbles:true}));")
    check("weder Passwort noch Hash", users() == ("", ""), users())
    check("Feld verborgen",
          js("return c.querySelector('.eu-password-box').classList.contains('hidden');") is True)

    print("7. Hash aus: lesbar")
    render(initial_password="klar", hashed_password="")
    check("Klartext: Feld zeigt Text", js("return pw.type;") == "text", js("return pw.type;"))
    js("sw.checked = true; sw.dispatchEvent(new Event('change', {bubbles:true}));")
    check("Hash an: Punkte", js("return pw.type;") == "password", js("return pw.type;"))
    js("sw.checked = false; sw.dispatchEvent(new Event('change', {bubbles:true}));")
    check("Hash wieder aus: Text", js("return pw.type;") == "text", js("return pw.type;"))

    print("8. Karten zu")
    d.execute_script("renderAllUsers([{username:'martin', groups:[]}, {username:'anna', groups:[]}]);")
    opened = d.execute_script("return [...document.querySelectorAll('#users-list .extra-user-body')]"
                              ".map(b => b.classList.contains('open'));")
    check("beide Karten zu", opened == [False, False], opened)
    d.execute_script("document.getElementById('add-user-btn')?.click();")
    opened = d.execute_script("return [...document.querySelectorAll('#users-list .extra-user-body')]"
                              ".map(b => b.classList.contains('open'));")
    check("neue Karte offen, die anderen zu", opened == [False, False, True], opened)

    print("9. Validator: Namensliste")
    def show(n):
        d.execute_script("""_showValidationResults([{rule_id:'user_removed', severity:'warning',
          message:'x', message_key:'validator.f.user_removed', params:[String(arguments[0]), 'a'],
          detail:'', detail_key:'', detail_params:[],
          items: Array.from({length: arguments[0]}, (_, i) => 'u' + i)}]);""", n)
        return d.execute_script("""const s = document.querySelector('#validation-results-body .vr-items');
          return s ? [s.open, s.querySelector('summary').textContent.trim(),
                      s.querySelector('div').textContent.split(String.fromCharCode(10)).length] : null;""")
    got = show(7)
    want = d.execute_script("return t('admin.validation.showAll', 7);")
    check("sieben: Liste zu, „alle 7“, alle Namen", got == [False, want, 7], got)
    check("fünf: keine Liste", show(5) is None, show(5))
    d.execute_script("closeValidationResults();")

    print("10. Echte Tasten und Code-Vorschau")
    from selenium.webdriver.common.keys import Keys
    d.execute_script('''let e = document.getElementById('users-list');
      for (; e && e !== document.body; e = e.parentElement)
        { if (getComputedStyle(e).display === 'none') e.style.setProperty('display', 'block', 'important');
          if (e.id !== 'users-list' && e.offsetHeight === 0) e.style.maxHeight = 'none'; }''')
    code = lambda: d.execute_script("return document.getElementById('preview-configuration').textContent;")
    noname = lambda: js("return !c.querySelector('.eu-no-name').classList.contains('hidden');")
    render(username="", initial_password="", hashed_password="")
    js("c.querySelector('.extra-user-body').classList.add('open');"
       "c.querySelector('.eu-has-password').click();")
    pw = d.find_element("css selector", "#users-list .eu-password")
    for _ in range(50):              # the card opens with a transition
        if pw.is_displayed() and pw.size["height"] > 0: break
        time.sleep(0.1)
    pw.send_keys("geheim")
    check("ohne Namen: Hinweis", noname() is True)
    d.find_element("css selector", "#users-list .eu-username").send_keys("anna")
    uiwait.after(d, 3)
    check("mit Namen: Hinweis weg", noname() is False)
    pw.send_keys("neu"); uiwait.after(d, 3)
    pending = d.execute_script("return t('field.userPassPending');")
    check("beim Tippen: Zeile mit Hinweis", 'initialHashedPassword = "…";  # ' + pending in code(), code()[-400:])
    check("weder Passwort noch Platzhalter", "neu" not in code().split("users.users")[1]
          and "password-pending" not in code())
    check("nicht in den Formulardaten", "password-pending" not in
          d.execute_script("return JSON.stringify(getFormData());"))
    pw.send_keys(Keys.TAB); uiwait.after(d, 3)
    check("verlassen: Hash im Code", 'initialHashedPassword = "$y$' in code() and pending not in code(), code()[-400:])
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER: " + ", ".join(fails))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
