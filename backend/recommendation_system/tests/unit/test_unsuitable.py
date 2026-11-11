"""Places never planned or shown (places/unsuitable.py), checked against the real places that got through before:
gone ones (Euclid Beach Park, Mamnoon, "Cascabel (closed)"), and ones that reopened and must stay (the Palmer House).
"""

from datetime import date
from unittest.mock import MagicMock

import pytest

from recommendation_system.config import get_recommender_config
from recommendation_system.domain import Candidate, LatLng, Place
from recommendation_system.places import unsuitable
from recommendation_system.places.parsing import parse_place
from recommendation_system.places.wikimedia import gone
from recommendation_system.schemas import Activity, Day, LatLngOut, Recommendation
from recommendation_system.search.common import CandidateCollector

HERE = LatLng(41.39, 2.17)


@pytest.fixture(scope="module")
def config():
    return get_recommender_config()


@pytest.fixture(autouse=True)
def fresh_known_gone():
    unsuitable.known_gone.clear()
    yield
    unsuitable.known_gone.clear()


# --- Gone, by the article's opening (found in stored trips) ---

@pytest.mark.parametrize("about", [
    "Euclid Beach Park was an amusement park located on the southern shore of Lake Erie in the Collinwood neighborhood.",
    "Mamnoon (stylized in lowercase as mamnoon) was a restaurant on Capitol Hill in Seattle, Washington, United States.",
    "The Cuckooland Museum, previously known as the Cuckoo Clock Museum, was a private museum that exhibited cuckoo clocks.",
    "The Women's Museum: An Institute for the Future was a museum located inside Fair Park in Dallas, Texas.",
    "The Sky Ride was an attraction built for the Century of Progress, the 1933 world's fair in Chicago, Illinois.",
    "The Palace Theatre (also known as The Palace) was an entertainment venue located in Melbourne, Australia.",
    "The Maxwell House Hotel was a major hotel in downtown Nashville.",
    "Maíz is a small chain of Mexican restaurants in Seattle. The original nixtamaleria has since closed.",
    "Clifford Pier was a former pier beside Collyer Quay. The pier ceased operations in 2006.",
])
def test_an_article_saying_the_place_is_gone(config, about):
    assert unsuitable.article_says_gone(about, config)


@pytest.mark.parametrize("about", [
    # Closed in a year, then opened again: still there.
    "The Palmer House – A Hilton Hotel is a historic hotel in Chicago's Loop area. The hotel closed in 2020 and reopened.",
    "Theatre Royal Sydney is a theatre in Sydney, Australia. It closed in 2016 and reopened in 2021.",
    # "Former" what it was, but still a place to see; past tense later in the article.
    "St Mary's Chapel is a former Anglican parish church in the village of High Legh, Cheshire, England.",
    "Hanley Park is an urban park in Stoke-on-Trent, England. Officially opened on 20 June 1897, it was a popular park.",
    "Jodrell Bank Observatory in Cheshire, England, hosts a number of radio telescopes. It was established in 1945.",
    "Heighley Castle is a ruined medieval castle near Madeley, Staffordshire. It was a royal castle.",
    # Found wrongly by a first version of the rule, in stored trips: both are still there to see.
    "The Theatre of Marcellus (Latin: Theatrum Marcelli) was an ancient open-air theatre in Rome, built in 13 BC.",
    "The Manly Art Gallery and Museum, located in Manly, New South Wales, was the first metropolitan regional gallery.",
    # Closed to the public for a while, then open again (or about to be): still there.
    "Cecilienhof Palace is a palace in Potsdam. It closed to the public on 1 November 2024, for renovations.",
    "The Edgar Allan Poe House and Museum is a row home in Baltimore. The museum closed to the public in October 2012.",
    None,
])
def test_an_article_about_a_place_still_there(config, about):
    assert not unsuitable.article_says_gone(about, config)


def test_a_short_description_saying_permanently_closed_is_gone(config):
    assert gone("Permanently closed restaurant in Paris", config)


# --- Gone, by name or by OpenStreetMap ---

@pytest.mark.parametrize(("name", "closed"), [
    ("Henry Wahner's (Closed)", True),
    ("Cascabel (closed)", True),
    ("Joe's Diner - permanently closed", True),
    ("Old Mill Café [defunct]", True),
    ("Closed Loop Brewing", False),
    ("Disclosed Coffee", False),
    ("The Closed Door Speakeasy", False),
])
def test_a_name_marked_closed(config, name, closed):
    assert unsuitable.name_says_closed(name, config) is closed


@pytest.mark.parametrize(("raw", "is_gone"), [
    ({"disused:amenity": "restaurant", "name": "Luigi's"}, True),
    ({"was:shop": "bakery"}, True),
    ({"abandoned:tourism": "attraction"}, True),
    ({"amenity": "cafe", "end_date": "2019"}, True),
    ({"amenity": "cafe", "end_date": "2099-05"}, False),
    ({"amenity": "cafe"}, False),
])
def test_openstreetmap_marking_a_place_gone(raw, is_gone):
    assert unsuitable.osm_says_gone(raw, today=date(2026, 6, 1)) is is_gone


def test_a_place_osm_marks_disused_is_never_parsed(config):
    feature = {"properties": {"name": "Luigi's", "lat": 41.39, "lon": 2.17, "categories": ["catering.restaurant"],
                              "datasource": {"raw": {"disused:amenity": "restaurant"}}}}
    assert parse_place(feature, config) is None


# --- The blocklist ---

@pytest.mark.parametrize(("name", "description", "is_blocked"), [
    ("Westboro Baptist Church", "Church in Topeka, Kansas", True),
    ("Some Hall", "White supremacist organization headquarters", True),
    ("Klan meeting hall", "Ku Klux Klan meeting hall", True),
    # Its history names the Klan (the 1963 bombing), but it's a church, and that's what its description says.
    ("16th Street Baptist Church", "Church in Birmingham, Alabama", False),
    ("National Civil Rights Museum", "Museum in Memphis, Tennessee", False),
    ("Whitehall Palace", "Former palace in London", False),
])
def test_the_blocklist_reads_names_and_descriptions(config, name, description, is_blocked):
    assert unsuitable.blocked(name, description, None, config) is is_blocked


def test_the_blocklist_by_wikidata_id(config):
    listed = config.model_copy(deep=True)
    listed.sources.blocked_place_wikidata = ["Q999"]
    assert unsuitable.blocked("A place", None, "Q999", listed)
    assert not unsuitable.blocked("A place", None, "Q1000", listed)


# --- While searching ---

def _pool(config) -> CandidateCollector:
    return CandidateCollector(lambda place: Candidate(place=place, category="landmark", segment="stop:0"), config)


def test_searching_never_takes_a_closed_blocked_or_known_gone_place(config):
    unsuitable.known_gone.add(None, ["Q42"])
    pool = _pool(config)
    for name, wikidata in [("Cascabel (closed)", None), ("Westboro Baptist Church", None), ("Euclid Beach", "Q42"),
                           ("Sagrada Família", "Q48435")]:
        pool.add(Place(id=name, name=name, location=HERE, wikidata=wikidata))
    assert [c.place.name for c in pool.candidates] == ["Sagrada Família"]


# --- A plan, after its places' details arrive or when it's read ---

def _act(name: str, about: str, must_visit: bool = False) -> Activity:
    return Activity(place_id=f"Q{abs(hash(name)) % 10**6}", name=name, category="museum", start_time="10:00",
                    end_time="11:00", about=about, must_visit=must_visit)


def _rec(place_id: str, name: str, about: str) -> Recommendation:
    return Recommendation(place_id=place_id, name=name, location=LatLngOut(lat=1, lng=1), category="museum", score=1,
                          score_breakdown={}, reasons=[], status="suggested", rank=1, segment="stop:0", about=about,
                          fetched_at="2026-05-01T00:00:00Z")


def test_a_plan_leaves_out_what_its_articles_show_gone_and_remembers_them(config):
    gone_act = _act("Mamnoon", "Mamnoon was a restaurant on Capitol Hill in Seattle.")
    kept_act = _act("Pike Place Market", "Pike Place Market is a public market in Seattle.")
    asked_for = _act("Old Diner", "Old Diner was a restaurant in Seattle.", must_visit=True)  # the traveler asked
    days = [Day(date="2026-06-01", day_index=0, kind="explore", stop_name="Seattle",
                activities=[gone_act, kept_act, asked_for])]
    recs = [_rec("Q1", "Euclid Beach Park", "Euclid Beach Park was an amusement park in Cleveland."),
            _rec("Q2", "Cleveland Museum of Art", "The Cleveland Museum of Art is an art museum in Cleveland.")]
    db = MagicMock()
    dropped = unsuitable.drop_from_plan(days, recs, config, db)
    assert set(dropped) == {"Mamnoon", "Euclid Beach Park"}
    assert [a.name for a in days[0].activities] == ["Pike Place Market", "Old Diner"]
    assert [r.name for r in recs] == ["Cleveland Museum of Art"]
    assert "Q1" in unsuitable.known_gone and gone_act.place_id in unsuitable.known_gone  # never picked again
    written = db.collection.return_value.document.return_value.set.call_args
    assert written.kwargs == {"merge": True}


def test_a_plan_keeps_places_that_reopened(config):
    days = [Day(date="2026-06-01", day_index=0, kind="explore", stop_name="Chicago", activities=[
        _act("The Palmer House Hilton", "The Palmer House is a historic hotel in Chicago. It closed in 2020 and reopened.")])]
    assert unsuitable.drop_from_plan(days, [], config) == []
    assert len(days[0].activities) == 1


def test_known_gone_places_are_read_back_from_firestore(config):
    db = MagicMock()
    snap = MagicMock(exists=True)
    snap.to_dict.return_value = {"goneWikidata": ["Q7", "Q8"]}
    db.collection.return_value.document.return_value.get.return_value = snap
    unsuitable.known_gone.refresh(db)
    assert "Q7" in unsuitable.known_gone and "Q9" not in unsuitable.known_gone
