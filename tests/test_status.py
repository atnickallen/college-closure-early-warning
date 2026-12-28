"""Curated status merge: federal flags disagree, they do not overwrite sales."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from college_closure.config import Settings
from college_closure.scorecard import fetch_operating_by_unitids
from college_closure.status import (
    build_status_table,
    campus_name_match,
    fsa_match_level,
    load_curated,
    load_watchlist,
    normalize_closed_school_frame,
    run_status_check,
    sale_year_label,
    stamp_report_html,
    status_badge,
)

ROOT = Path(__file__).resolve().parents[1]


def _by_unitid(frame: pd.DataFrame) -> pd.DataFrame:
    """Index rows that have a numeric UNITID. Schools absent from IPEDS stay blank."""
    work = frame[frame["unitid"].astype(str).str.fullmatch(r"\d+")].copy()
    return work.set_index(work["unitid"].astype(int))


def _school(**kwargs) -> pd.DataFrame:
    base = {
        "watchlist_rank": 1,
        "unitid": 111,
        "opeid6": "9748",
        "opeid8": "974811",
        "inst_name": "Carrington College-Ontario",
        "state_abbr": "CA",
    }
    base.update(kwargs)
    return pd.DataFrame([base])


def _curated(**kwargs) -> pd.DataFrame:
    base = {
        "unitid": 111,
        "opeid6": "9748",
        "opeid8": "974811",
        "watchlist_rank": 1,
        "inst_name": "Carrington College-Ontario",
        "state_abbr": "CA",
        "status": "closed",
        "status_detail": "Closed (campus permanently closed Jan 8, 2024)",
        "property_disposition": "no_sale_found",
        "buyer_or_broker": "",
        "event_date": "2024-01-08",
        "sale_price_published": "",
        "sold_listed_details": "no sale/listing found",
        "source_url": "https://example.edu/closure",
        "checked_at": "2026-10-05",
        "library_notes": "",
    }
    base.update(kwargs)
    return pd.DataFrame([base])


def test_parent_opeid_does_not_close_a_different_campus():
    """A shared OPEID6 without the campus name is not a closure signal."""
    assert fsa_match_level("974811", "9748", "00974811") == "opeid8"
    assert fsa_match_level("974804", "9748", "00974811") == "opeid6"
    assert fsa_match_level("974811", "9748", "009748") == "opeid6"
    assert campus_name_match("Carrington College-Ontario", "CARRINGTON COLLEGE") is False
    assert campus_name_match("Carrington College-Ontario", "Carrington College-Ontario") is True

    watch = _school()
    curated = _curated(status="operating", property_disposition="not_applicable")
    fsa = pd.DataFrame(
        [
            {
                "opeid_raw": "009748",
                "closed_name": "CARRINGTON COLLEGE",
                "closed_date": "2024-01-08",
                "unitid": "",
            }
        ]
    )
    out = build_status_table(watch, curated, fsa_closed=fsa, auto_checked_at="2026-10-05")
    assert out.loc[0, "auto_fsa_match"] == "opeid6_only"
    assert out.loc[0, "disagreement"] == ""
    assert out.loc[0, "status"] == "operating"
    assert out.loc[0, "sale_price_published"] == ""


def test_opeid8_or_unitid_match_flags_an_open_curated_row():
    watch = _school(unitid=222, opeid8="00974811")
    curated = _curated(unitid=222, status="operating", property_disposition="not_applicable")
    fsa = pd.DataFrame(
        [
            {
                "opeid_raw": "00974811",
                "closed_name": "SOME OTHER LABEL",
                "closed_date": "2024-01-08",
                "unitid": "",
            }
        ]
    )
    out = build_status_table(watch, curated, fsa_closed=fsa)
    assert out.loc[0, "auto_fsa_match"] == "opeid8"
    assert "FSA closed-school list matches this campus" in out.loc[0, "disagreement"]
    assert out.loc[0, "status"] == "operating"
    assert out.loc[0, "buyer_or_broker"] == ""

    fsa_unit = pd.DataFrame(
        [
            {
                "opeid_raw": "00000000",
                "closed_name": "Unrelated",
                "closed_date": "2024-02-02",
                "unitid": "222",
            }
        ]
    )
    by_unit = build_status_table(watch, curated, fsa_closed=fsa_unit)
    assert by_unit.loc[0, "auto_fsa_match"] == "unitid"
    assert "FSA closed-school list matches this campus" in by_unit.loc[0, "disagreement"]


def test_scorecard_and_ipeds_disagreements_do_not_overwrite_sale_facts():
    watch = _school(unitid=115728, inst_name="Holy Names University", state_abbr="CA", opeid6="1183", opeid8="118300")
    curated = _curated(
        unitid=115728,
        inst_name="Holy Names University",
        state_abbr="CA",
        status="closed",
        property_disposition="sold",
        buyer_or_broker="BH Properties",
        event_date="2023-06 (sale)",
        sale_price_published="~$65 million",
        sold_listed_details="Sold to BH Properties Jun 2023 for ~$65 million (60 acres).",
        source_url="https://www.bhproperties.com/example",
    )
    scorecard = pd.DataFrame({"unitid": [115728], "scorecard_operating": [1]})
    ipeds = pd.DataFrame(
        {
            "unitid": [115728],
            "year": [2024],
            "inst_status": [1],
            "date_closed": [-2],
            "ipeds_absent_after": ["2025"],
        }
    )
    poisoned = scorecard.copy()
    poisoned["sale_price_published"] = "999"
    poisoned["buyer_or_broker"] = "Not A Buyer"
    out = build_status_table(watch, curated, scorecard=poisoned, ipeds=ipeds, auto_checked_at="2026-10-06")
    row = out.iloc[0]
    assert row["sale_price_published"] == "~$65 million"
    assert row["buyer_or_broker"] == "BH Properties"
    assert row["property_disposition"] == "sold"
    assert row["source_url"] == "https://www.bhproperties.com/example"
    assert row["property_source"] == "curated"
    assert "Scorecard school.operating is 1" in row["disagreement"]
    assert "IPEDS shows operating" in row["disagreement"]
    assert "no directory row in 2025" in row["disagreement"]
    assert row["status_badge"].startswith("Closed · Campus sold 2023 to BH Properties")
    assert "999" not in row["status_badge"]
    assert row["auto_signal"] == "operating"


def test_agreeing_closed_signals_are_not_flagged():
    watch = _school(unitid=10)
    curated = _curated(unitid=10, status="closed")
    scorecard = pd.DataFrame({"unitid": [10], "scorecard_operating": [0]})
    ipeds = pd.DataFrame(
        {"unitid": [10], "year": [2023], "inst_status": [4], "date_closed": ["05/15/2023"]}
    )
    out = build_status_table(watch, curated, scorecard=scorecard, ipeds=ipeds)
    assert out.loc[0, "disagreement"] == ""
    assert out.loc[0, "auto_ipeds_date_closed"] == "2023-05-15"
    assert out.loc[0, "auto_signal"] == "closed"
    assert out.loc[0, "status_badge"] == "Closed"


def test_mixed_federal_signals_flag_only_the_conflict():
    watch = _school(unitid=10)
    curated = _curated(unitid=10, status="closed")
    scorecard = pd.DataFrame({"unitid": [10], "scorecard_operating": [1]})
    ipeds = pd.DataFrame(
        {"unitid": [10], "year": [2023], "inst_status": [4], "date_closed": ["2023-05-15"]}
    )
    out = build_status_table(watch, curated, scorecard=scorecard, ipeds=ipeds)
    text = out.loc[0, "disagreement"]
    assert "Scorecard school.operating is 1" in text
    assert "IPEDS shows closed" not in text
    assert out.loc[0, "auto_signal"] == "mixed"
    assert out.loc[0, "status"] == "closed"


def test_missing_federal_rows_do_not_invent_a_disagreement():
    watch = _school(unitid=10, status="operating")
    curated = _curated(unitid=10, status="operating", property_disposition="not_applicable")
    out = build_status_table(
        watch,
        curated,
        scorecard=pd.DataFrame(columns=["unitid", "scorecard_operating"]),
        fsa_closed=pd.DataFrame(columns=["opeid_raw", "closed_name", "closed_date", "unitid"]),
        ipeds=pd.DataFrame(columns=["unitid", "year", "inst_status", "date_closed"]),
    )
    assert out.loc[0, "disagreement"] == ""
    assert out.loc[0, "auto_scorecard_operating"] == ""
    assert out.loc[0, "auto_signal"] == "unknown"
    assert out.loc[0, "status_badge"] == "Open"


def test_not_enrolling_accepts_an_operating_flag_and_rejects_a_closed_one():
    watch = _school(unitid=28, inst_name="San Joaquin Valley College-Fresno")
    curated = _curated(
        unitid=28,
        inst_name="San Joaquin Valley College-Fresno",
        status="not_enrolling",
        property_disposition="not_applicable",
        sold_listed_details="N/A — not a closed-campus sale",
    )
    open_sc = pd.DataFrame({"unitid": [28], "scorecard_operating": [1]})
    opened = build_status_table(watch, curated, scorecard=open_sc)
    assert opened.loc[0, "disagreement"] == ""
    assert opened.loc[0, "status_badge"] == "Open, not enrolling"

    closed_sc = pd.DataFrame({"unitid": [28], "scorecard_operating": [0]})
    closed = build_status_table(watch, curated, scorecard=closed_sc)
    assert "Scorecard school.operating is 0" in closed.loc[0, "disagreement"]
    assert closed.loc[0, "status"] == "not_enrolling"


def test_merged_acquired_accepts_operating_or_ipeds_merger():
    watch = _school(unitid=42, inst_name="St Louis College of Health Careers-Fenton", opeid6="23405", opeid8="2340500")
    curated = _curated(
        unitid=42,
        inst_name="St Louis College of Health Careers-Fenton",
        status="merged_acquired",
        property_disposition="institutional_sale",
        buyer_or_broker="Stepful, Inc.",
        event_date="2025-12-01 (ownership transfer)",
        sale_price_published="",
        sold_listed_details="Institutional stock-purchase sale to Stepful.",
    )
    ipeds_merged = pd.DataFrame({"unitid": [42], "year": [2024], "inst_status": [3], "date_closed": [-2]})
    merged = build_status_table(watch, curated, ipeds=ipeds_merged)
    assert merged.loc[0, "disagreement"] == ""
    assert merged.loc[0, "status_badge"] == "Acquired by Stepful, Inc."
    assert "Campus sold" not in merged.loc[0, "status_badge"]

    ipeds_closed = pd.DataFrame(
        {"unitid": [42], "year": [2024], "inst_status": [4], "date_closed": ["2024-01-01"]}
    )
    closed = build_status_table(watch, curated, ipeds=ipeds_closed)
    assert "IPEDS shows closed" in closed.loc[0, "disagreement"]
    assert closed.loc[0, "buyer_or_broker"] == "Stepful, Inc."
    assert closed.loc[0, "sale_price_published"] == ""


def test_listed_badge_and_unpublished_buyer():
    listed = status_badge(
        {
            "status": "closed",
            "property_disposition": "listed",
            "buyer_or_broker": "Example Broker",
            "event_date": "2026-03",
            "sale_price_published": "",
        }
    )
    assert listed == "Closed · Campus listed for sale (Example Broker)"
    approved = status_badge(
        {
            "status": "operating",
            "property_disposition": "listed",
            "buyer_or_broker": "York College of Pennsylvania",
            "status_detail": "Trustees approved selling the campus to York College of Pennsylvania.",
            "sold_listed_details": "",
        }
    )
    assert approved == "Open · Campus sale to York College of Pennsylvania approved"
    assert "listed for sale" not in approved
    under_contract = status_badge(
        {
            "status": "closed",
            "property_disposition": "listed",
            "buyer_or_broker": "Paul Warshauer / New Vision 4 Wells",
            "status_detail": "Signed a $10M purchase agreement. The deal is in due diligence.",
            "sold_listed_details": "",
        }
    )
    assert under_contract == "Closed · Campus under contract (Paul Warshauer / New Vision 4 Wells)"
    building = status_badge(
        {
            "status": "operating",
            "property_disposition": "sold",
            "buyer_or_broker": "",
            "event_date": "2026-11-03",
            "status_detail": "The former Macomb building sold. The buyer is not named.",
            "sold_listed_details": "",
        }
    )
    assert building == "Open · Former Macomb building sold 2026"
    assert "campus" not in building.lower()
    pending = status_badge(
        {
            "status": "closed",
            "property_disposition": "listed",
            "buyer_or_broker": "HTC Global Services",
            "status_detail": "The receiver's motion to confirm was filed. The outcome has not been reported.",
            "sold_listed_details": "",
        }
    )
    assert pending == "Closed · Campus sale pending court confirmation (HTC Global Services)"
    court = status_badge(
        {
            "status": "closed",
            "property_disposition": "listed",
            "buyer_or_broker": "Oppenheimer Development Properties",
            "status_detail": "The judge approved the sale of the campus. The final price is not published.",
            "sold_listed_details": "",
        }
    )
    assert court == "Closed · Campus sale court-approved (Oppenheimer Development Properties)"
    building_sale = status_badge(
        {
            "status": "closed",
            "property_disposition": "listed",
            "buyer_or_broker": "Biddeford Regional Center of Technology",
            "status_detail": "The buyer is to acquire the building and equipment.",
            "sold_listed_details": "",
        }
    )
    assert building_sale == "Closed · Building sale agreed (Biddeford Regional Center of Technology)"
    for_sale = status_badge(
        {
            "status": "closed",
            "property_disposition": "listed",
            "buyer_or_broker": "Kelleher & Sadowsky",
            "status_detail": "The main campus is unsold.",
            "sold_listed_details": "",
        }
    )
    assert for_sale == "Closed · Campus for sale (Kelleher & Sadowsky)"
    wind_down = status_badge(
        {
            "status": "operating",
            "property_disposition": "not_applicable",
            "buyer_or_broker": "",
            "status_detail": "PASSHE directed a wind-down framework for closure by June 30, 2028.",
            "sold_listed_details": "",
        }
    )
    assert wind_down == "Open · Closure ordered by summer 2028 (PASSHE wind-down plan)"
    dollar_sale = status_badge(
        {
            "status": "operating",
            "property_disposition": "listed",
            "buyer_or_broker": "Fayette County Educational Authority",
            "sale_price_published": "$1",
            "status_detail": "Trustees approved the sale for $1.",
            "sold_listed_details": "",
        }
    )
    assert dollar_sale == "Open · Campus sale approved ($1, Fayette County Educational Authority)"
    part = status_badge(
        {
            "status": "operating",
            "property_disposition": "listed",
            "buyer_or_broker": "Quad at Doble, Cushman & Wakefield",
            "status_detail": "Part of the campus is for sale.",
            "sold_listed_details": "",
        }
    )
    assert part == "Open · Part of campus for sale (Quad at Doble, Cushman & Wakefield)"
    still_open = status_badge(
        {
            "status": "operating",
            "property_disposition": "not_applicable",
            "buyer_or_broker": "",
            "status_detail": "The board approved the closure. The campus is open until at least summer 2028.",
            "sold_listed_details": "",
        }
    )
    assert still_open == "Open · Closure approved, open until at least summer 2028"

    auction = status_badge(
        {
            "status": "closed",
            "property_disposition": "sold",
            "buyer_or_broker": "Joe R. Pyle Auction & Realty; buyer unpublished",
            "event_date": "2024-09-19 (auction/sold)",
            "sale_price_published": "",
        }
    )
    assert auction == "Closed · Campus sold 2024"
    assert "unpublished" not in auction
    assert sale_year_label("2023–2024 (phased)") == "2023–2024"


def test_closed_school_header_row_is_detected_and_sentinel_dates_dropped():
    raw = pd.DataFrame(
        [
            ["Weekly closed school search", None, None],
            ["OPE ID", "School Name", "Date Closed"],
            ["00974811", "Carrington College-Ontario", "01/08/2024"],
            ["", "blank", "01/01/2020"],
        ]
    )
    out = normalize_closed_school_frame(raw)
    assert len(out) == 1
    assert out.loc[0, "opeid_raw"] == "00974811"
    assert out.loc[0, "closed_name"] == "Carrington College-Ontario"
    assert out.loc[0, "closed_date"] == "01/08/2024"


def test_stamp_html_is_idempotent_and_links_the_source():
    page = """<!DOCTYPE html><html><head><style>
    .card { border: 1px solid #ddd; }
    </style></head><body>
    <div class="banner">Library holdings are not a model input.</div>
    <article class="card">
      <h2>1. Example College</h2>
      <p class="meta">CA · for-profit · score year 2022 · UNITID 115728</p>
      <p class="score">Watch-list score: <strong>0.962</strong>
      — elevated-risk indicator, not a closure verdict.</p>
      <table><tr><th>FTE</th><td>1</td></tr></table>
    </article>
    </body></html>"""
    status = pd.DataFrame(
        [
            {
                "unitid": "115728",
                "status": "closed",
                "status_badge": "Closed · Campus sold 2023 to BH Properties",
                "status_detail": "Closed (final semester Spring 2023).",
                "property_disposition": "sold",
                "buyer_or_broker": "BH Properties",
                "event_date": "2023-06 (sale)",
                "sale_price_published": "~$65 million",
                "sold_listed_details": "Sold to BH Properties Jun 2023 for ~$65 million.",
                "source_url": "https://www.bhproperties.com/example; staff memo",
                "checked_at": "2026-10-05",
                "disagreement": "",
            }
        ]
    )
    once = stamp_report_html(page, status)
    twice = stamp_report_html(once, status)
    assert once == twice
    assert once.count('class="status-block"') == 1
    assert "Campus sold 2023 to BH Properties" in once
    assert 'href="https://www.bhproperties.com/example"' in once
    assert "Published price: ~$65 million" in once
    assert ".status-block {" in once
    assert "Current-status badges" in once
    assert "staff memo" in once


def test_scorecard_lookup_skips_without_a_key(monkeypatch):
    monkeypatch.delenv("DATA_GOV_API_KEY", raising=False)
    monkeypatch.delenv("SCORECARD_API_KEY", raising=False)
    called = {"n": 0}

    def getter(*_args, **_kwargs):
        called["n"] += 1
        raise AssertionError("HTTP should not run without a key")

    settings = Settings(raw={"scorecard": {}}, root=ROOT)
    out = fetch_operating_by_unitids(settings, [115728], http_get=getter)
    assert out.empty
    assert called["n"] == 0


def test_scorecard_lookup_maps_operating_and_does_not_require_parquet(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_GOV_API_KEY", "unit-test-key-do-not-use")

    class _Resp:
        status_code = 200
        text = ""

        def json(self):
            return {
                "results": [
                    {
                        "id": 481155,
                        "school.name": "Helms College",
                        "school.operating": 1,
                        "school.state": "GA",
                    }
                ]
            }

    seen = {}

    def getter(url, params, timeout=30):
        seen["params"] = params
        return _Resp()

    settings = Settings(raw={"scorecard": {}, "paths": {}}, root=tmp_path)
    out = fetch_operating_by_unitids(settings, [481155], http_get=getter)
    assert seen["params"]["api_key"] == "unit-test-key-do-not-use"
    assert int(out.iloc[0]["unitid"]) == 481155
    assert int(out.iloc[0]["scorecard_operating"]) == 1
    assert not (tmp_path / "data" / "processed" / "scorecard_operating.parquet").exists()


def test_seed_matches_watchlist_and_prices_are_quoted_from_the_note():
    curated = load_curated(ROOT / "data" / "status" / "status_curated.csv")
    seed = curated.iloc[:50]
    assert len(seed) == 50
    # The 2026-10-05 seed is the original watch-list research pass. Later
    # rescores append rows and do not rewrite those sale notes.
    assert int(seed.iloc[0]["unitid"]) == 467368
    assert seed.iloc[0]["inst_name"] == "Carrington College-Ontario"
    assert seed["checked_at"].eq("2026-10-05").all()
    assert curated["source_url"].str.contains("http").all()
    extra = curated.iloc[50:]
    if not extra.empty:
        assert set(extra["status"]) <= {"operating", "not_enrolling", "closed", "merged_acquired"}
        assert extra["checked_at"].str.match(r"\d{4}-\d{2}-\d{2}").all()
        assert extra["watchlist_rank"].astype(int).min() > 50
        assert extra["source_url"].str.contains("educationdata.urban.org").sum() == 0
        # A published price on a later row has to be quoted in that row's note.
        priced_extra = extra[extra["sale_price_published"] != ""]
        for _, row in priced_extra.iterrows():
            assert row["sale_price_published"] in (
                row["sold_listed_details"] + " " + row["status_detail"]
            )
    assert set(curated["status"]) <= {"operating", "not_enrolling", "closed", "merged_acquired"}
    assert set(curated["property_disposition"]) <= {
        "not_applicable",
        "no_sale_found",
        "sold",
        "listed",
        "institutional_sale",
    }
    for _, row in curated.iterrows():
        price = row["sale_price_published"]
        if price:
            assert price in (row["sold_listed_details"] + " " + row["status_detail"])
        if row["property_disposition"] == "sold":
            assert "http" in row["source_url"]
            note = (row["sold_listed_details"] + " " + row["status_detail"]).lower()
            if row["buyer_or_broker"]:
                assert row["buyer_or_broker"]
            else:
                assert "buyer is not named" in note
        if row["property_disposition"] == "listed":
            assert "http" in row["source_url"]
    by_rank = curated.set_index(curated["watchlist_rank"].astype(int))
    assert by_rank.loc[1, "status"] == "closed"
    assert by_rank.loc[1, "property_disposition"] == "no_sale_found"
    assert by_rank.loc[14, "status"] == "operating"
    assert by_rank.loc[29, "status"] == "not_enrolling"
    assert by_rank.loc[30, "property_disposition"] == "sold"
    assert by_rank.loc[30, "sale_price_published"] == "~$65 million"
    assert by_rank.loc[42, "status"] == "merged_acquired"
    assert by_rank.loc[42, "property_disposition"] == "institutional_sale"
    assert by_rank.loc[53, "status"] == "merged_acquired"
    assert by_rank.loc[64, "status"] == "closed"
    assert by_rank.loc[78, "status"] == "merged_acquired"
    assert by_rank.loc[79, "status"] == "closed"
    assert by_rank.loc[87, "status"] == "closed"
    assert by_rank.loc[92, "status"] == "closed"
    assert by_rank.loc[99, "status"] == "closed"
    assert by_rank.loc[100, "status"] == "operating"
    assert by_rank.loc[42, "property_disposition"] == "institutional_sale"
    assert by_rank.loc[42, "sale_price_published"] == ""
    assert by_rank.loc[36, "sale_price_published"] == "combined $30,000"
    assert by_rank.loc[37, "sale_price_published"] == "$24 million"
    assert by_rank.loc[48, "sale_price_published"] == "~$3.5 million"
    seed_priced = set(seed.loc[seed["sale_price_published"] != "", "watchlist_rank"].astype(int))
    assert seed_priced == {30, 36, 37, 48}


def test_oct26_status_facts_keep_the_residential_ranking():
    """Oct 26 sale notes stay on the curated rows and do not change who is ranked 1-50."""
    current = pd.read_csv(ROOT / "outputs" / "status_current.csv", dtype=str).fillna("")
    libraries = pd.read_csv(ROOT / "outputs" / "top50_libraries.csv", dtype=str)
    assert list(libraries["residential_rank"].astype(int)) == list(range(1, 51))
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 7, "unitid"].iloc[0]) == 179894
    by_id = _by_unitid(current)

    webster = by_id.loc[179894]
    webster_text = " ".join(
        webster[["status_detail", "sold_listed_details", "source_url", "buyer_or_broker"]].astype(str)
    )
    assert webster["status"] == "operating"
    assert webster["property_disposition"] == "listed"
    assert webster["sale_price_published"] == ""
    assert "Luhr Library" in webster_text
    assert "Savoy Properties" in webster_text
    assert "Weiler" not in webster_text
    assert "Jan 5, 2027" in webster_text
    assert "7:30 p.m." in webster_text

    anna = by_id.loc[164492]
    anna_text = " ".join(anna[["status_detail", "sold_listed_details", "source_url"]].astype(str))
    assert "~260-acre" in anna_text
    assert "Kelleher & Sadowsky" in anna_text

    enc = by_id.loc[165644]
    assert enc["sale_price_published"] == "$21M"
    assert enc["property_disposition"] == "sold"
    assert "Quincy Housing Authority" in enc["buyer_or_broker"]
    assert "$21M" in enc["status_detail"]
    assert "11792523964149" in enc["source_url"]

    laboure = by_id.loc[165264]
    assert laboure["sale_price_published"] == "$11.75M"
    assert laboure["property_disposition"] == "listed"
    assert "$11,750,000" in laboure["status_detail"]
    assert "$11.75M" in laboure["status_detail"]
    assert "2,475" in laboure["status_detail"]
    assert "1,403" in laboure["status_detail"]
    assert "Dec 15, 2026" in laboure["status_detail"]
    assert "milton-voters-approve-purchase-of-laboure" in laboure["source_url"]

    andrews = by_id.loc[199698]
    andrews_text = andrews["status_detail"] + " " + andrews["sold_listed_details"]
    assert "Scotland Development" in andrews_text
    assert "scotland-development" in andrews["source_url"]
    assert "Oct 2" not in andrews_text
    assert "October 2" not in andrews_text

    landing = by_id.loc[161208]
    landing_text = landing["status_detail"] + " " + landing["sold_listed_details"]
    assert landing["status"] == "closed"
    assert "wmtw.com/article/maine-landing-school-sale" in landing["source_url"]
    assert landing["sale_price_published"] == ""
    assert "$" not in landing_text
    assert "Nov 10" not in landing_text
    assert "biddefordbuzz" not in landing["source_url"].lower()

    spoon = by_id.loc[148991]
    spoon_text = spoon["status_detail"] + " " + spoon["sold_listed_details"]
    assert "Nov 3, 2026" in spoon_text
    assert "1.44 acres" in spoon_text
    assert "Dec 2" in spoon_text
    assert "Sullivan Auctioneers" in spoon_text
    assert "spoon-river-11-3-2026" in spoon["source_url"]
    assert "1914" not in spoon_text
    assert "minimum" not in spoon_text.lower()

    unlv = by_id.loc[182281]
    assert unlv["sale_price_published"] == "$39.91M"
    assert "10.18 acres" in unlv["status_detail"]
    assert "$39.91M" in unlv["status_detail"]
    assert "unlv-paradise-campus-land-market" in unlv["source_url"]

    uhsp = by_id.loc[179265]
    assert uhsp["property_disposition"] == "institutional_sale"
    assert "Washington University in St. Louis" in uhsp["buyer_or_broker"]
    assert uhsp["sale_price_published"] == ""
    assert "a-new-chapter-for-uhsp" in uhsp["source_url"]

    limestone = by_id.loc[218238]
    assert limestone["sale_price_published"] == "$10.5M"
    assert "$10.5M" in limestone["status_detail"]
    assert "HTC Global Services" in limestone["status_detail"]
    assert "docketbird.com/court-cases/First-National-Bank-of-Pennsylvania-v-Limestone-University" in limestone["source_url"]


def test_nov2_status_and_listings_omit_unverified_details():
    """Nov 2 notes keep the published top 50 and leave out details that were not verified."""
    current = pd.read_csv(ROOT / "outputs" / "status_current.csv", dtype=str).fillna("")
    libraries = pd.read_csv(ROOT / "outputs" / "top50_libraries.csv", dtype=str)
    page = (ROOT / "outputs" / "top50_report.html").read_text(encoding="utf-8")
    assert list(libraries["residential_rank"].astype(int)) == list(range(1, 51))
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 50, "unitid"].iloc[0]) == 159948
    assert int(libraries.loc[libraries["unitid"].astype(int) == 180258, "residential_rank"].iloc[0]) == 48
    assert "University of Providence" in page
    by_id = _by_unitid(current)

    providence = by_id.loc[180258]
    providence_text = providence["status_detail"] + " " + providence["source_url"]
    assert providence["status"] == "operating"
    assert providence["property_disposition"] == "not_applicable"
    assert providence["oncampus_housing"] == "1"
    assert providence["dormitory_capacity"] == "310"
    assert providence["own_campus"] == "yes"
    assert "Aug 20, 2027" in providence_text
    assert "Oct 27, 2026" in providence_text
    assert "uprovidence.edu/about/news/university-of-providence-announces-closure" in providence_text
    assert "insidehighered.com" not in providence_text.lower()

    anna = by_id.loc[164492]
    anna_text = anna["status_detail"] + " " + anna["sold_listed_details"]
    assert "Kelleher & Sadowsky" in anna_text
    assert "~260-acre" in anna_text
    assert anna["sale_price_published"] == ""
    assert "258" not in anna_text
    assert "paxton-anna-maria-campus-grant" in anna["source_url"]

    landing = by_id.loc[161208]
    landing_text = landing["status_detail"] + " " + landing["sold_listed_details"] + " " + landing["source_url"]
    assert "Nov 18, 2026" in landing_text
    assert "Biddeford Regional Center of Technology" in landing_text
    assert "acquire the building" in landing_text
    assert "biddefordbuzz" not in landing_text.lower()
    assert "$" not in (landing["status_detail"] + landing["sold_listed_details"])
    assert "maine-landing-school-sale-biddeford-regional-center-of-technology/74469998" in landing["source_url"]

    claremont = by_id.loc[112251]
    claremont_text = claremont["status_detail"] + " " + claremont["sold_listed_details"] + " " + claremont["source_url"]
    assert claremont["property_disposition"] == "not_applicable"
    assert "not for sale" in claremont_text.lower()
    assert "Pomona College" in claremont_text
    assert "June 2027" in claremont_text
    assert "pomona.edu/news/2026/10/26" in claremont_text
    assert "insidehighered.com" not in claremont_text.lower()

    augustine = by_id.loc[199582]
    augustine_text = augustine["status_detail"] + " " + augustine["sold_listed_details"] + " " + augustine["source_url"]
    assert "Malcomb Coley" in augustine_text
    assert "Jan 8, 2027" in augustine_text
    assert "Nov 10, 2026" in augustine_text
    assert "no campus sale" in augustine_text.lower()
    assert augustine["sale_price_published"] == ""
    assert "judge-appoints-business-professional-to-make-decision-about-st-augustines-future" in augustine_text

    andrews = by_id.loc[199698]
    andrews_text = " ".join(
        andrews[["status_detail", "sold_listed_details", "source_url", "sale_price_published"]].astype(str)
    )
    assert "4.8" not in andrews_text
    assert "landwatch" not in andrews_text.lower()

    unity = by_id.loc[161572]
    unity_text = unity["status_detail"] + " " + unity["sold_listed_details"]
    assert unity["sale_price_published"] == "$6M"
    assert "225 acres" in unity_text
    assert "June 2026" in unity_text
    assert "summer camp" in unity_text.lower()
    assert "24 buildings" not in unity_text.lower()
    assert "600 beds" not in unity_text.lower()
    assert "boulos.com/former-unity-environmental-university-campus-sells-for-6-million" in unity["source_url"]

    listings = pd.read_csv(ROOT / "camps and 501c7's" / "outputs" / "listings.csv", dtype=str).fillna("")
    seminary = listings[listings["listing_id"] == "former-seminary-kansas-city-mo"].iloc[0]
    seminary_text = " ".join(seminary.astype(str))
    assert "2015 E 72nd St" in seminary_text
    assert "10" == seminary["acreage"]
    assert "80,000" in seminary_text
    assert "Reagan O'Toole" in seminary_text
    assert "Pat Coppinger" in seminary_text
    assert "commercialsearch.com/commercial-property/us/mo/kansas-city/2015-e-72nd-st" in seminary_text
    assert "St. John" not in seminary_text

    unity_listing = listings[listings["listing_id"] == "unity-environmental-university-unity-me"].iloc[0]
    unity_listing_text = unity_listing["notes"] + " " + unity_listing["housing_evidence"] + " " + unity_listing["name"]
    assert unity_listing["price_text"] == "$6M"
    assert unity_listing["acreage"] == "225"
    assert "600 beds" not in unity_listing_text.lower()
    assert "24 buildings" not in unity_listing_text.lower()

    limestone = listings[listings["listing_id"] == "limestone-university-gaffney-sc"].iloc[0]
    limestone_text = limestone["notes"] + " " + limestone["price_text"] + " " + limestone["source_url"]
    assert "11,315,000" in limestone_text
    assert "keen-summit.com/project/receivership-sale-former-campus-of-limestone-university" in limestone_text
    assert "10.5" not in limestone_text
    assert "HTC" not in limestone_text
    assert "stalking" not in limestone_text.lower()


def test_nov9_limestone_and_anna_maria_are_current_and_the_top_50_is_unchanged():
    """Nov 9 notes are the two verified items, and neither school enters the top 50."""
    current = pd.read_csv(ROOT / "outputs" / "status_current.csv", dtype=str).fillna("")
    libraries = pd.read_csv(ROOT / "outputs" / "top50_libraries.csv", dtype=str)
    assert list(libraries["residential_rank"].astype(int)) == list(range(1, 51))
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 50, "unitid"].iloc[0]) == 159948
    assert 218238 not in set(libraries["unitid"].astype(int))
    assert 164492 not in set(libraries["unitid"].astype(int))
    by_id = _by_unitid(current)

    limestone = by_id.loc[218238]
    lime = " ".join(
        limestone[["status_detail", "sold_listed_details", "source_url", "status_badge"]].astype(str)
    )
    assert limestone["status"] == "closed"
    assert limestone["sale_price_published"] == "$10.5M"
    assert "$10.5M" in lime
    assert "HTC Global Services" in lime
    assert "Nov 12, 2026" in lime
    assert "Nov 20, 2026" in lime
    assert "core campus" in lime.lower()
    assert "confirmation order is not on the docket" in lime.lower()
    assert "core campus sale was confirmed" not in lime.lower()
    assert "core campus sale was approved" not in lime.lower()
    assert "core campus sale was closed" not in lime.lower()
    assert "sale was confirmed" not in lime.lower()
    assert "sale was approved" not in lime.lower()
    assert "docketbird.com/court-cases/First-National-Bank-of-Pennsylvania-v-Limestone-University" in lime

    anna = by_id.loc[164492]
    anna_text = " ".join(
        anna[["status_detail", "sold_listed_details", "source_url", "buyer_or_broker", "sale_price_published"]].astype(str)
    )
    assert anna["status"] == "closed"
    assert anna["sale_price_published"] == ""
    assert "Kelleher & Sadowsky" in anna_text
    assert "~260-acre" in anna_text
    assert "unsold" in anna_text
    assert "258" not in anna_text
    assert "paxton-anna-maria-campus-grant" in anna_text


def test_nov16_status_rows_leave_the_top_50_unchanged():
    """Nov 16 facts are on their status rows, and the published top 50 is the same list."""
    current = pd.read_csv(ROOT / "outputs" / "status_current.csv", dtype=str).fillna("")
    libraries = pd.read_csv(ROOT / "outputs" / "top50_libraries.csv", dtype=str)
    assert list(libraries["residential_rank"].astype(int)) == list(range(1, 51))
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 50, "unitid"].iloc[0]) == 159948
    library_ids = set(libraries["unitid"].astype(int))
    by_id = _by_unitid(current)

    york = by_id.loc[214829]
    york_text = york["status_detail"] + " " + york["sold_listed_details"] + " " + york["source_url"]
    assert "53-acre" in york_text
    assert "$7.4M" in york_text
    assert york["sale_price_published"] == "$7.4M"
    assert "York College of Pennsylvania" in york_text
    assert "WellSpan Health" in york_text
    assert "spring 2027" in york_text
    assert "penncapital-star.com/education/penn-state-to-sell-york-campus-to-york-college" in york_text
    assert york["event_date"] == ""
    for month in ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December", "Jan ", "Feb ", "Mar ", "Apr ", "Jun ", "Jul ", "Aug ", "Sep ", "Oct ", "Nov ", "Dec "):
        assert month not in (york["status_detail"] + " " + york["sold_listed_details"])
    assert 214829 not in library_ids

    spoon = by_id.loc[148991]
    spoon_text = spoon["status_detail"] + " " + spoon["sold_listed_details"]
    assert spoon["buyer_or_broker"] == ""
    assert spoon["sale_price_published"] == "$60,000"
    assert "$60,000" in spoon_text
    assert "buyer is not named" in spoon_text.lower()
    assert "208 South Johnson St" in spoon_text
    assert "Nov 3, 2026" in spoon_text
    assert "Dec 2, 2026" in spoon_text
    assert "1.44 acres" in spoon_text
    assert "3-story" in spoon_text
    assert "spoon-river-11-3-2026" in spoon["source_url"]
    assert 148991 not in library_ids

    simon = by_id.loc[167792]
    simon_text = simon["status_detail"] + " " + simon["sold_listed_details"] + " " + simon["source_url"]
    assert simon["sale_price_published"] == ""
    assert "JLL" in simon_text
    assert "84 Alford Rd" in simon_text
    assert "271 acres" in simon_text
    assert "17 parcels" in simon_text
    assert "400,000 SF" in simon_text
    assert "33 buildings" in simon_text
    assert "no asking price" in simon_text.lower()
    assert "SimonsRock_OnePage.9.pdf" in simon_text
    assert 167792 not in library_ids

    marian = by_id.loc[239080]
    marian_text = marian["status_detail"] + " " + marian["sold_listed_details"] + " " + marian["source_url"]
    assert marian["status"] == "operating"
    assert marian["property_disposition"] == "institutional_sale"
    assert "Alvernia University" in marian_text
    assert "Nov 9, 2026" in marian_text
    assert "Congregation of Sisters of St. Agnes" in marian_text
    assert "Bernardine Franciscan Sisters" in marian_text
    assert "operations are unchanged" in marian_text.lower()
    assert "alvernia-university-and-marian-university-announce-plans-to-unite" in marian_text
    assert 239080 not in library_ids

    asl = by_id.loc[432348]
    asl_text = asl["status_detail"] + " " + asl["sold_listed_details"] + " " + asl["source_url"]
    assert asl["status"] == "operating"
    assert "University of Pikeville" in asl_text
    assert "Dec 8, 2026" in asl_text
    assert "$3.4M" in asl_text
    assert asl["sale_price_published"] == ""
    assert "not a completed merger" in asl_text.lower()
    assert "appalachian-school-of-law-votes-to-officially-begin-merger-process" in asl_text
    assert 432348 not in library_ids

    assert by_id.loc[214829, "status_badge"] == "Open · Campus sale to York College of Pennsylvania approved"
    assert "listed for sale" not in by_id.loc[214829, "status_badge"]
    spoon_badge = by_id.loc[148991, "status_badge"]
    assert spoon_badge == "Open · Former Macomb building sold 2026"
    assert "building" in spoon_badge
    assert "campus" not in spoon_badge.lower()

    wells = by_id.loc[197230]
    wells_text = " ".join(
        wells[["status_detail", "sold_listed_details", "source_url", "buyer_or_broker", "sale_price_published", "status_badge"]].astype(str)
    )
    assert wells["status"] == "closed"
    assert wells["sale_price_published"] == "$10M"
    assert wells["status_badge"] == "Closed · Campus under contract (Paul Warshauer / New Vision 4 Wells)"
    assert "Oct 30, 2026" in wells_text
    assert "Paul Warshauer / New Vision 4 Wells" in wells_text
    assert "Feb 15, 2027" in wells_text
    assert "Hiawatha Institute" in wells_text
    assert "$12.5M" in wells_text
    assert "Dec 21, 2026" in wells_text
    assert "Darius Lind" in wells_text
    assert "Jan 7, 2027" in wells_text
    assert "December hearing" not in wells_text
    assert "113-acre" in wells_text
    assert "$60M" in wells_text
    assert "Main Building" in wells_text
    assert "no demolition" in wells_text.lower()
    assert "wxxinews.org/local-news/2026-11-02/wells-college-finds-new-buyer-for-historic-campus" in wells_text
    assert "article_051c4cdb-61c5-4134-b41f-86dc1fa63d17" in wells_text
    assert "fingerlakes1.com/2026/12/21/judge-keeps-hiawathas-challenge-to-canceled-wells-college-sale-alive" in wells_text
    assert "does not approve the Warshauer sale" in wells_text
    assert "market-rate" not in wells_text.lower()
    assert 197230 not in library_ids


def test_nov23_status_labels_and_prices():
    """Nov 23 labels match the verified facts, and the published top 50 is unchanged."""
    current = pd.read_csv(ROOT / "outputs" / "status_current.csv", dtype=str).fillna("")
    libraries = pd.read_csv(ROOT / "outputs" / "top50_libraries.csv", dtype=str)
    assert list(libraries["residential_rank"].astype(int)) == list(range(1, 51))
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 50, "unitid"].iloc[0]) == 159948
    assert int(libraries.loc[libraries["unitid"].astype(int) == 140720, "residential_rank"].iloc[0]) == 41
    by_name = current.set_index(current["inst_name"])
    by_id = current.set_index(current["unitid"].astype(str))

    mansfield = by_name.loc["Commonwealth University of Pennsylvania - Mansfield campus"]
    mansfield_text = mansfield["status_detail"] + " " + mansfield["source_url"] + " " + mansfield["status_badge"]
    assert mansfield["status"] == "operating"
    assert mansfield["unitid"] == ""
    assert mansfield["sale_price_published"] == ""
    assert mansfield["status_badge"] == "Open"
    assert "April 2027" in mansfield_text
    assert "Kate Shaw" in mansfield_text
    assert "spring 2027" in mansfield_text
    assert "vote has not happened" in mansfield_text.lower()
    assert "closure was not approved" in mansfield_text.lower()
    assert "state-system-delays-vote-on-closing-mansfield-campus" in mansfield_text

    bacone = by_id.loc["206817"]
    bacone_text = " ".join(
        bacone[["status_detail", "sold_listed_details", "source_url", "sale_price_published", "status_badge"]].astype(str)
    )
    assert bacone["status"] == "closed"
    assert bacone["sale_price_published"] == "$5.4M"
    assert "$5.4M" in bacone_text
    assert "about 67 acres" in bacone_text
    assert bacone["status_badge"] == "Closed · Campus sale court-approved (Oppenheimer Development Properties)"
    assert "article_aac6baf7-8970-4b04-8342-5f72b6fc2443" in bacone_text
    assert "court-approves-54m-bankruptcy-sale-of-bacone-college-assets/875691" in bacone_text

    landing = by_id.loc["161208"]
    assert landing["status_badge"] == "Closed · Building sale agreed (Biddeford Regional Center of Technology)"
    assert landing["sale_price_published"] == ""

    detroit = by_name.loc["M State Detroit Lakes campus"]
    detroit_text = detroit["status_detail"] + " " + detroit["source_url"] + " " + detroit["status_badge"]
    assert detroit["unitid"] == ""
    assert detroit["status"] == "operating"
    assert detroit["property_disposition"] == "not_applicable"
    assert detroit["sale_price_published"] == ""
    assert detroit["status_badge"] == "Open · Closure approved, open until at least summer 2028"
    assert "Nov 18, 2026" in detroit_text
    assert "no property disposition" in detroit_text.lower()
    assert "m-state-detroit-lakes-campus-closure-approved" in detroit_text

    limestone = by_id.loc["218238"]
    lime = " ".join(limestone[["status_detail", "sold_listed_details", "status_badge", "source_url"]].astype(str))
    assert limestone["status_badge"] == "Closed · Campus sale pending court confirmation (HTC Global Services)"
    assert "confirmed" not in limestone["status_badge"].lower()
    assert "approved" not in limestone["status_badge"].lower()
    assert "core campus" in lime.lower()
    assert "confirmation order is not on the docket" in lime.lower()
    assert "sale was confirmed" not in lime.lower()
    assert "sale was approved" not in lime.lower()
    assert "core campus sale was closed" not in lime.lower()
    assert "Nov 12, 2026" in lime
    assert "Nov 20, 2026" in lime

    anna = by_id.loc["164492"]
    assert anna["status_badge"] == "Closed · Campus for sale (Kelleher & Sadowsky)"
    assert "$100K" in anna["status_detail"]
    assert "Nov 16, 2026" in anna["status_detail"]

    augustine = by_id.loc["199582"]
    assert augustine["property_disposition"] == "no_sale_found"
    assert "Jan 8, 2027" in augustine["status_detail"]

    hampshire = by_id.loc["166018"]
    hampshire_text = hampshire["status_detail"] + " " + hampshire["source_url"]
    assert hampshire["status"] == "operating"
    assert hampshire["buyer_or_broker"] == ""
    assert "Dec 18, 2026" in hampshire_text
    assert "800 acres" in hampshire_text
    assert "no buyer" in hampshire_text.lower()
    assert "hampshire-college-holds-final-commencement-in-amherst" in hampshire_text
    assert 166018 not in set(libraries["unitid"].astype(int))

    paine = by_id.loc["140720"]
    assert paine["status"] == "operating"
    assert paine["status_badge"] == "Open"
    assert "Lester McCorn" in paine["status_detail"]
    assert "Tywana Hemby" in paine["status_detail"]
    assert "Nov 10, 2026" in paine["status_detail"]
    assert "paine-college-president-lester-a-mccorn-resigns" in paine["source_url"]


def test_dec7_limestone_core_campus_is_not_treated_as_closed_and_anna_maria_lot_is_restored():
    """Dec 7 notes keep the pending Limestone label and the Anna Maria listing label."""
    current = pd.read_csv(ROOT / "outputs" / "status_current.csv", dtype=str).fillna("")
    libraries = pd.read_csv(ROOT / "outputs" / "top50_libraries.csv", dtype=str)
    assert list(libraries["residential_rank"].astype(int)) == list(range(1, 51))
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 50, "unitid"].iloc[0]) == 159948
    by_id = _by_unitid(current)

    limestone = by_id.loc[218238]
    lime = " ".join(
        limestone[["status_detail", "sold_listed_details", "status_badge", "source_url"]].astype(str)
    )
    assert limestone["status_badge"] == "Closed · Campus sale pending court confirmation (HTC Global Services)"
    assert limestone["checked_at"] == "2026-12-07"
    assert limestone["sale_price_published"] == "$10.5M"
    assert "Magistrate Judge William S. Brown" in lime
    assert "7:26-cv-01274" in lime
    assert "did not object" in lime
    assert "motion [104]" in lime
    assert "Griffiths Apartments" in lime
    assert "1113 College St" in lime
    assert "price is not shown" in lime.lower() or "price not shown" in lime.lower()
    assert "wyff4.com/article/limestone-university-campus-offer-made/74346608" in lime
    assert "core campus" in lime.lower()
    assert "confirmation order is not on the docket" in lime.lower()
    assert "sale was confirmed" not in lime.lower()
    assert "sale was approved" not in lime.lower()
    assert "core campus sale was closed" not in lime.lower()
    assert "confirmed" not in limestone["status_badge"].lower()
    assert "approved" not in limestone["status_badge"].lower()
    assert "jasper" not in lime.lower()
    assert "reconsideration" not in lime.lower()

    anna = by_id.loc[164492]
    anna_text = " ".join(
        anna[["status_detail", "sold_listed_details", "source_url", "buyer_or_broker", "sale_price_published", "status_badge"]].astype(str)
    )
    assert anna["status_badge"] == "Closed · Campus for sale (Kelleher & Sadowsky)"
    assert anna["checked_at"] == "2026-12-07"
    assert anna["sale_price_published"] == ""
    assert anna["buyer_or_broker"] == "Kelleher & Sadowsky"
    assert "Dec 1–22, 2026" in anna_text or "Dec 1-22, 2026" in anna_text
    assert "degree-granting authority" in anna_text
    assert "December 2026" in anna_text
    assert "asking price is unlisted" in anna_text.lower() or "asking price unlisted" in anna_text.lower()
    assert "no buyer" in anna_text.lower()
    assert "$100K" in anna_text
    assert "Nov 16, 2026" in anna_text
    assert "David Roy" in anna_text
    assert "2.4-acre" in anna_text
    assert "$175,000" in anna_text
    assert "92640505007" in anna_text
    assert "Public-Notice-Anna-Maria-College-Revocation.pdf" in anna_text
    assert "rimarketplace.com/listing/128503/other/paxton/ma" in anna_text
    assert 218238 not in set(libraries["unitid"].astype(int))
    assert 164492 not in set(libraries["unitid"].astype(int))


def test_dec14_status_notes_and_top50_rank():
    """Dec 14 notes are current, and the published top 50 order is unchanged."""
    current = pd.read_csv(ROOT / "outputs" / "status_current.csv", dtype=str).fillna("")
    libraries = pd.read_csv(ROOT / "outputs" / "top50_libraries.csv", dtype=str)
    assert list(libraries["residential_rank"].astype(int)) == list(range(1, 51))
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 7, "unitid"].iloc[0]) == 179894
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 16, "unitid"].iloc[0]) == 238078
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 41, "unitid"].iloc[0]) == 140720
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 50, "unitid"].iloc[0]) == 159948
    by_id = _by_unitid(current)
    by_name = current.set_index(current["inst_name"])

    webster = by_id.loc[179894]
    webster_text = webster["status_detail"] + " " + webster["sold_listed_details"] + " " + webster["source_url"]
    assert webster["property_disposition"] == "listed"
    assert webster["buyer_or_broker"] == "Savoy Properties"
    assert webster["status_badge"] == "Open · Campus listed for sale (Savoy Properties)"
    assert webster["checked_at"] == "2026-12-21"
    assert "Jan 5, 2027" in webster_text
    assert "7:30 p.m." in webster_text
    assert "455 E. Lockwood Ave" in webster_text
    assert "no asking price" in webster_text.lower()
    assert "no buyer" in webster_text.lower()
    assert "no book collection" in webster_text.lower()
    assert "newsflash/Home/Detail/1567" in webster_text

    paine = by_id.loc[140720]
    assert paine["status"] == "operating"
    assert paine["status_badge"] == "Open"
    assert paine["checked_at"] == "2026-12-14"
    assert "Dec 9, 2026" in paine["status_detail"]
    assert "New Day" in paine["status_detail"]
    assert "Tywana Hemby" in paine["status_detail"]
    assert "paine-college-rightsize-workforce-address-debt" in paine["source_url"]

    wheeling = by_id.loc[238078]
    assert wheeling["status"] == "operating"
    assert wheeling["status_badge"] == "Open"
    assert wheeling["checked_at"] == "2026-12-14"
    assert "Dec 11, 2026" in wheeling["status_detail"]
    assert "executive session" in wheeling["status_detail"].lower()
    assert "no decisions or motions" in wheeling["status_detail"].lower()
    assert "Bluefield State" in wheeling["status_detail"]
    assert "Glenville State" in wheeling["status_detail"]
    assert "hepc-has-closed-door-meetings" in wheeling["source_url"]

    def sale(name, buyer, price):
        row = by_name.loc[name]
        text = row["status_detail"] + " " + row["source_url"] + " " + row["status_badge"]
        assert row["unitid"] == ""
        assert row["status"] == "operating"
        assert row["sale_price_published"] == price
        assert row["buyer_or_broker"] == buyer
        assert row["checked_at"] == "2026-12-14"
        assert row["status_badge"] == f"Open · Campus sale approved ({price}, {buyer})"
        assert "Dec 11, 2026" in text
        assert "spring 2027" in text
        assert "trustees-approve-sale-penn-state-fayette-mont-alto-and-new-kensington-campus" in text
        return text

    sale("Penn State Fayette", "Fayette County Educational Authority", "$1")
    sale("Penn State Mont Alto", "Pennsylvania DCNR", "$1")
    sale("Penn State New Kensington", "Westmoreland County Industrial Development Corporation", "$1")
    wilkes = sale("Penn State Wilkes-Barre", "Misericordia University", "$5.25M")
    assert "HGC Development" in wilkes

    mansfield = by_name.loc["Commonwealth University of Pennsylvania - Mansfield campus"]
    mansfield_text = mansfield["status_detail"] + " " + mansfield["status_badge"] + " " + mansfield["source_url"]
    assert mansfield["status_badge"] == "Open"
    assert mansfield["checked_at"] == "2026-12-21"
    assert "April 2027" in mansfield_text
    assert "Kate Shaw" in mansfield_text
    assert "vote has not happened" in mansfield_text.lower()
    assert "closure was not approved" in mansfield_text.lower()
    assert "voted to close" not in mansfield_text.lower()
    assert "state-system-delays-vote-on-closing-mansfield-campus" in mansfield_text

    asl = by_id.loc[432348]
    asl_text = asl["status_detail"] + " " + asl["source_url"]
    assert asl["status"] == "operating"
    assert asl["status_badge"] == "Open"
    assert asl["checked_at"] == "2026-12-14"
    assert "Dec 8, 2026" in asl_text
    assert "pursue" in asl_text.lower()
    assert "Grundy" in asl_text
    assert "$3.4M" in asl_text
    assert "not a completed merger" in asl_text.lower()
    assert "appalachian-school-of-law-votes-to-officially-begin-merger-process" in asl_text

    memphis = by_id.loc[220871]
    memphis_text = " ".join(memphis[["status_detail", "sold_listed_details", "library_notes", "source_url", "status_badge"]].astype(str))
    assert memphis["status"] == "closed"
    assert memphis["sale_price_published"] == "$4.3M"
    assert memphis["status_badge"] == "Closed · Campus for sale (Cushman & Wakefield/Commercial Advisors)"
    assert "4.8-acre" in memphis_text
    assert "Joseph Newburger House" in memphis_text
    assert "80,000" in memphis_text
    assert "Memphis City Seminary" in memphis_text
    assert "article/68973" in memphis_text
    assert "article/68944" in memphis_text

    lesley = by_id.loc[166452]
    lesley_text = lesley["status_detail"] + " " + lesley["source_url"] + " " + lesley["status_badge"]
    assert lesley["status"] == "operating"
    assert lesley["sale_price_published"] == "$74,000,000"
    assert lesley["status_badge"] == "Open · Part of campus for sale (Quad at Doble, Cushman & Wakefield)"
    assert "MLS #73592418" in lesley_text
    assert "33 Everett St" in lesley_text
    assert "quad-at-doble" in lesley_text

    park = by_name.loc["National Park College"]
    assert park["unitid"] == ""
    assert park["status"] == "operating"
    assert park["status_badge"] == "Open"
    assert park["checked_at"] == "2026-12-14"
    assert "Dec 1, 2026" in park["status_detail"]
    assert "not open to private buyers" in park["status_detail"].lower()
    assert "not a completed merger" in park["status_detail"].lower()
    assert "university-of-arkansas-system-board-green-lights-merger-plans-with-national/876351" in park["source_url"]


def test_dec21_status_notes_and_top50_rank():
    """Dec 21 notes are current, and the published top 50 order is unchanged."""
    current = pd.read_csv(ROOT / "outputs" / "status_current.csv", dtype=str).fillna("")
    libraries = pd.read_csv(ROOT / "outputs" / "top50_libraries.csv", dtype=str)
    assert list(libraries["residential_rank"].astype(int)) == list(range(1, 51))
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 7, "unitid"].iloc[0]) == 179894
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 48, "unitid"].iloc[0]) == 180258
    assert int(libraries.loc[libraries["residential_rank"].astype(int) == 50, "unitid"].iloc[0]) == 159948
    by_id = _by_unitid(current)
    by_name = current.set_index(current["inst_name"])

    providence = by_id.loc[180258]
    providence_text = providence["status_detail"] + " " + providence["library_notes"] + " " + providence["source_url"]
    assert providence["status"] == "operating"
    assert providence["property_disposition"] == "not_applicable"
    assert providence["status_badge"] == "Open"
    assert providence["checked_at"] == "2026-12-28"
    assert "Dec 16, 2026" in providence_text
    assert "University of Mary" in providence_text
    assert "nine undergraduate" in providence_text
    assert "one graduate" in providence_text
    assert "45,466" in providence_text
    assert "university-mary-offers-university-providence-students-path-forward-faith" in providence_text
    assert "Dec 22, 2026" in providence_text
    assert "Carroll College" in providence_text
    assert "carroll-establishes-teach-out-agreement-support-u-providence-students" in providence_text

    rose = by_id.loc[195234]
    rose_text = rose["status_detail"] + " " + rose["source_url"] + " " + rose["status_badge"]
    assert rose["status"] == "closed"
    assert rose["property_disposition"] == "institutional_sale"
    assert rose["sale_price_published"] == "$3M"
    assert rose["status_badge"] == "Closed · Building sale approved ($3M, St. Peter's Hospital Foundation)"
    assert rose["checked_at"] == "2026-12-21"
    assert "56,000-square-foot" in rose_text
    assert "1009 Madison Ave" in rose_text
    assert "$4M" in rose_text
    assert "90-day" in rose_text
    assert "land-authority-sells-former-saint-rose-building-22583740" in rose_text

    troy = by_name.loc["Troy University - Montgomery campus"]
    troy_text = troy["status_detail"] + " " + troy["source_url"]
    assert troy["unitid"] == ""
    assert troy["status"] == "operating"
    assert troy["property_disposition"] == "listed"
    assert troy["sale_price_published"] == ""
    assert troy["status_badge"] == "Open · Montgomery campus buildings approved for sale"
    assert troy["checked_at"] == "2026-12-21"
    assert "Dec 14, 2026" in troy_text
    assert "8-1" in troy_text
    assert "Whitley Hall" in troy_text
    assert "Bartlett Hall" in troy_text
    assert "troy-university-board-votes-sell-montgomery-campus-property" in troy_text

    usf = by_name.loc["Former USF Sarasota-Manatee campus"]
    usf_text = usf["status_detail"] + " " + usf["source_url"] + " " + usf["status_badge"]
    assert usf["unitid"] == ""
    assert usf["property_disposition"] == "institutional_sale"
    assert usf["sale_price_published"] == ""
    assert usf["status_badge"] == "Institutional transfer · Acquisition financing closed (New College of Florida)"
    assert usf["checked_at"] == "2026-12-21"
    assert "Dec 16, 2026" in usf_text
    assert "32-acre" in usf_text
    assert "Dec 31, 2026" in usf_text
    assert "ncf-completes-landmark-financial-agreement" in usf_text

    limestone = by_id.loc[218238]
    assert limestone["status_badge"] == "Closed · Campus sale pending court confirmation (HTC Global Services)"
    assert "confirmed" not in limestone["status_badge"].lower()
    assert "approved" not in limestone["status_badge"].lower()


def test_run_status_check_does_not_rewrite_the_curated_file(tmp_path):
    curated_src = (ROOT / "data" / "status" / "status_curated.csv").read_bytes()
    dest_dir = tmp_path / "data" / "status"
    dest_dir.mkdir(parents=True)
    curated_path = dest_dir / "status_curated.csv"
    curated_path.write_bytes(curated_src)
    watch_src = ROOT / "outputs" / "watchlist.csv"
    settings = Settings(
        raw={
            "paths": {"raw": "data/raw", "processed": "data/processed", "outputs": "outputs"},
            "status": {"curated_csv": "data/status/status_curated.csv"},
            "scorecard": {},
            "fsa": {},
            "urban": {},
        },
        root=tmp_path,
    )
    table = run_status_check(
        settings,
        top_n=2,
        write_html=False,
        watchlist=watch_src,
        auto_checked_at="2026-10-05",
        scorecard=pd.DataFrame(columns=["unitid", "scorecard_operating"]),
        fsa_closed=pd.DataFrame(columns=["opeid_raw", "closed_name", "closed_date", "unitid"]),
        ipeds=pd.DataFrame(columns=["unitid", "year", "inst_status", "date_closed"]),
    )
    assert curated_path.read_bytes() == curated_src
    assert len(table) == 2
    assert (tmp_path / "outputs" / "status_current.csv").exists()
    refresh = (tmp_path / "outputs" / "status_refresh.md").read_text(encoding="utf-8")
    assert "not modified" in refresh
    curated_ids = set(pd.to_numeric(pd.read_csv(curated_path, dtype=str)["unitid"], errors="coerce").dropna().astype(int))
    for _, row in table.iterrows():
        expected = "curated" if int(row["unitid"]) in curated_ids else ""
        assert row["property_source"] == expected


def test_report_template_mentions_status_without_treating_it_as_a_score():
    from college_closure.report import _html_page

    page = _html_page("", n=1, score_year=2023, caveats="Watch list only.")
    assert ".badge-closed" in page
    assert "Federal data: 2023-24 IPEDS" in page
    assert "2022" not in page


def _ranked_status_rows() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "watchlist_rank": 1,
                "unitid": 1,
                "inst_name": "DeVry-like",
                "state_abbr": "NV",
                "status": "closed",
                "property_disposition": "no_sale_found",
                "status_detail": "Local campus closed; system still operating",
                "auto_ipeds_status": "1",
                "auto_ipeds_date_closed": "",
                "auto_scorecard_operating": "1",
                "risk_score": 0.9,
                "year": 2022,
                "inst_control": 3,
                "source_url": "https://example.edu/devry",
            },
            {
                "watchlist_rank": 2,
                "unitid": 2,
                "inst_name": "Sold Campus",
                "state_abbr": "CA",
                "status": "closed",
                "property_disposition": "sold",
                "buyer_or_broker": "Buyer",
                "sale_price_published": "$1",
                "auto_ipeds_status": "1",
                "auto_scorecard_operating": "",
                "risk_score": 0.8,
                "year": 2022,
                "inst_control": 3,
                "source_url": "https://example.edu/sold",
            },
            {
                "watchlist_rank": 3,
                "unitid": 3,
                "inst_name": "Teach Out",
                "state_abbr": "CA",
                "status": "not_enrolling",
                "property_disposition": "not_applicable",
                "auto_ipeds_status": "1",
                "auto_scorecard_operating": "1",
                "risk_score": 0.7,
                "year": 2022,
                "inst_control": 3,
                "source_url": "https://example.edu/teach",
            },
            {
                "watchlist_rank": 4,
                "unitid": 4,
                "inst_name": "Still Open",
                "state_abbr": "TX",
                "status": "operating",
                "property_disposition": "no_sale_found",
                "auto_ipeds_status": "1",
                "auto_scorecard_operating": "1",
                "risk_score": 0.6,
                "year": 2022,
                "inst_control": 2,
                "source_url": "https://example.edu/open",
            },
            {
                "watchlist_rank": 5,
                "unitid": 5,
                "inst_name": "Directory Closed",
                "state_abbr": "OH",
                "status": "",
                "property_disposition": "",
                "auto_ipeds_status": "4",
                "auto_ipeds_date_closed": "2024-06-01",
                "auto_scorecard_operating": "",
                "risk_score": 0.5,
                "year": 2022,
                "inst_control": 3,
                "source_url": "https://educationdata.urban.org/example",
            },
            {
                "watchlist_rank": 6,
                "unitid": 6,
                "inst_name": "Directory Merged",
                "state_abbr": "NY",
                "status": "",
                "property_disposition": "",
                "auto_ipeds_status": "3",
                "auto_ipeds_date_closed": "",
                "auto_scorecard_operating": "",
                "risk_score": 0.4,
                "year": 2022,
                "inst_control": 2,
            },
            {
                "watchlist_rank": 7,
                "unitid": 7,
                "inst_name": "Scorecard Closed",
                "state_abbr": "FL",
                "status": "",
                "property_disposition": "",
                "auto_ipeds_status": "1",
                "auto_scorecard_operating": "0",
                "risk_score": 0.3,
                "year": 2022,
                "inst_control": 3,
            },
            {
                "watchlist_rank": 8,
                "unitid": 8,
                "inst_name": "Later Open",
                "state_abbr": "WA",
                "status": "",
                "property_disposition": "",
                "auto_ipeds_status": "1",
                "auto_ipeds_date_closed": "",
                "auto_ipeds_year": "2025",
                "auto_scorecard_operating": "1",
                "risk_score": 0.2,
                "year": 2022,
                "inst_control": 3,
            },
            {
                "watchlist_rank": 9,
                "unitid": 9,
                "inst_name": "Acquired Open",
                "state_abbr": "MO",
                "status": "merged_acquired",
                "property_disposition": "institutional_sale",
                "auto_ipeds_status": "1",
                "auto_scorecard_operating": "1",
                "risk_score": 0.1,
                "year": 2022,
                "inst_control": 2,
                "source_url": "https://example.edu/acquired",
            },
            {
                "watchlist_rank": 10,
                "unitid": 10,
                "inst_name": "Too Far",
                "state_abbr": "OR",
                "status": "operating",
                "property_disposition": "no_sale_found",
                "auto_ipeds_status": "1",
                "risk_score": 0.05,
                "year": 2022,
                "inst_control": 2,
            },
        ]
    )


def test_operating_partition_keeps_only_schools_still_operating():
    from college_closure.status import operating_bucket, partition_operating

    table = _ranked_status_rows()
    assert operating_bucket(table.iloc[0]) == "closed"
    assert (
        operating_bucket(
            {
                "status": "",
                "property_disposition": "",
                "auto_ipeds_status": "1",
                "auto_ipeds_date_closed": "2023-01-15",
                "auto_scorecard_operating": "",
            }
        )
        == "closed"
    )
    assert (
        operating_bucket(
            {
                "status": "not_enrolling",
                "property_disposition": "not_applicable",
                "auto_ipeds_status": "4",
                "auto_ipeds_date_closed": "2024-01-01",
                "auto_scorecard_operating": "1",
            }
        )
        == "closed"
    )
    assert (
        operating_bucket(
            {
                "status": "merged_acquired",
                "property_disposition": "not_applicable",
                "auto_ipeds_status": "1",
                "auto_scorecard_operating": "1",
            }
        )
        == "closed"
    )
    assert operating_bucket(
        {
            "status": "operating",
            "property_disposition": "sold",
            "auto_ipeds_status": "1",
            "auto_scorecard_operating": "1",
        }
    ) == "open"
    assert operating_bucket(
        {
            "status": "closed",
            "property_disposition": "sold",
            "auto_ipeds_status": "1",
            "auto_scorecard_operating": "1",
        }
    ) == "closed"
    assert (
        operating_bucket(
            {
                "status": "merged_acquired",
                "property_disposition": "institutional_sale",
                "auto_ipeds_status": "1",
                "auto_scorecard_operating": "1",
            }
        )
        == "open"
    )
    open_df, teach, closed, depth = partition_operating(table, 3)
    assert open_df["inst_name"].tolist() == ["Still Open", "Later Open", "Acquired Open"]
    assert teach["inst_name"].tolist() == ["Teach Out"]
    assert set(closed["inst_name"]) == {
        "DeVry-like",
        "Sold Campus",
        "Directory Closed",
        "Directory Merged",
        "Scorecard Closed",
    }
    assert depth == 9
    placed = set(open_df["inst_name"]) | set(teach["inst_name"]) | set(closed["inst_name"])
    assert "Too Far" not in placed


def test_append_operating_rows_does_not_touch_existing_lines(tmp_path):
    from college_closure.status import CURATED_COLUMNS, append_curated_rows, federal_operating_curated_fields

    path = tmp_path / "status_curated.csv"
    original = (
        ",".join(CURATED_COLUMNS)
        + "\n"
        + "111,1,11,1,Holy Names,CA,closed,Sold the campus,sold,Buyer,2023-05,1000000,"
        + "sold the campus,https://example.edu/sale,2026-10-05,\n"
    )
    path.write_text(original, encoding="utf-8")
    new = federal_operating_curated_fields(
        {
            "unitid": 222,
            "opeid6": "2",
            "opeid8": "22",
            "watchlist_rank": 60,
            "inst_name": "New Open",
            "state_abbr": "TX",
            "auto_ipeds_year": "2025",
            "auto_ipeds_status": "1",
            "auto_scorecard_operating": "1",
        },
        "2026-10-05",
    )
    appended = append_curated_rows(path, [new, new])
    assert len(appended) == 1
    text = path.read_text(encoding="utf-8")
    assert text.startswith(original)
    assert "New Open" in text
    assert "1000000" in text
    assert "https://educationdata.urban.org/api/v1/college-university/ipeds/directory/2025/?unitid=222" in text
    assert append_curated_rows(path, [new]) == []
    assert path.read_text(encoding="utf-8") == text


def test_operating_report_sections_list_rank_score_and_sources(tmp_path):
    from college_closure.report import write_operating_report

    table = _ranked_status_rows()
    table["oncampus_housing"] = 0
    table["dormitory_capacity"] = 0
    table["housing_year"] = 2023
    table["own_campus"] = ""
    table["acreage"] = ""
    table["campus_source_url"] = ""
    table["image_url"] = ""
    table["image_credit_url"] = ""
    table["image_license"] = ""
    table["image_author"] = ""
    residential = {
        "Still Open": (100, "12", "https://example.edu/campus", "https://commons.wikimedia.org/wiki/Special:FilePath/Example.jpg?width=400"),
        "Acquired Open": (40, "", "https://example.edu/acquired-campus", ""),
        "Too Far": (80, "5", "https://example.edu/far-campus", ""),
    }
    for name, (cap, acres, source, image) in residential.items():
        mask = table["inst_name"] == name
        table.loc[mask, "oncampus_housing"] = 1
        table.loc[mask, "dormitory_capacity"] = cap
        table.loc[mask, "own_campus"] = "yes"
        table.loc[mask, "acreage"] = acres
        table.loc[mask, "campus_source_url"] = source
        table.loc[mask, "image_url"] = image
        table.loc[mask, "image_credit_url"] = "https://commons.wikimedia.org/wiki/File:Example.jpg" if image else ""
        table.loc[mask, "image_license"] = "CC BY 4.0" if image else ""
        table.loc[mask, "image_author"] = "Example Photographer" if image else ""
    table["lat"] = ""
    table["lon"] = ""
    table.loc[table["inst_name"] == "Still Open", ["lat", "lon"]] = ["30.250000", "-97.750000"]
    table.loc[table["inst_name"] == "Later Open", ["lat", "lon"]] = ["41.500000", "-81.600000"]
    table.loc[table["inst_name"] == "DeVry-like", ["lat", "lon"]] = ["36.170000", "-115.140000"]
    path = tmp_path / "top50_report.html"
    stats = write_operating_report(path, table, table, open_n=3, score_year=2022)
    page = path.read_text(encoding="utf-8")
    assert stats["n_open"] == 3
    assert stats["depth"] == 10
    assert "Federal data: 2023-24 IPEDS" in page
    assert "Teach-out / not enrolling" not in page
    assert "Closed or defunct" not in page
    assert "Excluded: no on-campus dorms" not in page
    assert "Insufficient data" not in page
    assert 'src="../docs/cover.png"' in page
    assert "No photo found" in page
    assert "Example Photographer" in page
    assert "CC BY 4.0" in page
    assert "12 acres" in page
    assert "small housing" in page
    assert "<h2>1. Still Open</h2>" in page
    assert "Teach Out" not in page
    assert "DeVry-like" not in page
    assert "Later Open" not in page
    still = (
        "https://www.google.com/maps/@?api=1&amp;map_action=map"
        "&amp;center=30.25,-97.75&amp;zoom=17&amp;basemap=satellite"
    )
    later = (
        "https://www.google.com/maps/@?api=1&amp;map_action=map"
        "&amp;center=41.5,-81.6&amp;zoom=17&amp;basemap=satellite"
    )
    devry = (
        "https://www.google.com/maps/@?api=1&amp;map_action=map"
        "&amp;center=36.17,-115.14&amp;zoom=17&amp;basemap=satellite"
    )
    assert still in page
    assert "Satellite view" in page
    assert later not in page
    assert devry not in page
    assert "Sold Campus" not in page


def test_status_refresh_workflow_survives_pr_creation_refusal():
    text = (ROOT / ".github/workflows/status-refresh.yml").read_text(encoding="utf-8")
    assert "contents: write" in text
    assert 'branch="status-refresh"' in text
    assert "GITHUB_STEP_SUMMARY" in text
    assert "compare/main...status-refresh" in text
    assert "elif gh pr create" in text
    assert "Pull request was not created" in text
    assert text.strip().endswith("exit 0")
    assert "git push --force-with-lease origin" in text
