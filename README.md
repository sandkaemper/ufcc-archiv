# UFCC-Archiv

Private Sicherung der **Unofficial Football Club Championship (UFCC)** von
[stevesfootballstats.uk](https://www.stevesfootballstats.uk/unofficial_football_club_championship_ufcc.html),
inklusive der englischen (gesamt und Tier 1 bis 5), schottischen, Kriegs- und WM-Versionen.

Eine GitHub Action ruft die Seiten **täglich** ab und committet nur, wenn sich
tatsächlich etwas geändert hat. Die Git-Historie ist damit gleichzeitig ein
Änderungsprotokoll.

## Inhalt

| Ordner | Inhalt |
| --- | --- |
| `data/results/<version>.csv` | Alle Titelspiele einer Version: Spiel-Nr., Datum (ISO und Original), Heim, Ergebnis, Gast, Wettbewerb, Ort, Quellseite |
| `data/reigns/<version>.csv` | Alle Regentschaften: Champion, gewonnen am/von, verloren am/an, Tage, Titelspiele, Verteidigungen |
| `data/reigns/<version>_clubs.csv` | Je Verein: Anzahl Regentschaften, Tage als Champion gesamt, längste Regentschaft |
| `data/standings/<seite>.csv` | Punktetabellen (Tabelle, Platz, Verein, Punkte); `table` unterscheidet mehrere Tabellen einer Seite |
| `raw/<seite>.html` | Unveränderte Originalseiten, falls der Parser mal danebenliegt |
| `meta/summary.json` | Aktuelle Titelträger, letztes Spiel je Version, Anzahl Spiele |
| `meta/pages.json` | Alle gesicherten Seiten mit Zeitpunkt der letzten Änderung |

Versionen: `world_club`, `english`, `english_tier1` … `english_tier5`, `scottish`, `wartime`, `world_cup`.

## Wie es funktioniert

- `scraper/ufcc_scraper.py` startet auf der UFCC-Hauptseite und folgt allen
  Links auf UFCC-Unterseiten. Neue Jahrzehnt-Seiten (z. B. „2030 – 2040“) werden
  so automatisch mitgenommen.
- Ergebniszeilen werden am Muster *Nummer, Datum, …, Ergebnis, …* erkannt, nicht
  an festen Spaltenpositionen. Das macht den Parser robust gegen kleine
  Layout-Änderungen.
- Erkennt der Parser plötzlich deutlich weniger Spiele als vorher, überschreibt er
  die CSV nicht, sichert aber das Roh-HTML und lässt den Lauf fehlschlagen. GitHub
  schickt dann eine Benachrichtigung.
- Geänderte Seiten werden zusätzlich bei der Wayback Machine (archive.org) gesichert.

## Manuell starten

Reiter **Actions** → „UFCC-Daten aktualisieren“ → **Run workflow**.

Lokal:

```bash
pip install -r requirements.txt
python scraper/ufcc_scraper.py
```

Alle Daten stammen von Steve (stevesfootballstats.uk); dieses Repo ist nur eine private Sicherungskopie.

## Hinweise zu den Daten

- Die Regentschaften werden aus den Ergebnislisten berechnet: Champion nach einem Spiel ist der Verein, der auch im nächsten Titelspiel antritt; sonst entscheidet das Ergebnis. Kleine Schreibvarianten („Bayern Munich“/„FC Bayern Munich“, Tippfehler) werden zusammengeführt. `uncertain = ja` markiert Fälle, in denen das nicht eindeutig war. Die Tage der laufenden Regentschaft zählen bis zum letzten Titelspiel.

- Kampflose Spiele (`w/o`), unbestätigte oder offene Ergebnisse (`tbc`) sind enthalten; `date` ist dann ggf. leer, `date_raw` zeigt den Originaltext.
- Lücken in der Spielnummerierung (z. B. englische Version 1238–1282, Tier 5 440–739) gibt es so auch auf der Website selbst.
- Neu auswerten ohne erneuten Abruf: `python scraper/ufcc_scraper.py --offline`
