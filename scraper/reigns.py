"""Leitet aus den Ergebnislisten die Titelträger und Titelwechsel ab.

Regel der UFCC: Wer den Titelträger schlägt, ist neuer Titelträger; bei einem
Unentschieden bleibt der Titel beim bisherigen Halter.

Weil die Website die Seiten (Heim/Gast) nicht als "Champion/Herausforderer"
kennzeichnet und Vereinsnamen leicht variieren ("Bayern Munich" vs.
"FC Bayern Munich"), wird der Champion nach Spiel i so bestimmt:
  1. Der Verein aus Spiel i, der auch in Spiel i+1 spielt, ist der Champion.
  2. Spielen beide (Wiederholungsspiel) oder keiner mit, entscheidet das Ergebnis.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
from collections import Counter
from datetime import date

STOPWORDS = {
    "fc", "afc", "cf", "sc", "ac", "as", "fk", "sk", "sv", "vfb", "vfl", "tsg", "cd",
    "ud", "sd", "rc", "rcd", "ogc", "losc", "us", "ss", "ssc", "acf", "nk", "hnk",
    "the", "club", "football", "de", "of", "and", "&", "1", "b", "*",
}


@lru_cache(maxsize=None)
def tokens(name: str) -> frozenset[str]:
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    n = re.sub(r"\(.*?\)", " ", n)
    words = re.findall(r"[a-z0-9']+", n)
    sig = {w for w in words if w not in STOPWORDS and not re.fullmatch(r"\d{2,4}", w)}
    return frozenset(sig or words)


@lru_cache(maxsize=None)
def same_club(a: str, b: str) -> bool:
    if not a or not b:
        return False
    ta, tb = tokens(a), tokens(b)
    if ta == tb:
        return True
    # Tippfehler auf der Website ("West Browmich Albion", "Aston Villla")
    ja, jb = " ".join(sorted(ta)), " ".join(sorted(tb))
    if min(len(ja), len(jb)) >= 5 and SequenceMatcher(None, ja, jb).ratio() >= 0.9:
        return True
    smaller, larger = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    # Teilmenge nur bei mindestens zwei Wörtern, sonst wäre 'Rangers' = 'Queen's Park Rangers'
    return len(smaller) >= 2 and smaller <= larger


def winner_side(score: str) -> str | None:
    """'home', 'away', 'draw' oder None (unbekannt)."""
    s = score.lower()
    pens = re.search(r"(\d+)\s*[-–]\s*(\d+)\s*(?:on\s*)?pen", s) or re.search(r"pens?\.?\s*(\d+)\s*[-–]\s*(\d+)", s)
    m = re.match(r"\s*(\d+)\s*[-–a:]\s*(\d+)", s)
    if not m:
        return None
    h, a = int(m.group(1)), int(m.group(2))
    if h == a and pens:
        h, a = int(pens.group(1)), int(pens.group(2))
    return "home" if h > a else "away" if a > h else "draw"


def to_date(iso: str) -> date | None:
    try:
        return date.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def champions_per_match(matches: list[dict]) -> list[tuple[str, str]]:
    """Liefert für jedes Spiel (Champion danach, Methode)."""
    out: list[tuple[str, str]] = []
    prev = ""
    for i, m in enumerate(matches):
        home, away = m["home"], m["away"]
        nxt = matches[i + 1] if i + 1 < len(matches) else None
        champ, how = "", ""
        if nxt:
            in_next_h = same_club(home, nxt["home"]) or same_club(home, nxt["away"])
            in_next_a = same_club(away, nxt["home"]) or same_club(away, nxt["away"])
            if in_next_h != in_next_a:
                champ, how = (home if in_next_h else away), "folgespiel"
        if not champ:
            side = winner_side(m["score"])
            if side == "home":
                champ, how = home, "ergebnis"
            elif side == "away":
                champ, how = away, "ergebnis"
            elif prev and (same_club(prev, home) or same_club(prev, away)):
                champ, how = (home if same_club(prev, home) else away), "remis"
            else:
                champ, how = prev or home, "unsicher"
        out.append((champ, how))
        prev = champ
    return out


def compute(rows: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """rows: Ergebniszeilen einer Version. Liefert (Regentschaften, Siege je Verein)."""
    by_no: dict[int, dict] = {}
    for r in rows:
        by_no.setdefault(int(r["match_no"]), r)
    matches = [by_no[k] for k in sorted(by_no)]
    champs = champions_per_match(matches)

    reigns: list[dict] = []
    wins: Counter[str] = Counter()
    for m, (champ, how) in zip(matches, champs):
        side = winner_side(m["score"])
        if side in ("home", "away"):
            wins[m[side]] += 1
        cur = reigns[-1] if reigns else None
        if cur and same_club(cur["_key"], champ):
            cur["_names"][champ] += 1
            cur["matches"] += 1
            if side in ("home", "away") and same_club(m[side], cur["_key"]):
                cur["wins"] += 1
            elif side == "draw":
                cur["draws"] += 1
            cur["last_match_no"] = int(m["match_no"])
            cur["last_match_date"] = m["date"] or m["date_raw"]
            if how == "unsicher":
                cur["uncertain"] = True
            continue
        if cur:
            cur["lost_match_no"] = int(m["match_no"])
            cur["lost_on"] = m["date"] or m["date_raw"]
            cur["lost_to"] = champ
        reigns.append({
            "_key": champ,
            "_names": Counter({champ: 1}),
            "reign_no": len(reigns) + 1,
            "won_match_no": int(m["match_no"]),
            "won_on": m["date"] or m["date_raw"],
            "won_from": cur["_key"] if cur else "",
            "won_score": f'{m["home"]} {m["score"]} {m["away"]}',
            "competition": m.get("competition", ""),
            "matches": 1,
            "wins": 1 if side in ("home", "away") else 0,
            "draws": 1 if side == "draw" else 0,
            "last_match_no": int(m["match_no"]),
            "last_match_date": m["date"] or m["date_raw"],
            "lost_match_no": "",
            "lost_on": "",
            "lost_to": "",
            "uncertain": how == "unsicher",
        })

    out = []
    for r in reigns:
        name = r["_names"].most_common(1)[0][0]
        start = to_date(r["won_on"])
        # Laufende Regentschaft: bis zum letzten Titelspiel gezählt (sonst gäbe es täglich einen Commit)
        end = to_date(r["lost_on"]) if r["lost_on"] else to_date(r["last_match_date"])
        out.append({
            "reign_no": r["reign_no"],
            "champion": name,
            "won_on": r["won_on"],
            "won_from": r["won_from"],
            "won_match_no": r["won_match_no"],
            "won_score": r["won_score"],
            "lost_on": r["lost_on"],
            "lost_to": r["lost_to"],
            "lost_match_no": r["lost_match_no"],
            "days": (end - start).days if start and end else "",
            "title_matches": r["matches"],
            "defences": r["matches"] - 1,
            "current": "ja" if not r["lost_on"] else "",
            "uncertain": "ja" if r["uncertain"] else "",
        })
    return out, dict(wins)


REIGN_FIELDS = [
    "reign_no", "champion", "won_on", "won_from", "won_match_no", "won_score",
    "lost_on", "lost_to", "lost_match_no", "days", "title_matches", "defences",
    "current", "uncertain",
]


def club_summary(reigns: list[dict]) -> list[dict]:
    """Zusammenfassung je Verein: Anzahl Regentschaften, Tage, Titelspiele."""
    agg: dict[str, dict] = {}
    for r in reigns:
        key = next((k for k in agg if same_club(k, r["champion"]) and tokens(k) == tokens(r["champion"])), r["champion"])
        a = agg.setdefault(key, {"club": key, "reigns": 0, "days": 0, "title_matches": 0, "longest_reign_days": 0})
        a["reigns"] += 1
        a["title_matches"] += r["title_matches"]
        if isinstance(r["days"], int):
            a["days"] += r["days"]
            a["longest_reign_days"] = max(a["longest_reign_days"], r["days"])
    return sorted(agg.values(), key=lambda a: (-a["days"], a["club"]))


CLUB_FIELDS = ["club", "reigns", "days", "title_matches", "longest_reign_days"]
