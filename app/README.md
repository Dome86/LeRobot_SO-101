# POC Maschinenbeschickung – Bedien-App (Demo-Modus)

Bedienoberfläche für den SO-ARM101, bedient vom iPad. In dieser Stufe
läuft ein **simulierter Arm**. Der echte Arm und das KI-Modell werden
später in `controllers.py` angebunden; die Oberfläche bleibt dabei
unverändert.

## Starten

Einmalig, in der LeRobot-Umgebung:

```bash
source ~/miniforge3/bin/activate lerobot
cd app
pip install -r requirements.txt
```

Jedes Mal:

```bash
source ~/miniforge3/bin/activate lerobot
cd app
./start.sh
```

Beim ersten Start fragt macOS, ob eingehende Netzwerkverbindungen
erlaubt sind. Mit „Erlauben" bestätigen, sonst erreicht das iPad die
App nicht.

## Öffnen

- **Am Mac:** <http://localhost:8000>
- **Am iPad** (gleiches WLAN): `http://NAME.local:8000` oder
  `http://IP-ADRESSE:8000`. Name: `scutil --get LocalHostName`,
  Adresse: `ipconfig getifaddr en0`.
- **Als App auf dem iPad:** in Safari „Teilen" → „Zum Home-Bildschirm".

## Auf eine neue Version aktualisieren

```bash
git pull
```

Danach den Steuerdienst neu starten (`Ctrl + C`, dann `./start.sh`).
Das Protokoll in `data/` und ein eigenes Logo sind nicht Teil des
Repositories und bleiben dabei erhalten.

## Eigenes Logo

Oben rechts erscheint ein Logo, wenn in `static/` eine Datei
`logo.svg`, `logo.webp`, `logo.png` oder `logo.jpg` liegt. Ohne Datei
bleibt die Stelle leer. Logo-Dateien werden nicht ins Repository
übernommen.

## Bereiche

### Bedienen

1. Aufgabe antippen und Betriebsart wählen.
2. **Einzellauf:** Der Arm führt die Aufgabe einmal aus. Danach fragt
   die App, ob das Teil abgelegt wurde. Die Antwort landet im Protokoll.
3. **Automatik:** Der Arm legt Teil für Teil ab. Nach jedem Lauf
   entscheidet eine automatische Prüfung über Erfolg oder Fehlgriff.
   Die Automatik endet mit „Stopp" oder hält nach 3 Fehlgriffen in
   Folge mit einer Störung an, die quittiert werden muss.
4. „Stopp" bricht jederzeit ab. Abgebrochene Läufe zählen nicht in die
   Erfolgsquote.

### Auswertung

Kennzahlen, gleitende Erfolgsquote, Verteilung der Ergebnisse und die
letzten Läufe, wahlweise für alle Aufgaben oder eine einzelne. Im
Diagramm lassen sich einzelne Läufe mit dem Finger oder den
Pfeiltasten ablesen. „Protokoll laden" liefert alle Läufe als CSV.

## Was im Demo-Modus simuliert ist

- Der Arm und sein Greiferfolg (er greift absichtlich gelegentlich daneben).
- Die automatische Prüfung der Automatik: Sie kennt das Ergebnis der
  Simulation. Am echten Arm muss diese Prüfung erst gebaut und gegen
  Handbewertungen bestätigt werden, bevor die Automatik freigegeben wird.
- Die Wartezeit auf das nächste Teil (fest 1,5 Sekunden).

## Dateien

| Datei | Zweck |
|---|---|
| `app.py` | Steuerdienst: Zustände, Einzellauf, Automatik, Protokoll |
| `controllers.py` | Ansteuerung des Arms: `DemoController` (fertig), `LeRobotController` (Platzhalter) |
| `tasks.json` | Aufgabenliste. Neuer Eintrag = neue Kachel |
| `static/index.html` | Oberfläche |
| `static/logo.*` | Optionales Logo, nur lokal |
| `data/runs.jsonl` | Protokoll aller Läufe (entsteht beim ersten Lauf) |

## Eine Aufgabe ergänzen

In `tasks.json` einen Eintrag hinzufügen und den Steuerdienst neu starten:

```json
{
  "id": "eindeutiger-name",
  "name": "Text auf der Kachel",
  "object": { "shape": "plate", "color": "#AEB8C4" },
  "target": "kiste",
  "policy_path": null,
  "demo": { "duration_s": 9, "success_rate": 0.85 }
}
```

`shape` ist `ball` oder `plate`, `target` ist `kiste` oder `palette`.
`policy_path` bleibt leer, bis ein trainiertes Modell für die Aufgabe
existiert. Die `id` einer Aufgabe nicht mehr ändern, sobald Läufe dazu
im Protokoll stehen.

Einstellungen der Automatik stehen oben in `app.py`
(`AUTO_PAUSE_S`, `AUTO_MAX_FAILS`).

## Wichtig zum Stopp-Knopf

Der Stopp in der App ist ein Software-Stopp und kein Not-Halt. Er
hängt von WLAN, Browser und Steuerdienst ab. Für den echten Arm gehört
zusätzlich ein Schalter in die Stromversorgung des Follower-Arms, der
unabhängig von der Software trennt.

## Noch nicht enthalten

- Anbindung des echten Arms und der Kameras (`LeRobotController`)
- Ausführen eines trainierten Modells
- Echte automatische Prüfung und Erkennung, dass ein Teil bereitliegt
- Automatischer Start beim Einschalten des Rechners
- Zugriffsschutz: Jedes Gerät im selben WLAN kann die App bedienen
