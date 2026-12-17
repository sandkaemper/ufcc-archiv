import sys
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scraper"))
import ufcc_scraper as u  # noqa: E402

RESULTS_HTML = """
<table><tr><td>
  <table>
    <tr><td>Matchno.</td><td>Date of match</td><td></td><td>Home</td><td>Score</td><td>Away</td><td></td><td>Competition</td><td>Venue</td></tr>
    <tr><td>165</td><td>6/9/1890</td><td></td><td>Accrington</td><td>1-1</td><td>Burnley</td><td></td><td>Football League</td><td>Thorneyholme Road, Accrington</td></tr>
    <tr><td>166</td><td>13/9/1890</td><td>&nbsp;</td><td>Sunderland</td><td>2-3</td><td>Burnley</td><td></td><td>Football League</td><td>Newcastle Road</td></tr>
  </table>
</td></tr></table>
"""

TIER_HTML = """
<table>
  <tr><td>Match no.</td><td>Date</td><td>Contenders</td><td>Score</td><td>Contenders</td><td>Venue</td></tr>
  <tr><td>1</td><td>8/9/1888</td><td>Bolton Wanderers</td><td>3-6</td><td>Derby County</td><td>Pikes Lane</td></tr>
</table>
"""

STANDINGS_HTML = """
<table>
  <tr><td></td><td>Position</td><td>Club</td><td>UFCC Points</td><td></td><td>Position</td><td>Club</td><td>UFCC Points</td></tr>
  <tr><td></td><td>1</td><td>Aston Villa</td><td>107</td><td></td><td>6</td><td>Preston North End</td><td>78</td></tr>
  <tr><td></td><td>2</td><td>Blackburn Rovers</td><td>97</td><td></td><td>7</td><td>Sunderland</td><td>74</td></tr>
</table>
"""


def test_results_nested():
    rows = u.parse_results(BeautifulSoup(RESULTS_HTML, "lxml"), "x.html", "world_club")
    assert [r["match_no"] for r in rows] == [165, 166]
    assert rows[0]["date"] == "1890-09-06"
    assert rows[1]["home"] == "Sunderland" and rows[1]["away"] == "Burnley"
    assert rows[0]["competition"] == "Football League"
    assert rows[0]["venue"] == "Thorneyholme Road, Accrington"


def test_results_without_competition():
    rows = u.parse_results(BeautifulSoup(TIER_HTML, "lxml"), "t.html", "english_tier1")
    assert rows[0]["competition"] == "" and rows[0]["venue"] == "Pikes Lane"


def test_standings():
    rows = u.parse_standings(BeautifulSoup(STANDINGS_HTML, "lxml"))
    assert [(r["position"], r["club"], r["points"]) for r in rows if r["table"] == 1] == [
        (1, "Aston Villa", 107), (2, "Blackburn Rovers", 97), (6, "Preston North End", 78), (7, "Sunderland", 74)]


def test_classify():
    assert u.classify("sufcc_full_results_2020_-_2030.html") == "scottish"
    assert u.classify("eufcc_2nd_tier_2020_-_2030.html") == "english_tier2"
    assert u.classify("4th_tier_english_ufcc_1970_-_1980.html") == "english_tier4"
    assert u.classify("tier_5_eufcc_1979-1990.html") == "english_tier5"
    assert u.classify("english_tier_3_ufcc_full_list.html") == "english_tier3"
    assert u.classify("english_ufcc_full_results_2020_-_2030.html") == "english"
    assert u.classify("ufcc_full_results_2020_-_2030.html") == "world_club"
    assert u.classify("world_cup_ufc_results.html") == "world_cup"
    assert u.classify("eufcc_and_ufcc_1915_to_1920.html") == "wartime"


SPECIAL_HTML = """
<table>
  <tr><td>Match no.</td><td>Date</td><td></td><td>Home</td><td>Score</td><td>Away</td><td></td><td>Competition</td><td>Venue</td></tr>
  <tr><td><a href="#">514</a>1</td><td>18/9/2020</td><td><img></td><td>FC Bayern Munich</td><td>8-0</td><td>FC Schalke 04</td><td></td><td>German Bundesliga</td><td>Allianz Arena, Munich</td></tr>
  <tr><td>5</td><td>Not played</td><td></td><td>Wanderers</td><td>w/o</td><td>Queen's Park, Glasgow</td><td></td><td>FA Cup semi-final replay</td><td></td></tr>
  <tr><td>8</td><td></td><td></td><td>Queen's Park</td><td>w/o</td><td>Rovers</td><td></td><td>Scottish FA Cup</td><td></td></tr>
</table>
"""


def test_special_rows():
    rows = u.parse_results(BeautifulSoup(SPECIAL_HTML, "lxml"), "s.html", "world_club")
    by_no = {r["match_no"]: r for r in rows}
    assert set(by_no) == {5141, 5, 8}
    assert by_no[5]["score"] == "w/o" and by_no[5]["date"] == "" and by_no[5]["home"] == "Wanderers"
    assert by_no[8]["home"] == "Queen's Park" and by_no[8]["away"] == "Rovers"


def test_reigns():
    import reigns as R

    def m(no, home, score, away):
        return {"match_no": str(no), "date": f"2020-01-{no:02d}", "date_raw": "", "home": home,
                "score": score, "away": away, "competition": ""}

    rows = [
        m(1, "Arsenal", "2-0", "Chelsea"),
        m(2, "Arsenal", "1-1", "Everton"),
        m(3, "Liverpool", "3-1", "Arsenal"),
        m(4, "Liverpool FC", "0-2", "West Browmich Albion"),
        m(5, "West Bromwich Albion", "1-0", "Stoke City"),
    ]
    reigns, wins = R.compute(rows)
    assert [r["champion"] for r in reigns] == ["Arsenal", "Liverpool", "West Browmich Albion"]
    assert reigns[0]["title_matches"] == 2 and reigns[0]["lost_to"] == "Liverpool"
    assert reigns[1]["won_from"] == "Arsenal" and reigns[1]["days"] == 1
    assert reigns[2]["current"] == "ja"
    assert not R.same_club("Rangers", "Queen's Park Rangers")
    assert not R.same_club("Manchester United", "Manchester City")
