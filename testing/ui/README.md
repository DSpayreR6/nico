# Browser-Tests (Selenium + Chromium)

Headless-Tests gegen die echte Oberfläche. Laufen gegen eine Wegwerf-Config,
die echten Einstellungen werden nicht angefasst (eigenes XDG_CONFIG_HOME).

Umgebung bauen:

    nix build --impure --no-link --print-out-paths --expr '
      with (builtins.getFlake "git+file://$PWD").inputs.nixpkgs.legacyPackages.x86_64-linux;
      buildEnv { name = "ui-test-env"; paths = [
        (python3.withPackages (ps: [ ps.flask ps.tree-sitter ps.selenium ]))
        chromium chromedriver mkpasswd
      ]; }'

Starten (ENV = der ausgegebene Pfad, BASE = ein leeres Verzeichnis, GRAMMAR =
die Ausgabe von `nix-shell shell.nix --run 'echo $TREE_SITTER_NIX_GRAMMAR'` –
sie endet schon auf `/parser`, nichts anhängen. Ein falscher Pfad bricht
nichts ab: NiCo fällt still auf den Regex-Parser zurück, und Tests wie
`test_raw_panel_keep` scheitern dann scheinbar grundlos):

    export CHROMEDRIVER=$ENV/bin/chromedriver CHROME_BIN=$ENV/bin/chromium
    export TREE_SITTER_NIX_GRAMMAR=$GRAMMAR
    $ENV/bin/python3 testing/ui/make_test_config.py --for test_collapse $BASE
    export XDG_CONFIG_HOME=$BASE/xdg XDG_CACHE_HOME=$BASE/cache
    env -u LD_LIBRARY_PATH $ENV/bin/python3 testing/ui/test_collapse.py

Exit-Code 0 = alles grün.

## Alle auf einmal: `run_all.py` (seit 2026-12-26)

Vor einem Release laufen alle Tests, und zwar nebeneinander statt
nacheinander: 71 Tests in rund 7 statt 20–25 Minuten (4 gleichzeitig).
Seit 2026-12-28 mit `uiwait.py` (unten): 81 Tests in 3,6 statt 8,4 Minuten.
Standard: **4 gleichzeitig**, rund 3,5 Minuten. Am 2026-12-28 kurz 6
gleichzeitig (2,5 Minuten), aber in drei Läufen hintereinander wackelte
unter Last je ein anderer Test, allein waren alle grün – nach der Regel
zurück auf 4 (Martin). `-j 6` bleibt möglich, Wackler dann allein
nachprüfen.
Gleiche Umgebung wie oben, aber ohne BASE und ohne `make_test_config.py`.
Beides erledigt das Skript für jeden Test selbst, dazu eigene
XDG-Verzeichnisse und einen eigenen freien Port (`NICO_UI_PORT`; einzeln
gestartet nimmt jeder Test seinen alten festen Port):

    export CHROMEDRIVER=$ENV/bin/chromedriver CHROME_BIN=$ENV/bin/chromium
    export TREE_SITTER_NIX_GRAMMAR=$GRAMMAR
    $ENV/bin/python3 testing/ui/run_all.py                    # alle, 4 gleichzeitig
    $ENV/bin/python3 testing/ui/run_all.py -j 6               # 6 gleichzeitig, wackliger
    $ENV/bin/python3 testing/ui/run_all.py test_toast test_i18n

Grün oder rot entscheidet der Exit-Code des Tests, nicht sein Text. Ein
Test, der im Gedränge rot wird, läuft danach einmal allein. Erst wenn er
auch dann rot ist, zählt er als rot (die Zusammenfassung nennt solche
Wackelkandidaten). Von roten Tests steht das Ende der Ausgabe am Schluss,
die Protokolle aller Tests liegen im genannten Verzeichnis.

Ein neuer Test braucht dafür nur eine Zeile:
`PORT = int(os.environ.get("NICO_UI_PORT", <fester Port>))`.

## Warten: `uiwait.py` (seit 2026-12-28)

Feste Pausen kosteten rund zwei Drittel der Laufzeit (757 `time.sleep`).
Ein neuer Test wartet nicht pauschal, sondern bis die Seite bereit ist:

    import uiwait
    uiwait.wait_port(PORT)      # nach dem Start des Servers
    uiwait.install(d)           # einmal nach webdriver.Chrome(...)
    d.get(url); uiwait.settle(d, 4)   # Seite geladen, 0,3 s keine Anfrage offen
    ...click()...; uiwait.after(d, 2) # nach einer Aktion: erst 0,5 s, dann ruhig

Die Zahl ist die Obergrenze, die alte Pause – kein Test wird langsamer.
`install` zählt die offenen fetch/XHR-Anfragen der Seite. Eine feste Pause
bleibt, wo ein Test auf einen Zeitgeber von NiCo selbst wartet oder ihn
misst (`test_nico_gone`: der 5-s-Takt der Seite), und wo Arbeit nur im
Server läuft (davon sieht der Browser nichts). Gemessen 2026-12-28, 4
gleichzeitig: vorher 8,4 min / 1833 s Rechenzeit, Stufe 2a (Start + Laden)
6,4 min / 1270 s, Stufe 2b (nach Aktionen) 3,6 min / 833 s; mit `-j 6`
2,5 min.

## Wegwerf-Config: `make_test_config.py`

Die Wegwerf-Config legt `make_test_config.py` an, **vor jedem Test neu** – die
Tests verändern sie. `--for <test>` wählt das passende Profil, alle anderen
Tests bekommen `standard`. Welche Dateien und Bricks in welchem Profil
stehen, steht im Kopf des Skripts; es ist die einzige Quelle dafür.

Bis 2026-11-16 wurde die Config pro Sitzung von Hand im Temp-Verzeichnis
gebaut und nirgends aufbewahrt. Mit der Sitzung war sie weg, und
`test_collapse`, `test_nested_dialogs` und `test_state_version_hint` liefen
nicht mehr: der erste wurde vom Startdialog „Hardware-Datei prüfen“
blockiert (jedes Profil hat deshalb eine bestätigte Hardware-Datei), der
zweite braucht Bricks, die `test_brix_dialogs` stören würden, der dritte
einen Flake mit drei Hosts.

Tests, die ihre Config selbst anlegen und das Skript nicht brauchen:
`test_unmappable`, `test_flake_create`, `test_raw_panel_keep`,
`test_git_menu_remote`, `test_rebuild_preparing`, `test_package_inactive`,
`test_outside_change`, `test_outside_restructure`, `test_brick_adopt`,
`test_restart_ui`, `test_admin_flows`, `test_multi_desktop_ui`,
`test_pro_mode_ui`, `test_settings_spec_ui`. Die Liste ist nicht vollständig (Stand 2026-12-16): wer
sich selbst versorgt, sagt es im eigenen Kopf; im Zweifel dort nachsehen.

## test_settings_spec_ui.py

Einstellungszeilen aus `nico/settings_spec.py` (Stufe A, 2026-12-25): die
Zeilen entstehen aus der Beschreibung, ein allgemeiner Block in `admin.js`
lädt und speichert. Prüft Farbschema (Liste, Speichern, Neuladen), „Code
ohne Farben“ (settings.json) und „Nach dem Rebuild hochladen“ (Prüfung
check_write, config.json), 15 Prüfungen.

## test_collapse.py

Auf- und Zuklappen von Sektionen und Nix-Brix, 14 Prüfungen. Deckt beide
Fehler von 2026-10-17 ab: "Alles einklappen" ließ die Brix offen, und ein
Klick auf einen Brick in einer zugeklappten Sektion öffnete nur die Sektion.

## test_brick_stay.py

Nix-Brick bleibt stehen (2026-11-25): Klick auf einen Brick-Kopf in
zugeklappter Sektion lässt den Kopf an seiner Stelle, ein Klick in einen
langen Brick setzt den Cursor in die angeklickte Zeile, ohne dass die
Ansicht springt; Farben im Brick-Editor schon beim Tippen, Abbrechen und
Speichern ohne Sprung. Profil `standard`, legt den langen Brick selbst an.

## test_panel_info_ui.py

ⓘ an den Panel-Feldern mit dem NixOS-Infofenster (2026-12-19), 21
Prüfungen: jedes Feld aus `static/data/field_options.json` hat genau ein ⓘ
(an Schalterzeilen direkt am Namen, die drei mit eigener Erklärung kein
zweites), Sprachwechsel lässt es stehen, ohne Freigabe Optionsname und
Hinweis, mit Freigabe Typ/Beispiel/Beschreibung (füllt sich selbst, wenn
die Liste später kommt), Kernel mit eigener Erklärung darüber, Auswahl nach
gewähltem Wert, unbekannte Option, Klick schaltet keinen Schalter.
Nachgebildetes `nix eval`, Wegwerf-Config von make_test_config.py.

## test_restart_ui.py

Beenden-Dialog mit Neustart (2026-11-25), 22 Prüfungen: Abbrechen / Neu
starten / Beenden, Beenden und Neu starten speichern ungespeicherten Text
im Textmodus vorher, schlägt das Speichern fehl, bleibt NiCo offen; nach
einem Update bietet der Monitor „NiCo neu starten“ und „Später“, zeigt
„Version: alt → neu“ ohne Rebuild-Schalter und Phasenleiste; ohne Neues
„bereits aktuell“ und kein Neustart-Knopf (2026-12-19).
`/api/shutdown` und `/api/restart` sind im Browser ersetzt, der echte
Aufruf beendete den Testprozess. Legt Wegwerf-Config und XDG_CONFIG_HOME
selbst an. Der echte Neustart ohne Browser: `testing/routes/test_restart.py`.

## test_admin_flows.py

Importe und Config-Pfad als Fenster (2026-11-25), 27 Prüfungen: ZIP-Import
mit allen Schritten in einem Fenster, ungültige ZIP mit „Manuell suchen“,
Verzeichnis-Import mit leerem und falschem Pfad, Einstellungs-Import mit
kaputtem und gültigem JSON, Config-Pfad ändern mit Rückfrage für ein neues
Verzeichnis. Dateien gehen über das versteckte Datei-Feld (send_keys).
Legt Wegwerf-Config und XDG_CONFIG_HOME selbst an.

## test_config_settings_layout.py

Reiter Config-Einstellungen (2026-11-25), 30 Prüfungen: Rubriken zu beim
Öffnen, Verzeichnisse und Remote im Fenster (ungültiger Name, Verzeichnis
außerhalb der Config, Remote ohne Angaben), Validator-Regeln einzeilig mit
ⓘ, und mit kleinem Fenster (1280×600) scrollt die Liste, Speichern bleibt
im Bild. Legt Wegwerf-Config mit git-Repository selbst an.

## test_timemachine_layout.py

Zeitmaschine (2026-11-25): Seite System – Liste füllt das Fenster, scrollt in
sich, kleine Fenster behalten eine Mindesthöhe; Seite Config – nur Vergleich
und Sicherungspunkte, ohne Versionierung „Versionierung einrichten (Git)“,
mit 40 Sicherungspunkten „Mehr laden“. Systemstände nachgebaut, Git-Repository
legt der Test selbst an.

## test_settings_layout.py

Reiter NiCo-Einstellungen mit ⓘ und einklappbaren Rubriken (2026-11-25):
keine doppelte Überschrift, Rubriken beim Öffnen zu, ⓘ per Hover, Klick,
Escape, Klick auf die Bezeichnung legt weiter den Schalter um, Schalter
speichern in settings.json. Legt Wegwerf-Config und XDG_CONFIG_HOME selbst an.

## test_sections.py (ohne Browser, in testing/routes/)

Abschnitts-Kürzel, alte deutsche Namen und der Formatmarker, 38 Prüfungen.
Läuft mit `nix-shell shell.nix --run "python testing/routes/test_sections.py"`.

## test_fs_section.py

Abschnitt "Wartung & Snapshots" und das Zahnrad, 21 Prüfungen: die zwei
Gruppen mit ihren Feldern, die /tmp-Größe nur bei aktivem tmpfs, das
Ausgrauen von "/tmp beim Booten leeren" ohne Wertverlust, und das Zahnrad
als Umschalter – inklusive der Regel, dass ein offener Unterdialog Vorrang
hat.

## test_unmappable.py

Nicht abbildbare Dateien, 19 Prüfungen: eine `configuration.nix` mit
`let … in` und eine `flake.nix` mit `@inputs` erscheinen im Raw-Editor statt
im Formular, mit Hinweis und ohne Panel-Schalter; Speichern schreibt genau
den Editor-Text; eine abbildbare Host-Datei daneben zeigt weiter ihr
Formular. Legt Wegwerf-Config und XDG_CONFIG_HOME selbst an. Das Gegenstück
ohne Browser ist `testing/routes/test_rev1110_guard.py` (84 Prüfungen).

## test_flake_create.py

„flake.nix anlegen" als eigener Schritt, 20 Prüfungen: die Schaltfläche
erscheint nur ohne `flake.nix`, der Schalter darüber legt keine an, der
Dialog nennt Verzeichnis und Host und schließt nur per Schaltfläche, danach
liegen `flake.nix`, Host-Verzeichnis und die verschobene Hardware-Datei da.
Dazu seit 2026-12-15 (4 Prüfungen): die Channel-Auswahl zeigt ohne Freigabe
die eingebaute Liste mit `nixos-26.11`, darunter „Aktuelle Liste laden …“,
das Abbrechen / Einmal / Immer fragt; der Test gibt nie frei (das ginge
wirklich ins Netz). Legt Wegwerf-Config und XDG_CONFIG_HOME selbst an. Das
Gegenstück ohne Browser ist `testing/routes/test_rev1110_flake_mode.py`
bzw. `test_net_channels.py`.

## test_rebuild_activation_warning.py

Der Rebuild-Monitor bei „gebaut und aktiv, aber ein Dienst startete nicht
neu" (gelb statt rot, Dienst beim Namen, Sicherungspunkt angeboten) und die
Maskierung von Fehlertexten aus nix. Es läuft kein Rebuild: `EventSource`
wird durch eine Attrappe ersetzt. Braucht ein eigenes XDG_CONFIG_HOME; ein
git-Repository in der Wegwerf-Config legt der Test selbst an.

## test_validator_gate.py

Der Validator vor dem Bauen, 27 Prüfungen: rote Funde öffnen die Ausgabe,
Warnungen und Hinweise lassen durch. Geprüft wird auch die Reihenfolge im
Dialog – Hinweis zuerst, Karten in der Mitte (rot vor gelb vor blau), die
Knöpfe als letztes Element –, dass derselbe Fund aus mehreren Hosts nur
einmal erscheint, dass der Erzwingen-Knopf den Namen der Funktion trägt, die
er startet, und dass im Menü aufgerufen keine Knöpfe erscheinen.

## test_state_version_hint.py

Hinweiszeile und Platzhalter am Feld System-State-Version, 23 Prüfungen.
Aus Martins Frage vom 2026-11-01, was ein Eintrag in der `configuration.nix`
bei mehreren Hosts bewirkt: Bei zwei Definitionen bricht Nix ab, ein
Host-Wert gewinnt nicht von selbst. Geprüft wird, dass die Zeile die Hosts
mit und ohne eigenen Wert nennt, dass sie genau diese Warnung ausspricht,
dass der Platzhalter auf die Host-Dateien verweist, und dass die Zeile bei
geöffneter Host-Datei auf den einen Host umschaltet. Gegen den Stand vor dem
Fix fallen 14 davon.

Zwei Dinge, die beim Bau des Tests aufgefallen sind und die ein Nachfolger
nicht neu herleiten sollte:

* Sektionen starten zugeklappt (Entscheidung 2026-10-17), und Selenium gibt
  für ein Element darin einen leeren `.text` zurück. Ohne Aufklappen prüft
  so ein Test nichts und ist trotzdem grün.
* `switchHost()` in `form.js` ist **nicht** benutzbar: die Funktion hat
  keinen Aufrufer und läuft in einen `ReferenceError`, weil `_formDirty` und
  `_flakeFormDirty` im Closure von `Sidebar` liegen und nicht global sind.
  Der Weg des Nutzers ist `Sidebar.selectFile(...)`, und so fährt der Test.

## test_brick_inactive.py

Nix-Brick deaktivieren und wieder aktivieren, 22 Prüfungen. Aus Martins
Wunsch vom 2026-11-01: Ein gelöschter Brick ist weg, obwohl man ihn später
wieder braucht. Geprüft wird, dass der Menüeintrag zwischen „Deaktivieren"
und „Aktivieren" wechselt, dass die Zeile ausgegraut wird und den Zusatz
„deaktiviert" trägt, dass der Brick **in der Liste bleibt** – würde der
Marker mit der Flagge nicht erkannt, wäre er verschwunden – und dass nach
dem Aktivieren alles wieder wie vorher ist. Gegen den Stand vor dem Fix
fallen 8 davon.

Braucht in der Wegwerf-Config den Brick `basis-brick` in
`configuration.nix`, wie oben beschrieben.

## test_package_inactive.py

Pakete deaktivieren, AppImage-Bibliotheken und die Firefox-Felder, 37
Prüfungen (2026-11-14). Der Schalter in der Paketliste wirkt sofort in der
Vorschau: das Paket wandert zwischen der Liste und dem Nix-Brick
`nico-inactive-packages`. Der Brick ist sichtbar, als verwaltet
gekennzeichnet, sein Menü bietet nur „Löschen". Dazu: Speichern und
Neuladen, kein doppelter Eintrag, das Feld „Zusätzliche Bibliotheken"
(geladen, nur bei aktivem AppImage-Support, ungültige Namen entfernt) und
dass die Firefox-Felder beim Laden gefüllt werden. Nicht gegen den Stand
davor gefahren.

Legt sich seine Wegwerf-Config selbst an und setzt `XDG_CONFIG_HOME` selbst –
es braucht nur `CHROME_BIN`, `CHROMEDRIVER` und `TREE_SITTER_NIX_GRAMMAR`.

## test_rebuild_verbose.py

Der Schalter „Alle Meldungen von Nix anzeigen" im Rebuild-Monitor: sichtbar,
ohne gespeicherten Wert aus, ein Klick merkt die Wahl in den App-Settings, und
der Optionen-Dialog zeigt denselben Stand. Öffnet den Monitor ohne Job, startet
also keinen Rebuild. Dass der Server die Detailmeldungen eines laufenden Jobs
verwirft, prüft `testing/routes/test_rebuild_verbose.py`. Braucht ein eigenes
XDG_CONFIG_HOME; eine leere `configuration.nix` genügt. Port 8812.

## Die Wegwerf-Config ist pro Test verschieden (gemessen 2026-11-01)

Die Struktur oben deckt **nicht** alle Tests gleichzeitig ab. Drei Konflikte,
die beim Bau von `test_brick_inactive.py` aufgefallen sind:

* `test_brix_dialogs.py` erwartet in `configuration.nix` **genau einen** Brick
  (`basis-brick`) und zählt Listen ab. `test_nested_dialogs.py` braucht dort
  zusätzlich einen Brick namens `aussen`. Beide zusammen gehen nicht.
* `test_nested_dialogs.py` **verändert seine Fixture**: es benennt `huelle`
  nach `huelle2` und `huelle3` um. Ein zweiter Lauf auf derselben Config
  scheitert mit `ERR_BRICK_NOT_FOUND` – die Datei muss vor jedem Lauf neu
  geschrieben werden.
* Liegt `bestand.nix` mit seiner Verschachtelung im Verzeichnis, öffnet NiCo
  beim Seitenladen den Verschachtelungs-Hinweis. Dessen Overlay fängt Klicks
  ab und `test_collapse.py` bricht mit `ElementClickInterceptedException` ab.
  Für `test_collapse.py` also ohne `bestand.nix` fahren.

Vor jedem Test die Fixture neu schreiben, nicht einmal für die ganze Suite.

## test_rebuild_spinner.py

Drehender Strich mit Laufzeit (`| 1:23`) in Rebuild-Monitor und Dry-Run,
21 Prüfungen. Aus Martins Befund vom 2026-11-16: Strecken ohne neue Zeile
sehen aus, als stünde NiCo. Geprüft: Laufzeit ab dem Job-Start vom Server
(nicht ab dem Öffnen des Monitors), der Strich dreht sich, steht unter der
letzten Ausgabezeile und verschwindet am Ende; bei einem schon fertigen Job
erscheint er nicht; im Dry-Run bis zum Ergebnis. Dazu, dass der Schalter
„Alle Meldungen“ in einer Zeile mit seinem Text steht (`.modal label`
setzte `display: block`). Kein echter Lauf: `EventSource`, Status und
Dry-Run werden im Browser ersetzt. Port 8813.

## test_raw_panel_keep.py

Raw-Modus → Einstellung außerhalb eines Bricks → Panel → Speichern, 16
Prüfungen, für `configuration.nix` und eine Host-Datei. Aus dem Befund vom
2026-11-16: die Einstellung war danach weg (Raw-Speichern setzt den Hash
neu; Host-Dateien hatten gar keine Umwandlung). Fährt den Weg durch die
Oberfläche – Panel-Schalter, Raw-Editor, Raw-Speichern-Knopf, `saveConfig()`
– und prüft, dass die Einstellung als Nix-Brick genau einmal in der Datei
steht. Gegen den Stand vor dem Fix fallen 6 Prüfungen. Legt Wegwerf-Config
und XDG_CONFIG_HOME selbst an. Gegenstück ohne Browser:
`testing/routes/test_keep_unmodelled.py`. Port 8814.

## Ports nicht doppelt belegen

Jeder Test startet seinen eigenen Server. Zwei Tests auf demselben Port laufen
einzeln, aber beim Nachstellen eines Fehlers greift man leicht zum falschen
Prozess – am 2026-11-01 eine halbe Stunde Suche gekostet. Stand heute:

    8792  test_brick_inactive      8796  test_validator_gate
    8793  test_nested_dialogs      8797  test_brix_dialogs, test_state_version_hint,
    8794  test_about_version             test_hardware_dialog
    8795  test_rebuild_options     8798  test_i18n, test_fs_section
                                   8799  test_collapse

Die dreifache 8797 und die doppelte 8798 sind Altbestand; ein neuer Test nimmt
einen freien Port.

## test_brick_adopt.py

„Ins Panel übernehmen" im Punkte-Menü eines Nix-Bricks (Gegenprobe Phase 4,
2026-11-19), 14 Prüfungen: Eintrag nur bei aktivem Brick in
configuration.nix bzw. Host-Datei; nach dem Klick Brick weg und Schalter im
Formular gesetzt; ein Brick, den das Panel anders schreiben würde
(`openFirewall = false`), bleibt, die Meldung ist übersetzt und nennt den
Pfad. Legt Config und XDG selbst an. Gegenstück ohne Browser:
`testing/routes/test_brick_adopt.py`.

## test_rebuild_more_options.py

„Weitere Optionen“ im Rebuild-Dialog und einzelne Flake-Eingänge (Martin,
2026-12-06), 33 Prüfungen: beim ersten Mal zu; öffnet der Dialog zu, gilt
darin der Standard (Meldungen, Terminal aus, switch) und gespeicherte Werte
bleiben unangetastet; aufgeklappt Eingestelltes bleibt beim Zuklappen;
offen/zu wird sofort gemerkt, auch bei Abbrechen; Eingänge aus flake.lock
(ohne follows), keiner angehakt sperrt „Starten“, der Befehl nennt die
Auswahl; Zeile mit den Grenzen des abgesicherten Rebuilds. Legt flake.nix
und flake.lock in der Wegwerf-Config selbst an. Standard-Profil, Port 8849.
Gegenstück ohne Browser: `testing/routes/test_flake_inputs_update.py`.

## test_foreign_delete_ui.py

„Löschen“ im Fremddatei-Dialog (T19, Martin 2026-12-06), 12 Prüfungen: drei
Antworten je Datei (Aufnehmen, Ausnehmen, Löschen in Rot); vor dem Ausführen
eine Sammelfrage mit rotem Knopf, die die Dateien nennt; „Abbrechen“ dort
löscht nichts und lässt den Dialog offen; bestätigt wird gelöscht, der Rest
wie gewählt behandelt. Legt in der Wegwerf-Config ein git-Repository an.
Standard-Profil, Port 8851. Gegenstück ohne Browser:
`testing/routes/test_t19_paket_b.py`.

## test_two_tabs_ui.py

Zwei Tabs, ein Formular (Martins Fund 2026-12-06), 7 Prüfungen: jeder Tab
hat seine eigene Kennung (`NICO_TAB`, Kopfzeile `X-NiCo-Tab`); Tab A
speichert ohne Rückfrage; Tab B mit älterem Formular bekommt das Fenster
„Datei außerhalb von NiCo geändert“, der Stand von Tab A bleibt; „Neu
laden“ zeigt ihn in Tab B; Tab A speichert danach weiter ohne Rückfrage.
Zwei echte Fenster im selben Browser. Standard-Profil, Port 8853.
Gegenstück ohne Browser: `testing/routes/test_two_tabs.py`.

## test_rebuild_summary_ui.py

Fenster „Was sich geändert hat“ nach dem Rebuild (Martin, 2026-12-06), 17
Prüfungen: Dauer; „Einmal erlauben“ lädt die Versionen ins selbe Fenster; erscheint nach dem Schließen des erfolgreichen Monitors; ohne
Freigabe nur Download und Bau samt Freigabe-Knöpfen, mit Freigabe deine
Programme, Kernel, Rest eingeklappt; pro Lauf nur einmal; „Künftig nicht
mehr anzeigen“ schaltet die Einstellung aus, danach kein Fenster mehr;
Schalter im Monitor und in der Administration auf dieselbe Einstellung.
Füllt die Daten des Laufs direkt (kein echter Rebuild, `diff-closures` und
`nix derivation show` ersetzt). Standard-Profil, Port 8855. Gegenstück ohne
Browser: `testing/routes/test_rebuild_summary.py`.

## test_flake_guide_ui.py

Fremde flake.nix (Martin, 2026-12-06), 9 Prüfungen: eine flake.nix mit
`@inputs` im outputs-Kopf öffnet im Textmodus, links stehen Grund in Worten
und der Link „Wie wird diese flake.nix panel-fähig?“ auf
`/help#k4-flake-panel`; bei einem Syntaxfehler kein Link. Nimmt das
Beispiel aus der Hilfe als Grundlage. Legt Config und XDG selbst an,
Port 8857. Gegenstück ohne Browser: `testing/routes/test_flake_panel_guide.py`.

## test_kernel_choice_ui.py

Kernel-Auswahl im Abschnitt Boot (Martin, 2026-12-12), 25 Prüfungen:
„Neuester“ aus der Datei steht nach dem Laden in der Auswahl; „Manuell“
blendet das Feld ein, 6.12 erscheint in der Vorschau als
`linuxPackages_6_12`; eine falsche Schreibweise wird rot und nicht
geschrieben; Speichern und Neuladen behalten `linuxPackages_zen`; setzt ein
Nix-Brick den Kernel, ist die Auswahl gesperrt und der Hinweis sichtbar.
Legt Config und XDG selbst an, Port 8812. Gegenstück ohne Browser:
`testing/routes/test_kernel_choice.py`.

## test_multi_desktop_ui.py

Mehrere Desktop-Umgebungen im Abschnitt Desktop (Martin, 2026-12-15), 31
Prüfungen: GNOME aus der Datei, Liste verborgen; „Mehrere …“ hakt GNOME an
und belegt GDM vor; KDE dazu blendet die SSH-Passwortabfrage ein, ohne Wahl
kein `askPassword` in der Vorschau, mit KDE die ksshaskpass-Zeile; ein von
Hand gewählter Anmeldebildschirm bleibt beim Ändern der Liste; Speichern
schreibt `#f4`, Neuladen zeigt alles wieder; zurück auf eine Umgebung gibt
`#f2`; i3 + Sway mit „Keiner“ schreibt LightDM aus. Legt Config und XDG
selbst an, Port 8858. Gegenstück ohne Browser:
`testing/routes/test_multi_desktop.py`.

## test_pro_mode_ui.py

Profi-Modus (Martin, 2026-12-15), 24 Prüfungen: mit `panel_default` "x"
fehlen linke Spalte und Panel-Schalter, die `#p`-Datei steht im Texteditor,
der Inhaltsbereich ist fast fensterbreit; ein gespeicherter Syntaxfehler
zeigt eine schmale Zeile über dem Editor mit Zeilennummer und eigenem Text
(kein „rechts beheben“), repariert verschwindet sie und `#p` bleibt in der
Datei; in den Einstellungen steht die Auswahl auf Profi, Panel zeigt Spalte,
Formular und Schalter wieder, zurück auf Profi blendet sie aus; die
Importfrage hat vier Knöpfe, Textmodus vorgewählt. Legt Config und XDG
selbst an, Port 8859. Gegenstück ohne Browser: `testing/routes/test_pro_mode.py`.

## test_brick_new_opens.py

Neuer Brick öffnet sofort seinen Editor (2026-12-18), 21 Prüfungen: nach dem
Einfügen in configuration.nix (TAIL und SERV) und in home/martin.nix sind
Abschnitt und Brick aufgeklappt, der Editor ist offen, im sichtbaren Bereich
und hat den Fokus; Abbrechen schließt ihn, der Brick bleibt. Profil
`standard`, Port 8815.

## test_option_complete_ui.py

Vorschläge beim Tippen (Optionsinfo Stufe 2, 2026-12-18), 73 Prüfungen:
was getippt wird (Präfix, Teilname, Wert-Seite, Zeichenkette, Kommentar,
`{ … }`-Block, HM-Benutzer); im Brick-Editor Tab (Gruppe `name.` und die
Liste geht weiter, Option `name = true;` mit markiertem Wert), Enter ohne
Auswahl = neue Zeile, ↓ + Enter, Esc schließt nur die Liste, kein Doppel
vor `=`, Wert in Anführungszeichen innen markiert, F1 schließt die Liste,
ausgeschaltet keine Liste; nur Wortanfang, Wortmitte ab drei Zeichen; Tab
ohne Liste rückt ein (mehrere Zeilen: jede, Rückgängig geht), Esc + Tab
verlässt den Editor; Tab bei markiertem eingesetztem Wert springt hinter
das `;`, Markierung wird nie gelöscht, Strg+Leertaste zeigt die Liste ohne
Tippen; neuer Brick leer mit Platzhalter; Fenster „Tastenkürzel“ im Hilfe-Menü mit drei offenen,
einklappbaren Rubriken. Die Optionsliste kommt aus einem nachgebildeten
`nix eval`. Profil `standard`, Port 8816.

## test_option_build_ui.py

Optionsliste im Hintergrund (VM-Fund 2026-12-18: pro Buchstabe ein
Wartefenster, nie eine Liste), 14 Prüfungen: HM-Datei und configuration.nix
mit langsamem `nix eval` – kein Wartefenster, Fokus und Getipptes bleiben,
„wird erstellt“ und „bereit“ je einmal unten rechts, nix einmal, danach
Vorschläge; gescheiterte Erstellung: Fehlermeldung einmal, kein neuer
Versuch. Scheitert auf 374e0d8 mit 6 Fehlern. Profil `standard`, Port 8818.

## test_nico_gone.py

NiCo von außen beendet (VM-Test Martin 2026-12-20: nach „NiCo beenden“ in
NiCo Tray blieb die Seite stehen, als liefe NiCo noch), 14 Prüfungen:
Passwortfenster meldet „wartet auf dich“ und nimmt es beim Abbrechen zurück;
solange NiCo antwortet, keine Meldung; angekündigtes Beenden (wie aus NiCo Tray,
`server._quit_at`) → nach höchstens etwa 5 s dieselbe Meldung wie nach ⏻,
auch nachdem NiCo weg ist kein Absturz-Text; NiCo ohne Ankündigung weg
(Absturz) → nach höchstens etwa 10 s „antwortet nicht mehr“; NiCo wieder
gestartet → die Seite lädt sich selbst neu; beim Neustart aus der Seite
(`nicoLeaving`) keine der beiden Meldungen. NiCo läuft als anhaltbarer
Server (`werkzeug.serving.make_server`). Standard-Profil, Port 8861.
Gegenstück ohne Browser: `testing/routes/test_shutdown_guard.py`, Gruppen 6–7.

## test_textmode_rebuild.py

Rebuild und Dry-Run mit `configuration.nix` im Textmodus (VM-Test Martin
2026-12-20: Formular beim Laden nicht geladen, `_autoSave` antwortete „nicht
gespeichert“, Rebuild und Flake-Update endeten still nach „Datei
gespeichert.“; seit Juli im Code), 7 Prüfungen: Textmodus nach Neuladen,
Formular nicht geladen; Rebuild und Dry-Run kommen bis zum Validator-Fenster
ohne Fehlermeldung; „Flake anlegen“ braucht das Formular und sagt
`ERR_FORM_NOT_LOADED`. Scheitert auf 94b48ee mit 3 Fehlern. Standard-Profil,
Port 8862.

## test_rebuild_logs_ui.py

Rebuild-Logs (Log-Archiv, manifest 0.31.0 Teil 1, 2026-12-20), 12 Prüfungen:
leeres Archiv zeigt den Hinweis; NixOS-Aktionen → „Rebuild-Logs“ listet
neueste zuerst mit ✓/✗, Modus, Host, Datum und Größe, Zeilen wie in der
Zeitmaschine (`rollback-item`); „Anzeigen“ öffnet das Log im Betrachter,
Titel mit Datum; der Schalter „Rebuild-Log immer schreiben“ ist weg.
`SHOT=<pfad>` speichert ein Bildschirmfoto der Liste. Standard-Profil, Port
8863. Gegenstück ohne Browser: `testing/routes/test_rebuild_logs.py`.

## test_auto_upgrade_ui.py

Updates vom Remote-Repository im Panel (manifest 0.31.0 Teil 2a,
2026-12-20), 20 Prüfungen: Nix & System – Schalter aus, Unteroptionen
verborgen; an: Art „boot“ und „Ohne Passwort starten“ an, Hinweis auf das
Fehlende mit dem Weg zum Symlink in den Wörtern der Sprachdatei; Speichern
schreibt `system.autoUpgrade`, Timer-Sperre, `nico-activate` und die
Regeldatei, `switch` ohne Passwort-Schalter lässt beide weg; nach dem Neuladen
stehen die Werte wieder im Formular. Eigene Wegwerf-Config, Port 8864.

## test_gnome_indicator_ui.py

GNOME-Hinweis „AppIndicator hinzufügen“ im Desktop-Abschnitt (manifest N5,
2026-12-21), 17 Prüfungen: GNOME ohne Updates vom Remote-Repository kein
Hinweis; mit Updates Hinweis, ⓘ und Knopf in den Wörtern der Sprachdatei;
Klick trägt `gnomeExtensions.appindicator` in die Programmliste ein, Text
„Hinzugefügt …“, Knopf weg; Speichern schreibt das Paket, nach dem Neuladen
kein Hinweis; Paket entfernen → Hinweis wieder da, KDE → weg, „Mehrere …“
mit GNOME → da, Updates aus → weg. Eigene Wegwerf-Config, Port 8865.

## test_write_push_ui.py

„Sicherungspunkt anlegen & hochladen“ im Fenster „Sicherungspunkt (Commit)“
(Martin 2026-12-21), 7 Prüfungen: mit Remote, Abgleich an und automatischem
Hochladen aus ist der Knopf da (Text wie nach dem Rebuild); der Klick legt
den Sicherungspunkt mit Bezeichnung an und lädt ihn ins Remote; mit
automatischem Hochladen, ohne Abgleich und ohne Remote ist er weg. Eigene
Wegwerf-Config mit lokalem Remote (bare), Port 8866.

test_nico_gone.py prüft seit 2026-12-21 zusätzlich: Das beendete NiCo
antwortet noch einige Sekunden – die Seite lädt dann nicht neu (das führte in
den Einrichtungsassistenten); fehlt NiCo beim Start der Seite, kommt
„antwortet nicht mehr“ statt des Assistenten.

## test_poweroff_ui.py

„Nach dem Rebuild herunterfahren“ im Rebuild-Fenster (manifest N5b,
2026-12-21), 12 Prüfungen: bei laufendem Rebuild ist der Schalter da (Text und
ⓘ aus der Sprachdatei, aus); Einschalten setzt den Wunsch am Job; nach dem
Erfolg wird das Herunterfahren angefragt (Attrappe), die Meldung steht im
Fenster, der Schalter ist weg; nach einem Fehlschlag kein Herunterfahren,
eigene Meldung. Rebuild als Job mit Attrappen-Ausgabe im selben Prozess.
Eigene Wegwerf-Config, Port 8867. Gegenstück ohne Browser:
`testing/routes/test_poweroff.py`.

## test_switch_click_ui.py

Schalter mit ⓘ lassen sich anklicken (Martin, 2026-12-21), 8 Prüfungen: jede
Beschriftung mit ⓘ gehört zu ihrem Feld statt zum ⓘ (auch verborgene wie im
Rebuild-Fenster); echter Mausklick auf jeden sichtbaren Schalter mit ⓘ legt
ihn um, ohne Infofenster; Klick aufs ⓘ öffnet das Fenster und lässt den
Schalter; eine später eingefügte Zeile wird ebenso verbunden. Scheitert ohne
den Fix mit 5 Fehlern (50 betroffene Schalter). Wegwerf-Config von
make_test_config.py, Port 8868.
