"""Twenty difficult prompts and ten unseen ones, each a full evaluation from the wording to the finished searches.

Expected answers were written before the first run. By default this checks how the
prompts are read; --browser N runs prompt N through the extension against the local
stand-ins. Needs extension.service running:  python -m extension.tests.hard [--browser N]
"""

import argparse
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

TODAY = "2026-12-28"  # a Monday
F, H = "flights", "hotels"
# messages, then for each search asked for: the fields that must match exactly
HARD = [
    # 1-5: both searches, with one detail that belongs to only one of them
    (["My parents (2 adults) and I are off to Rome from Manchester, 14 to 21 March. They hate stairs so wheelchair "
      "accessible hotel please, and I just need my own ticket, nonstop, nothing over 250 dollars"],
     {F: {"origin": "Manchester", "destination": "Rome", "date": "2027-03-14", "return": "2027-03-21",
          "nonstop": True, "max_price_usd": 250},
      H: {"location": "Rome, Italy", "check_in": "2027-03-14", "check_out": "2027-03-21", "adults": 3,
          "amenities": ["Wheelchair accessible"], "max_price_usd": None}}),
    (["Business class ORD-NRT leaving 5 April and home on the 16th, but I only need a hotel in Tokyo for the first "
      "three nights, 4 stars or better, max $300 a night"],
     {F: {"origin": "Chicago", "destination": "Tokyo", "date": "2027-04-05", "return": "2027-04-16",
          "cabin": "business", "max_price_usd": None},
      H: {"location": "Tokyo, Japan", "check_out": "2027-04-08", "stars": [4, 5], "max_price_usd": 300}}),
    (["taking the kids to maui spring break march 20-27, we live in portland oregon. flights + a condo w/ kitchen "
      "and pool for me, my husband and our 2 kids"],
     {F: {"origin": "Portland", "destination": "Kahului", "date": "2027-03-20", "return": "2027-03-27"},
      H: {"location": "Maui, Hawaii", "surface": "vacation_rentals", "check_in": "2027-03-20",
          "check_out": "2027-03-27", "adults": 2, "amenities": ["Pool", "Kitchen"]}}),
    (["Fly to Barcelona on Feb 10 from Dublin on Ryanair, one way. I'm staying 4 nights in a hotel with breakfast "
      "before taking the train to Madrid"],
     {F: {"origin": "Dublin", "destination": "Barcelona", "date": "2027-02-10", "trip": "one_way",
          "airline": "Ryanair"},
      H: {"location": "Barcelona, Spain", "check_in": "2027-02-10", "check_out": "2027-02-14",
          "amenities": ["Free breakfast"]}}),
    (["necesito vuelo de Ciudad de México a Cancún del 3 al 8 de febrero y un hotel de cinco estrellas para dos con "
      "piscina"],
     {F: {"origin": "Mexico City", "destination": "Cancun", "date": "2027-02-03", "return": "2027-02-08"},
      H: {"check_in": "2027-02-03", "check_out": "2027-02-08", "stars": [5], "adults": 2, "amenities": ["Pool"]}}),
    # 6-10: flights with awkward dates, corrections and exclusions
    (["Boston to Denver, no wait, make that Salt Lake City, on the second of February, back three days later"],
     {F: {"origin": "Boston", "destination": "Salt Lake City", "date": "2027-02-02", "return": "2027-02-05"}}),
    (["My meeting in Frankfurt is on Tuesday January 19. Get me there from Oslo the evening before and home the day "
      "after the meeting, premium economy, anything but Lufthansa"],
     {F: {"origin": "Oslo", "destination": "Frankfurt", "date": "2027-01-18", "return": "2027-01-20",
          "cabin": "premium economy", "airline": None}}),
    (["quickest way from JFK to LHR this Saturday, direct only, carry-on only, must leave before 10am, BA"],
     {F: {"origin": "New York", "destination": "London", "date": "2027-01-02", "nonstop": True, "carry_on_bags": 1,
          "departure_before_hour": 10, "airline": "British Airways"}}),
    (["I'm in Bali until the 12th of January and then need to get home to Melbourne, first or business, whatever, "
      "just not economy"],
     {F: {"origin": "Denpasar", "destination": "Melbourne", "date": "2027-01-12", "trip": "one_way"}}),
    (["Two weeks in Japan starting March 29, flying into Osaka from Vancouver, under $1,400, one stop is fine"],
     {F: {"origin": "Vancouver", "destination": "Osaka", "date": "2027-03-29", "return": "2027-04-12",
          "max_price_usd": 1400, "nonstop": False}}),
    # 11-15: stays
    (["anniversary weekend in Napa Feb 12-14, somewhere really well reviewed with a spa and hot tub, just the two of "
      "us, budget is 450 a night"],
     {H: {"location": "Napa, California", "check_in": "2027-02-12", "check_out": "2027-02-14", "adults": 2,
          "min_rating": 4.0, "amenities": ["Hot tub", "Spa"], "max_price_usd": 450}}),
    (["Need a place for 5 of us near Fenway Park from the Friday after next for two nights, free parking a must"],
     {H: {"location": "Boston, Massachusetts", "check_in": "2027-01-08", "check_out": "2027-01-10", "adults": 5,
          "amenities": ["Free parking"]}}),
    (["layover hotel in Doha, I land January 30 late and fly out Feb 1 in the morning, needs a gym, travelling "
      "solo"],
     {H: {"location": "Doha, Qatar", "check_in": "2027-01-30", "check_out": "2027-02-01", "adults": 1,
          "amenities": ["Fitness center"]}}),
    (["We want a dog friendly villa in Tuscany from 1 June for ten days, four adults, rated 4.5 or higher, with a "
      "pool"],
     {H: {"location": "Tuscany, Italy", "surface": "vacation_rentals", "check_in": "2027-06-01",
          "check_out": "2027-06-11", "adults": 4, "min_rating": 4.5, "amenities": ["Pool", "Pet-friendly"]}}),
    (["Hotel Amsterdam 24/4 - 27/4 2 personen met ontbijt en gratis wifi, minimaal 3 sterren"],
     {H: {"location": "Amsterdam, Netherlands", "check_in": "2027-04-24", "check_out": "2027-04-27", "adults": 2,
          "amenities": ["Free Wi-Fi", "Free breakfast"], "stars": [3, 4, 5]}}),
    # 16-20: conversations
    (["Lisbon to Paris Feb 5 to Feb 9 and a hotel there for two", "push the whole trip back a week"],
     {F: {"origin": "Lisbon", "destination": "Paris", "date": "2027-02-12", "return": "2027-02-16"},
      H: {"location": "Paris, France", "check_in": "2027-02-12", "check_out": "2027-02-16", "adults": 2}}),
    (["flights and a hotel in Vienna, from London, May 3 to May 7", "make it Prague instead"],
     {F: {"origin": "London", "destination": "Prague", "date": "2027-05-03", "return": "2027-05-07"},
      H: {"location": "Prague, Czechia", "check_in": "2027-05-03", "check_out": "2027-05-07"}}),
    (["first class Dallas to Seattle Jan 15 to Jan 19 and a 5 star hotel", "first class is too expensive, economy is "
      "fine"],
     {F: {"origin": "Dallas", "destination": "Seattle", "date": "2027-01-15", "return": "2027-01-19",
          "cabin": "economy"}}),
    (["hotel in Athens April 10 to 14 with a pool, 4 star", "actually any class is ok but it needs breakfast too"],
     {H: {"location": "Athens, Greece", "check_in": "2027-04-10", "check_out": "2027-04-14", "stars": [],
          "amenities": ["Pool", "Free breakfast"]}}),
    (["Toronto to Miami Feb 18 to 22 nonstop", "can you find somewhere to stay too, on the beach, under $250 a night"],
     {H: {"location": "Miami, Florida", "check_in": "2027-02-18", "check_out": "2027-02-22",
          "amenities": ["Beach access"], "max_price_usd": 250}}),
]


# Written after the code was fixed for the prompts above, to see how it copes with wording it was not tuned on.
UNSEEN = [
    (["wedding in Charleston on Saturday February 20, me and my girlfriend, get us a hotel from the day before until "
      "Monday, breakfast would be nice, no more than $220 per night"],
     {H: {"location": "Charleston, South Carolina", "check_in": "2027-02-19", "check_out": "2027-02-22", "adults": 2,
          "amenities": ["Free breakfast"], "max_price_usd": 220}}),
    (["Need to be in Zurich March 9 for work. Flying Swiss from Porto on the 8th, back on the 11th, and a room close "
      "to the station with wifi"],
     {F: {"origin": "Porto", "destination": "Zurich", "date": "2027-03-08", "return": "2027-03-11",
          "airline": "Swiss"},
      H: {"location": "Zurich, Switzerland", "check_in": "2027-03-08", "check_out": "2027-03-11",
          "amenities": ["Free Wi-Fi"]}}),
    (["cheapest premium economy seats LAX to Auckland around May 20, coming back 3 weeks later"],
     {F: {"origin": "Los Angeles", "destination": "Auckland", "date": "2027-05-20", "return": "2027-06-10",
          "cabin": "premium economy"}}),
    (["Je cherche un vol direct de Lyon à Lisbonne le 6 avril, retour le 13 avril, et un hôtel 4 étoiles pour deux "
      "adultes"],
     {F: {"origin": "Lyon", "destination": "Lisbon", "date": "2027-04-06", "return": "2027-04-13", "nonstop": True},
      H: {"location": "Lisbon, Portugal", "check_in": "2027-04-06", "check_out": "2027-04-13", "stars": [4],
          "adults": 2}}),
    (["six friends, cabin in Asheville North Carolina, January 22nd through the 25th, hot tub required, pets coming"],
     {H: {"location": "Asheville, North Carolina", "surface": "vacation_rentals", "check_in": "2027-01-22",
          "check_out": "2027-01-25", "adults": 6, "amenities": ["Hot tub", "Pet-friendly"]}}),
    (["I'm flying from Montreal to Kauai on Feb 14 and returning Feb 24 in business, please also find a 5-star resort "
      "on the island with a pool under 900 a night"],
     {F: {"origin": "Montreal", "destination": "Lihue", "date": "2027-02-14", "return": "2027-02-24",
          "cabin": "business", "max_price_usd": None},
      H: {"location": "Kauai, Hawaii", "check_in": "2027-02-14", "check_out": "2027-02-24", "stars": [5],
          "amenities": ["Pool"], "max_price_usd": 900}}),
    (["Glasgow to Alicante tomorrow morning, one way, nothing over $150, bringing a carry on"],
     {F: {"origin": "Glasgow", "destination": "Alicante", "date": "2026-12-29", "trip": "one_way",
          "max_price_usd": 150, "carry_on_bags": 1, "departure_before_hour": 12}}),
    (["Austin to Nashville April 8 to April 12, plus a hotel with a gym", "leave a day earlier and stay in a 4 star"],
     {F: {"origin": "Austin", "destination": "Nashville", "date": "2027-04-07", "return": "2027-04-12"},
      H: {"location": "Nashville, Tennessee", "check_in": "2027-04-07", "check_out": "2027-04-12", "stars": [4],
          "amenities": ["Fitness center"]}}),
    (["hotel in Bruges Feb 5 to Feb 7 for two", "forget Bruges, do Ghent, and one more night"],
     {H: {"location": "Ghent, Belgium", "check_in": "2027-02-05", "check_out": "2027-02-08", "adults": 2}}),
    (["Stockholm to New York June 3 to June 12 nonstop on Delta", "drop the airline, and find me a hotel there too, "
      "4.5 rating minimum"],
     {F: {"origin": "Stockholm", "destination": "New York", "date": "2027-06-03", "return": "2027-06-12",
          "nonstop": True, "airline": None},
      H: {"location": "New York, New York", "check_in": "2027-06-03", "check_out": "2027-06-12", "min_rating": 4.5}}),
]


def post(body: dict) -> dict:
    request = urllib.request.Request("http://127.0.0.1:8140/request", json.dumps({"today": TODAY, **body}).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def read(messages: list[str]) -> tuple[list[str], dict]:
    """What the panel does with each message, without a browser."""
    shown, kinds = {}, []
    for text in messages:
        context = {"text": text, "trip": shown.get(F), "stay": shown.get(H)}
        kinds = post(context)["kinds"]
        shown.update({kind: post({**context, "kind": kind, "both": len(kinds) > 1}) for kind in kinds})
    return kinds, shown


def compare(got: dict, expected: dict) -> dict:
    flat = {**got, **got.get("constraints", {})}
    return {key: (flat.get(key), value) for key, value in expected.items() if flat.get(key) != value}


def check(case) -> bool:
    messages, expected = case
    kinds, shown = read(messages)
    wrong = {kind: found for kind, fields in expected.items() if (found := compare(shown.get(kind, {}), fields))}
    if set(kinds) != set(expected):
        wrong["searches"] = (kinds, list(expected))
    left = {kind: shown[kind]["unsupported"] for kind in kinds if shown[kind]["unsupported"]}
    print("PASS" if not wrong else "FAIL", " / ".join(messages)[:110], f"left out {left}" if left else "",
          f"\n     got, expected: {wrong}" if wrong else "")
    return not wrong


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", type=int, help="run this prompt, numbered from 1, through the extension")
    parser.add_argument("--unseen", action="store_true", help="use the second set of prompts")
    args = parser.parse_args()
    cases = UNSEEN if args.unseen else HARD
    if args.browser:
        from .e2e import run_prompt
        sys.exit(run_prompt(args.browser, *cases[args.browser - 1]))
    with ThreadPoolExecutor(6) as pool:
        results = [*pool.map(check, cases)]
    print(f"{sum(results)}/{len(results)}")
    sys.exit(not all(results))
