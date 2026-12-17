#!/usr/bin/env python3
"""Sichert die Unofficial Football Club Championship (UFCC) von stevesfootballstats.uk.

Ablauf:
  1. Startseite laden und alle verlinkten UFCC-Unterseiten finden (rekursiv,
     damit z. B. eine neue Seite "2030 - 2040" automatisch dazukommt).
  2. Jede Seite als Roh-HTML unter raw/ ablegen (nur wenn sich der sichtbare
     Inhalt geändert hat, damit Zähler o. Ä. keine Schein-Änderungen erzeugen).
  3. Ergebnistabellen (Spiel-Nr., Datum, Heim, Ergebnis, Gast, Wettbewerb, Ort)
     und Punktetabellen (Platz, Verein, Punkte) als CSV unter data/ schreiben.
  4. Metadaten als JSON unter meta/ schreiben.

Plausibilitätsprüfung: Schrumpft die Zahl der erkannten Spiele einer Version
deutlich, werden die CSVs dieser Version nicht überschrieben und das Skript
endet mit Fehlercode 1 (GitHub schickt dann eine Mail). Das Roh-HTML wird
trotzdem gesichert.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

import reigns as reign_calc

BASE = "https://www.stevesfootballstats.uk/"
START = BASE + "unofficial_football_club_championship_ufcc.html"
HOST = "stevesfootballstats.uk"

# Dateinamen, die zur UFCC-Familie gehören.
PAGE_PATTERN = re.compile(
    r"(ufcc|eufcc|sufcc|ufc_|unofficial|1915_to|1939_to)", re.IGNORECASE
)
MAX_DEPTH = 2
DELAY_SECONDS = 1.0
USER_AGENT = (
    "Mozilla/5.0 (compatible; ufcc-archiv/1.0; private backup copy, one request per page per day)"
)

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "raw"
DATA_DIR = ROOT / "data"
META_DIR = ROOT / "meta"

RESULT_FIELDS = [
    "version", "match_no", "date", "date_raw", "home", "score", "away",
    "competition", "venue", "extra", "source_page",
]
STANDING_FIELDS = ["table", "position", "club", "points"]

# Ergebnis oder Sonderfälle wie kampflos (w/o), Spielabbruch, Wertung
SCORE_LIKE_RE = re.compile(
    r"^(\d+\s*[-–a:]\s*\d+|w/?o\b|walk ?over|scr\b|void\b|abd\b|abandoned|awarded"
    r"|tbc\b|score unverified|score unknown|postponed|p-p\b)", re.IGNORECASE
)
DATE_LIKE_RE = re.compile(r"\b(18|19|20)\d{2}\b|not played|tbc|unknown", re.IGNORECASE)
DATE_RE = re.compile(r"^(\d{1,2})\s*[/.]\s*(\d{1,2})\s*[/.]\s*(\d{4})$")
INT_RE = re.compile(r"^\d+$")
SHRINK_TOLERANCE = 0.9  # weniger als 90 % der bisherigen Spiele => Alarm


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def classify(page: str) -> str:
    """Ordnet eine Seite einer Meisterschafts-Version zu."""
    p = page.lower()
    if "1915_to" in p or "1939_to" in p:
        return "wartime"
    if "world_cup" in p:
        return "world_cup"
    if p.startswith("sufcc") or "scottish" in p:
        return "scottish"
    m = re.search(r"(\d)(?:st|nd|rd|th)_tier|tier_(\d)", p)
    if m:
        return f"english_tier{m.group(1) or m.group(2)}"
    if "eufcc" in p or "english" in p:
        return "english"
    return "world_club"


# --------------------------------------------------------------------------
# Abruf
# --------------------------------------------------------------------------

def fetch(session: requests.Session, url: str) -> str | None:
    for attempt in range(3):
        try:
            r = session.get(url, timeout=60)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            r.encoding = r.apparent_encoding if not r.encoding or r.encoding.lower() == "iso-8859-1" else r.encoding
            return r.text
        except requests.RequestException as exc:
            print(f"  Fehler bei {url}: {exc} (Versuch {attempt + 1})", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    return None


def page_name(url: str) -> str:
    return Path(urlparse(url).path).name or "index.html"


def discover_links(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"]).split("#")[0].split("?")[0]
        parsed = urlparse(url)
        if not parsed.netloc.endswith(HOST) or not parsed.path.endswith(".html"):
            continue
        if PAGE_PATTERN.search(Path(parsed.path).name):
            out.append(BASE + Path(parsed.path).name)
    return out


def crawl(session: requests.Session) -> dict[str, str]:
    pages: dict[str, str] = {}
    queue = [(START, 0)]
    seen = {START}
    while queue:
        url, depth = queue.pop(0)
        print(f"Lade {url}")
        html = fetch(session, url)
        time.sleep(DELAY_SECONDS)
        if html is None:
            continue
        pages[page_name(url)] = html
        if depth >= MAX_DEPTH:
            continue
        for link in discover_links(html, url):
            if link not in seen:
                seen.add(link)
                queue.append((link, depth + 1))
    return pages


# --------------------------------------------------------------------------
# Auswertung
# --------------------------------------------------------------------------

def direct_cells(tr) -> list[str] | None:
    """Text der direkten Zellen einer Zeile; None, wenn eine Zelle eine
    verschachtelte Tabelle enthält (deren Zeilen werden separat besucht)."""
    cells = tr.find_all(["td", "th"], recursive=False)
    if any(c.find("table") for c in cells):
        return None
    return [cell_text(c) for c in cells]


def cell_text(cell) -> str:
    """Zelltext ohne künstliche Leerzeichen zwischen Inline-Elementen
    (z. B. '<a>514</a>1' => '5141'), aber mit Leerzeichen für Zeilenumbrüche."""
    parts = []
    for node in cell.descendants:
        if isinstance(node, str):
            parts.append(node)
        elif node.name in ("br", "p", "div", "li"):
            parts.append(" ")
    return norm("".join(parts))


def table_has_competition(table) -> bool:
    for tr in table.find_all("tr"):
        cells = direct_cells(tr)
        if not cells:
            continue
        joined = " ".join(cells).lower()
        if "score" in joined or "date" in joined:
            return "competition" in joined or "stage" in joined
    return True


def parse_date(raw: str) -> str:
    m = DATE_RE.match(raw)
    if not m:
        cleaned = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", raw)
        for fmt in ("%d %B %Y", "%d %b %Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(cleaned, fmt).date().isoformat()
            except ValueError:
                pass
        return ""
    d, mth, y = (int(x) for x in m.groups())
    try:
        return datetime(y, mth, d).date().isoformat()
    except ValueError:
        return ""


def parse_results(soup: BeautifulSoup, page: str, version: str) -> list[dict]:
    rows = []
    for table in soup.find_all("table"):
        has_comp = None
        for tr in table.find_all("tr"):
            cells = direct_cells(tr)
            if not cells:
                continue
            filled = [c for c in cells if c]
            if len(filled) < 4 or not INT_RE.match(filled[0]):
                continue
            score_idx = next((i for i, c in enumerate(filled[2:], 2) if SCORE_LIKE_RE.match(c)), None)
            if score_idx is None or score_idx + 1 >= len(filled):
                continue
            if DATE_LIKE_RE.search(filled[1]):
                date_raw, home_cells = filled[1], filled[2:score_idx]
            else:  # Datum fehlt (z. B. bei kampflosen Spielen)
                date_raw, home_cells = "", filled[1:score_idx]
            if not home_cells:
                continue
            if has_comp is None:
                has_comp = table_has_competition(table)
            rest = filled[score_idx + 2:]
            competition, venue, extra = "", "", ""
            if has_comp:
                competition = rest[0] if len(rest) > 0 else ""
                venue = rest[1] if len(rest) > 1 else ""
                extra = " | ".join(rest[2:])
            else:
                venue = rest[0] if rest else ""
                extra = " | ".join(rest[1:])
            rows.append({
                "version": version,
                "match_no": int(filled[0]),
                "date": parse_date(date_raw),
                "date_raw": date_raw,
                "home": " ".join(home_cells),
                "score": filled[score_idx],
                "away": filled[score_idx + 1],
                "competition": competition,
                "venue": venue,
                "extra": extra,
                "source_page": page,
            })
    # Doppelte Zeilen (durch verschachtelte Tabellen) entfernen
    unique, seen = [], set()
    for r in rows:
        key = (r["match_no"], r["date_raw"], r["home"], r["score"], r["away"])
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def parse_standings(soup: BeautifulSoup) -> list[dict]:
    """Punktetabellen: Zeilen mit (Platz, Verein, Punkte)-Gruppen, oft zwei pro Zeile.
    Mehrere Tabellen auf einer Seite (z. B. UFCC und EUFCC auf der Startseite)
    werden über die Spalte 'table' unterschieden."""
    out = []
    table_no = 0
    for table in soup.find_all("table"):
        if table.find("table"):
            continue  # nur innerste Tabellen
        header_text = norm(table.get_text(" ")).lower()
        if "points" not in header_text or "position" not in header_text:
            continue
        table_no += 1
        seen = set()
        for tr in table.find_all("tr"):
            cells = direct_cells(tr)
            if not cells:
                continue
            filled = [c for c in cells if c]
            i = 0
            while i + 2 < len(filled):
                pos, club, pts = filled[i], filled[i + 1], filled[i + 2]
                if INT_RE.match(pos) and not INT_RE.match(club) and INT_RE.match(pts):
                    if (int(pos), club) not in seen:
                        seen.add((int(pos), club))
                        out.append({"table": table_no, "position": int(pos), "club": club, "points": int(pts)})
                    i += 3
                else:
                    i += 1
    return sorted(out, key=lambda r: (r["table"], r["position"], r["club"]))


def current_champions(soup: BeautifulSoup) -> list[dict]:
    """Best effort: Text direkt nach 'Current champion:' auf der Startseite."""
    lines = [norm(x) for x in soup.get_text("\n").split("\n")]
    lines = [x for x in lines if x]
    out = []
    section = ""
    for i, line in enumerate(lines):
        if "version" in line.lower() or "(#" in line:
            section = line
        if line.lower().startswith("current champion"):
            after = line.split(":", 1)[1].strip() if ":" in line else ""
            name = after or (lines[i + 1] if i + 1 < len(lines) else "")
            if name.lower() in {"position", "club", "top 10"}:
                name = ""  # Titelträger nur als Bild/Logo angegeben
            out.append({"section": section, "champion": name})
    return out


def visible_text_hash(soup: BeautifulSoup) -> str:
    for tag in soup(["script", "style", "noscript", "iframe"]):
        tag.decompose()
    text = norm(soup.get_text(" "))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# Schreiben
# --------------------------------------------------------------------------

def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def count_csv_rows(path: Path) -> int:
    if not path.exists():
        return 0
    with path.open(encoding="utf-8") as f:
        return max(sum(1 for _ in f) - 1, 0)


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def main() -> int:
    if "--offline" in sys.argv:
        # Nur neu auswerten, ohne Abruf: nutzt die gesicherten Seiten in raw/
        pages = {p.name: p.read_text(encoding="utf-8") for p in sorted(RAW_DIR.glob("*.html"))}
    else:
        session = requests.Session()
        session.headers["User-Agent"] = USER_AGENT
        pages = crawl(session)
    if START.rsplit("/", 1)[1] not in pages:
        print("Startseite nicht erreichbar, breche ab.", file=sys.stderr)
        return 1

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    old_pages = load_json(META_DIR / "pages.json", {})
    pages_meta: dict[str, dict] = {}
    results_by_version: dict[str, list[dict]] = defaultdict(list)
    alerts: list[str] = []
    champions: list[dict] = []

    for name, html in sorted(pages.items()):
        version = classify(name)
        soup = BeautifulSoup(html, "lxml")
        results = parse_results(soup, name, version)
        standings = parse_standings(soup)
        if name == page_name(START):
            champions = current_champions(soup)
        text_hash = visible_text_hash(BeautifulSoup(html, "lxml"))

        old = old_pages.get(name, {})
        raw_path = RAW_DIR / name
        changed = old.get("text_sha256") != text_hash or not raw_path.exists()
        if changed:
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_text(html, encoding="utf-8")

        if standings:
            write_csv(DATA_DIR / "standings" / name.replace(".html", ".csv"), STANDING_FIELDS, standings)
        results_by_version[version].extend(results)

        pages_meta[name] = {
            "url": BASE + name,
            "version": version,
            "results": len(results),
            "standings": len(standings),
            "text_sha256": text_hash,
            "last_changed": now if changed else old.get("last_changed", now),
        }

    # Seiten, die auf der Website verschwunden sind, im Archiv behalten und markieren
    for name, old in old_pages.items():
        if name not in pages_meta:
            pages_meta[name] = {**old, "missing_since": old.get("missing_since", now)}

    summary_versions = {}
    for version, rows in sorted(results_by_version.items()):
        rows.sort(key=lambda r: (r["match_no"], r["source_page"]))
        path = DATA_DIR / "results" / f"{version}.csv"
        before = count_csv_rows(path)
        if before and len(rows) < before * SHRINK_TOLERANCE:
            alerts.append(f"{version}: nur {len(rows)} statt bisher {before} Spiele erkannt, CSV nicht überschrieben")
            continue
        write_csv(path, RESULT_FIELDS, rows)
        reigns, _ = reign_calc.compute(rows) if rows else ([], {})
        write_csv(DATA_DIR / "reigns" / f"{version}.csv", reign_calc.REIGN_FIELDS, reigns)
        write_csv(DATA_DIR / "reigns" / f"{version}_clubs.csv", reign_calc.CLUB_FIELDS, reign_calc.club_summary(reigns))
        current = reigns[-1] if reigns else {}
        last = rows[-1] if rows else {}
        summary_versions[version] = {
            "matches": len(rows),
            "reigns": len(reigns),
            "current_champion": current.get("champion"),
            "champion_since": current.get("won_on"),
            "last_match_no": last.get("match_no"),
            "last_match_date": last.get("date") or last.get("date_raw"),
            "last_match": f'{last.get("home")} {last.get("score")} {last.get("away")}' if last else None,
        }

    META_DIR.mkdir(parents=True, exist_ok=True)
    (META_DIR / "pages.json").write_text(
        json.dumps(pages_meta, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    old_summary = load_json(META_DIR / "summary.json", {})
    summary = {
        "source": START,
        "pages": len(pages),
        "current_champions": champions,
        "versions": summary_versions or old_summary.get("versions", {}),
    }
    # Zeitstempel nur ändern, wenn sich inhaltlich etwas geändert hat
    comparable_old = {k: v for k, v in old_summary.items() if k != "data_changed_at"}
    summary["data_changed_at"] = old_summary.get("data_changed_at", now) if comparable_old == summary else now
    (META_DIR / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    changed_pages = [n for n, m in pages_meta.items() if m.get("last_changed") == now]
    (META_DIR / "changed_pages.txt").write_text("\n".join(changed_pages) + ("\n" if changed_pages else ""), encoding="utf-8")

    print(f"{len(pages)} Seiten, geändert: {len(changed_pages)}")
    for v, s in summary_versions.items():
        print(f"  {v}: {s['matches']} Spiele, zuletzt {s['last_match_date']} {s['last_match']}")
    if alerts:
        print("WARNUNG:\n  " + "\n  ".join(alerts), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
