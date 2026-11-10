import json
import urllib.error
import urllib.parse

import pytest

from mapcore import geo, places, tools
from mapcore.places import CACHE_SECONDS, MAX_QUERY_LENGTH, Places, pick
from mapcore.tools import HANDLERS

FLORE = {
    "type": "Feature",
    "properties": {
        "name": "Café de Flore",
        "osm_value": "cafe",
        "housenumber": "172",
        "street": "Boulevard Saint-Germain",
        "city": "Paris",
        "country": "France",
    },
    "geometry": {"type": "Point", "coordinates": [2.3326, 48.8541]},
}


class Fake:
    """Stands in for the network, the clock and sleep."""

    def __init__(self, features=(FLORE,), error=None, body=None):
        self.features, self.error, self.body = list(features), error, body
        self.urls, self.sleeps = [], []
        self.now = 100.0

    def download(self, url):
        self.urls.append(url)
        if self.error:
            raise self.error
        return self.body if self.body is not None else json.dumps({"features": self.features}).encode()

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def places(self):
        return Places(download=self.download, clock=self.clock, sleep=self.sleep)

    def query(self, index=-1):
        return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.urls[index]).query))


def http_error(code):
    return urllib.error.HTTPError("https://photon.komoot.io/api/", code, "no", {}, None)


def test_result_is_clean_and_links_to_google():
    place = Fake().places().search("flore")[0]
    assert place["name"] == "Café de Flore" and place["kind"] == "cafe"
    assert place["address"] == "172 Boulevard Saint-Germain, Paris, France"
    assert (place["lat"], place["lon"]) == (48.8541, 2.3326)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(place["google_maps_url"]).query)
    assert place["google_maps_url"].startswith("https://www.google.com/maps/search/?api=1&")
    assert query["query"] == ["Café de Flore, 172 Boulevard Saint-Germain, Paris, France"]


def test_search_text_cannot_add_url_parameters():
    fake = Fake()
    fake.places().search("a&bbox=1,2,3,4")
    assert fake.query() == {"q": "a&bbox=1,2,3,4", "limit": "5", "lang": "en"}


def test_visible_area_and_ranking_are_sent():
    fake = Fake()
    fake.places().search("cafe", 3, bbox=[2.3, 48.8, 2.4, 48.9], near=(48.85, 2.35))
    assert fake.query() == {"q": "cafe", "limit": "3", "lang": "en", "bbox": "2.30000,48.80000,2.40000,48.90000", "lat": "48.850", "lon": "2.350"}


def test_repeat_is_answered_from_memory_until_it_expires():
    fake = Fake()
    places = fake.places()
    places.search("flore")
    places.search("flore")
    assert len(fake.urls) == 1 and fake.sleeps == []
    fake.now += CACHE_SECONDS + 1
    places.search("flore")
    assert len(fake.urls) == 2


def test_calls_are_a_second_apart():
    fake = Fake()
    places = fake.places()
    places.search("one")
    places.search("two")
    assert fake.sleeps == [1.0]


@pytest.mark.parametrize("query", [None, 5, "", "   ", "x" * (MAX_QUERY_LENGTH + 1)])
def test_bad_query_makes_no_request(query):
    fake = Fake()
    with pytest.raises(geo.GeoError):
        fake.places().search(query)
    assert fake.urls == []


@pytest.mark.parametrize("limit", [0, 11, "3", True])
def test_bad_limit_makes_no_request(limit):
    fake = Fake()
    with pytest.raises(geo.GeoError):
        fake.places().search("x", limit)
    assert fake.urls == []


@pytest.mark.parametrize("fake,message", [
    (Fake(error=http_error(429)), "limiting requests"),
    (Fake(error=http_error(500)), "HTTP 500"),
    (Fake(error=OSError("no route")), "unavailable"),
    (Fake(error=TimeoutError()), "unavailable"),
    (Fake(body=b"<html>"), "unavailable"),
    (Fake(body=b'{"features": 5}'), "unavailable"),
    (Fake(body=b"[]"), "unavailable"),
    (Fake(body=b"x" * 2_000_001), "unavailable"),
])
def test_failures_are_readable_and_warn_against_guessing(fake, message):
    with pytest.raises(geo.GeoError) as error:
        fake.places().search("x")
    assert message in str(error.value) and "Do not guess coordinates" in str(error.value)


def test_a_failure_is_not_remembered():
    fake = Fake(error=OSError())
    places = fake.places()
    with pytest.raises(geo.GeoError):
        places.search("x")
    fake.error = None
    assert places.search("x")


@pytest.mark.parametrize("feature", [
    "nope",
    {"properties": {"name": "No geometry"}},
    {"properties": {"name": "Bad"}, "geometry": {"coordinates": [999, 1]}},
    {"properties": {"name": "Text"}, "geometry": {"coordinates": ["1", "2"]}},
    {"properties": {}, "geometry": {"coordinates": [1, 2]}},
])
def test_unusable_entries_are_dropped(feature):
    assert Fake([feature, FLORE]).places().search("x") == Fake().places().search("x")


def test_long_text_is_cut():
    feature = {"properties": {"name": "n" * 500}, "geometry": {"coordinates": [1, 2]}}
    assert len(Fake([feature]).places().search("x")[0]["name"]) == 120


@pytest.fixture
def search(store, monkeypatch):
    fake = Fake()
    monkeypatch.setattr(tools, "store", store)
    monkeypatch.setattr(tools, "place_search", fake.places())

    def run(**args):
        return json.loads(HANDLERS["map_search_places"](args))

    run.fake = fake
    return run


def test_tool_returns_places_and_leaves_the_map_alone(search, store):
    before = store.sync(0)["seq"]
    answer = search(query="flore")
    assert answer["count"] == 1 and "OpenStreetMap" in answer["attribution"]
    assert store.sync(0)["seq"] == before


def test_tool_says_when_nothing_was_found(search):
    search.fake.features = []
    answer = search(query="nothing")
    assert answer["count"] == 0 and "Nothing found" in answer["note"]


def test_visible_area_needs_an_open_map(search):
    assert "map_open" in search(query="cafe", area="visible_map")["error"]
    assert search.fake.urls == []


def test_visible_area_uses_the_page_bounds(search, store):
    store.report_page({"bounds": {"west": 2, "south": 48, "east": 3, "north": 49}, "camera": {"lat": 48.5, "lon": 2.5}})
    search(query="cafe", area="visible_map")
    assert search.fake.query()["bbox"] == "2.00000,48.00000,3.00000,49.00000"


def test_view_across_the_date_line_ranks_by_distance(search, store):
    store.report_page({"bounds": {"west": 170, "south": -20, "east": 190, "north": 0}, "camera": {"lat": -10, "lon": 180}})
    search(query="cafe", area="visible_map")
    sent = search.fake.query()
    assert "bbox" not in sent and sent["lat"] == "-10.000"


def test_unknown_area_is_refused(search):
    assert "area must be" in search(query="x", area="moon")["error"]


def feature(name, city, lon=2.0, lat=48.0, country="France"):
    return {"properties": {"name": name, "city": city, "country": country}, "geometry": {"coordinates": [lon, lat]}}


@pytest.mark.parametrize("name,where,expected,quality", [
    ("Cafe de Flore", "Paris, France", "Café de Flore", "exact"),
    ("Cafe Flore", "Paris", "Café de Flore", "close"),
    ("Cafe de Flore", "Tokyo, Japan", None, ""),
    ("Zebra Moon Bistro", "Paris", None, ""),
])
def test_pick_needs_both_the_name_and_the_area(name, where, expected, quality):
    places_found = Fake([feature("Café de Flore", "Paris")]).places().search("x")
    match, found = pick(places_found, name, where)
    assert (match["name"] if match else None, found) == (expected, quality)


@pytest.mark.parametrize("found,name,where,expected", [
    ("Sensoji Hospital", "Sensoji", "Tokyo, Japan", None),
    ("Ebisu-Minami", "Afuri Ebisu", "Ebisu, Tokyo, Japan", None),
    ("Ichiran", "Ichiran Shibuya", "Shibuya, Tokyo, Japan", "close"),
    ("Blue Bottle", "Blue Bottle Coffee", "Oakland, California", "close"),
    ("Sensō-ji", "Sensoji", "Tokyo, Japan", "exact"),
])
def test_pick_on_real_near_misses(found, name, where, expected):
    city = where.split(",")[0] if "Tokyo" not in where else "Tokyo"
    candidates = Fake([feature(found, city)]).places().search("x")
    assert (pick(candidates, name, where)[1] or None) == expected


def test_pick_prefers_the_exact_name_over_an_earlier_close_one():
    found = Fake([feature("Tokyo Towers Sea Tower", "Tokyo"), feature("Tokyo Tower", "Tokyo")]).places().search("x")
    assert pick(found, "Tokyo Tower", "Tokyo, Japan")[0]["name"] == "Tokyo Tower"


@pytest.fixture
def plot(store, monkeypatch):
    fake = Fake([])
    answers = {}
    fake.download = lambda url: (
        fake.urls.append(url),
        json.dumps({"features": answers.get(fake.query()["q"], [])}).encode(),
    )[1]
    monkeypatch.setattr(tools, "store", store)
    monkeypatch.setattr(tools, "place_search", fake.places())
    monkeypatch.setattr(tools, "ACK_WAIT_SECONDS", 0)

    def run(*items, **args):
        return json.loads(HANDLERS["map_plot_places"]({"places": list(items), **args}))

    run.fake, run.answers = fake, answers
    return run


PARIS = {"name": "Café de Flore", "where": "Paris, France"}
ROME = {"name": "Roscioli", "where": "Rome, Italy"}


def test_plot_pins_each_found_place_and_shows_them(plot, store):
    plot.answers["Café de Flore, Paris, France"] = [feature("Café de Flore", "Paris", 2.3, 48.8)]
    plot.answers["Roscioli, Rome, Italy"] = [feature("Roscioli", "Rome", 12.4, 41.9, "Italy")]
    answer = plot(PARIS, ROME)
    assert [p["name"] for p in answer["placed"]] == ["Café de Flore", "Roscioli"] and answer["not_placed"] == []
    assert answer["placed"][0]["google_maps_url"].startswith("https://www.google.com/maps/")
    state = store.state()
    assert [pin["label"] for pin in state["pins"]] == ["Café de Flore", "Roscioli"]
    assert state["camera"]["lat"] == pytest.approx(45.35) and 2 <= state["camera"]["zoom"] < 14


def test_a_single_place_gets_a_close_camera(plot, store):
    plot.answers["Café de Flore, Paris, France"] = [feature("Café de Flore", "Paris")]
    plot(PARIS)
    assert store.state()["camera"]["zoom"] == 14


def test_plot_can_leave_the_camera_alone(plot, store):
    plot.answers["Café de Flore, Paris, France"] = [feature("Café de Flore", "Paris")]
    plot(PARIS, fly=False)
    assert store.state()["camera"] is None and len(store.state()["pins"]) == 1


def test_wrong_place_is_reported_not_pinned(plot, store):
    plot.answers["Café de Flore, Paris, France"] = [feature("Café de Flore", "Lyon")]
    answer = plot(PARIS)
    assert answer["placed"] == [] and store.state()["pins"] == []
    assert answer["not_placed"][0]["candidates"][0]["address"] == "Lyon, France"
    assert "delivery" not in answer


def test_nothing_found_is_reported(plot):
    assert plot(PARIS)["not_placed"][0]["name"] == "Café de Flore"


def test_plotting_again_does_not_duplicate_pins(plot, store):
    plot.answers["Café de Flore, Paris, France"] = [feature("Café de Flore", "Paris")]
    plot(PARIS)
    plot(PARIS)
    assert len(store.state()["pins"]) == 1


def test_lookup_failure_keeps_earlier_pins_and_stops_calling(plot, store, monkeypatch):
    plot.answers["Café de Flore, Paris, France"] = [feature("Café de Flore", "Paris")]
    calls = []

    def search(query, limit):
        calls.append(query)
        if len(calls) > 1:
            raise geo.GeoError("Place search is unavailable right now. Do not guess coordinates.")
        return tools.places._result(plot.answers[query][0]) and [tools.places._result(plot.answers[query][0])]

    monkeypatch.setattr(tools.place_search, "search", search)
    answer = plot(PARIS, ROME, {"name": "Third", "where": "Oslo"})
    assert len(answer["placed"]) == 1 and len(store.state()["pins"]) == 1 and len(calls) == 2
    assert [item["name"] for item in answer["not_placed"]] == ["Roscioli", "Third"]
    assert all("unavailable" in item["reason"] for item in answer["not_placed"])


def test_time_budget_returns_the_rest(plot, monkeypatch):
    monkeypatch.setattr(tools, "PLOT_BUDGET_SECONDS", -1)
    answer = plot(PARIS, ROME)
    assert answer["placed"] == [] and len(answer["not_placed"]) == 2 and plot.fake.urls == []
    assert "Ran out of time" in answer["not_placed"][0]["reason"]


@pytest.mark.parametrize("places_arg", [
    None, [], "x", ["x"], [{"name": "A"}], [{"where": "B"}], [{"name": "", "where": "B"}],
    [{"name": "A", "where": 5}], [{"name": "A", "where": "B" * 121}], [{"name": "A", "where": "B"}] * 13,
])
def test_bad_plot_request_makes_no_lookup(plot, places_arg):
    answer = json.loads(HANDLERS["map_plot_places"]({"places": places_arg}))
    assert "error" in answer and plot.fake.urls == []


def test_queries_try_city_before_street_address():
    assert places.queries("Ramen Break Beats", "4-21-19 Meguro, Meguro-ku, Tokyo, Japan") == [
        "Ramen Break Beats, Tokyo, Japan",
        "Ramen Break Beats, 4-21-19 Meguro, Meguro-ku, Tokyo, Japan",
    ]
    assert places.queries("Louvre", "Paris, France") == ["Louvre, Paris, France"]
