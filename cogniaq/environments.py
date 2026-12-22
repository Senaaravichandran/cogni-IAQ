"""Outdoor environments: thirteen real, measured days that the simulated classroom can be placed in.

Each environment replays one recorded day: hourly PM2.5 from a reference monitor (US EPA AirNow) and
temperature, humidity, wind and visibility from the nearest airport's weather reports.  The numbers are in
environment_data.json, written by tools/fetch_environments.py; this file holds the words and the behaviour.

Measured:  outdoor PM2.5, temperature, relative humidity, wind, visibility, weather code.
Estimated: outdoor TVOC (no public hourly record exists) and outdoor CO2 (fixed at 420 ppm).
Simulated: everything inside the room (cogniaq/room.py).
"""

from __future__ import annotations

import json
import math
import os

from .config import PARAMS
from .room import Classroom, Outdoor, RoomInputs, RoomState
from .rules import assess

HERE = os.path.dirname(os.path.abspath(__file__))
WHO_24H = 15.0          # WHO 2021 guideline, PM2.5, 24-hour mean
TVOC = {"low": 14.0, "usual": 35.0, "high": 58.0}       # ppb, see note in NOTES

WHO = {"title": "WHO global air quality guidelines", "by": "World Health Organization, 2021",
       "finding": "The PM2.5 guideline used on this page: 15 µg/m³ as a 24-hour average.",
       "url": "https://www.who.int/publications/i/item/9789240034228"}
EPA_RH = {"title": "A Brief Guide to Mold, Moisture and Your Home", "by": "US Environmental Protection Agency",
          "finding": "Advises keeping indoor humidity below 60 %, ideally between 30 and 50 %.",
          "url": "https://www.epa.gov/mold/brief-guide-mold-moisture-and-your-home"}

ENVIRONMENTS = {
    "clean": {
        "name": "Clean fresh air", "group": "Everyday", "place": "Acadia National Park, Maine, USA", "airport": "Bar Harbor airport",
        "start": 13, "tvoc": "low", "inputs": {"window": 1.0, "door": 1.0},
        "air": "A forest and sea coast far from traffic and industry. PM2.5 stays under 6 µg/m³ all day, visibility is at the top of the scale and the afternoon is mild.",
        "why": "It is the reference case. With air this clean outside, anything that goes wrong in the room comes from the room itself.",
        "advice": ["Keep the windows open. Fresh air costs nothing here.", "Watch CO₂ if the windows are closed. It climbs faster than anything else."],
        "research": [WHO],
    },
    "normal": {
        "name": "Normal city day", "group": "Everyday", "place": "Chennai, India", "airport": "Chennai airport",
        "start": 9, "tvoc": "usual", "inputs": {"window": 0.5},
        "air": "An ordinary dry-season working day. Mist and traffic push PM2.5 up in the early morning, then the sun and the sea breeze thin it out. The afternoon reaches 32 °C.",
        "why": "It is the closest city to our college with an AirNow reference monitor, and nothing special happened on this date. It shows what a usual day looks like.",
        "advice": ["Air the room from late morning, when the outdoor PM2.5 is lower.", "Run the purifier in the first periods, when the outdoor air is at its worst."],
        "research": [WHO],
    },
    "rain": {
        "name": "Heavy rain", "group": "Weather", "place": "Chennai, India", "airport": "Chennai airport",
        "start": 9, "tvoc": "low", "inputs": {"window": 0.25},
        "air": "Cyclone Fengal reached the coast this day. Rain washed the particles out of the air: PM2.5 fell from about 55 µg/m³ at night to about 4 µg/m³ before noon. Humidity stayed near 90 %.",
        "why": "Heavy rain fell for most of the day, so the washing-out effect can be seen clearly in the hourly numbers.",
        "advice": ["The outdoor air is clean, so airing the room is safe for the lungs.", "Dampness is the problem now. Use the AC in dry mode if there is one."],
        "research": [
            {"title": "Delhi had only one 'Good' air day in 92 days: CSE analysis", "by": "Centre for Science and Environment, reported by Down To Earth",
             "finding": "During rain, PM2.5 in Delhi fell from 40.6 to 32.7 µg/m³. It climbed back to 45.1 within 48 hours after the rain.",
             "url": "https://www.downtoearth.org.in/air/delhi-had-only-one-good-air-day-in-92-days-despite-5769-mm-of-rainfall-cse-analysis"},
            {"title": "Cyclone Fengal makes landfall; Chennai airport suspends operations", "by": "Onmanorama, 30 November 2024",
             "finding": "Confirms the weather on this date: runways flooded and the airport closed.",
             "url": "https://onmanorama.com/news/india/2024/11/30/cyclone-fengal-makes-landfall-chennai-airport-suspends-operations-till-sunday-indigo-flood-wind.html"},
            EPA_RH],
    },
    "humid": {
        "name": "Hot and humid", "group": "Weather", "place": "Kolkata, India", "airport": "Kolkata airport",
        "start": 11, "tvoc": "usual", "inputs": {"window": 0.5},
        "air": "The sticky days before the monsoon. The air is 30 to 37 °C and never drier than 67 %, so sweat hardly evaporates. PM2.5 is moderate.",
        "why": "It combines high heat and high humidity in one day, which is what many Indian classrooms face from May to September.",
        "advice": ["Switch the AC on and close the windows. Outdoor air only brings more heat and water.", "Without AC, use ceiling fans and keep the group small."],
        "research": [EPA_RH,
            {"title": "Hot classrooms in the US negatively impact learning", "by": "UCLA Fielding School of Public Health, 2018 (about 10 million students)",
             "finding": "Each 1 °F of extra heat in a school year reduced the amount learned that year by about 1 %.",
             "url": "https://ph.ucla.edu/news-events/news/hot-classrooms-us-negatively-impact-learning"}],
    },
    "heat": {
        "name": "Heatwave", "group": "Weather", "place": "New Delhi, India", "airport": "Delhi airport",
        "start": 13, "tvoc": "usual", "inputs": {"window": 0.0},
        "air": "Dry, burning heat. The airport reported 46 °C in the afternoon with humidity down to 13 %. Wind lifts dust off the dry ground, so PM2.5 is raised as well.",
        "why": "It falls inside the 2024 Indian heat wave, during one of its hottest days in Delhi.",
        "advice": ["Keep windows shut in the afternoon. The air outside is far hotter than the room.", "Use the AC, or move classes to the early morning."],
        "research": [
            {"title": "Hot classrooms in the US negatively impact learning", "by": "UCLA Fielding School of Public Health, 2018 (about 10 million students)",
             "finding": "Each 1 °F of extra heat in a school year reduced the amount learned that year by about 1 %.",
             "url": "https://ph.ucla.edu/news-events/news/hot-classrooms-us-negatively-impact-learning"},
            {"title": "2024 Indian heat wave", "by": "Wikipedia, with references to news and weather office reports",
             "finding": "Background on the event. It also explains that the widely shared 52.9 °C reading was about 3 °C too high because of a faulty sensor, so we do not use it.",
             "url": "https://en.wikipedia.org/wiki/2024_Indian_heat_wave"}],
    },
    "dust": {
        "name": "Dust storm", "group": "Polluted", "place": "Beijing, China", "airport": "Beijing Capital airport",
        "start": 8, "tvoc": "low", "inputs": {"window": 0.0},
        "air": "Sand blown in from the north reached the city in the morning. PM2.5 jumped from 174 to 680 µg/m³ in one hour, the airport reported sand in the air and humidity dropped from above 90 % to about 11 %.",
        "why": "The Chinese weather service called it the strongest dust storm in ten years, and the monitor recorded every hour of it.",
        "advice": ["Close windows and doors before the front arrives.", "Run the purifier. Do not use the exhaust fan, because it pulls dusty air in."],
        "research": [
            {"title": "Wind-blown dust and its impacts on particulate matter pollution in Northern China", "by": "Liu et al., Environmental Research Letters, 2021",
             "finding": "Studies the intense dust storms of March 2021. Wind-blown dust raised PM2.5 by 1.1 times and PM10 by 2.0 times in populated regions.",
             "url": "https://iopscience.iop.org/article/10.1088/1748-9326/ac31ec"},
            {"title": "Severe sand and dust storm hits Asia", "by": "World Meteorological Organization, 16 March 2021",
             "finding": "Peak PM10 in Beijing rose to over 9000 µg/m³.",
             "url": "https://wmo.int/media/news/severe-sand-and-dust-storm-hits-asia"}],
    },
    "smoke": {
        "name": "Wildfire smoke", "group": "Polluted", "place": "Queens, New York, USA", "airport": "LaGuardia airport",
        "start": 13, "tvoc": "high", "inputs": {"window": 0.0},
        "air": "Smoke from forest fires in Canada covered the city. PM2.5 went from 83 µg/m³ at 10:00 to 412 µg/m³ at 14:00 and visibility fell below 2 km.",
        "why": "It is one of the best measured smoke days in a large city, and its effect on health was studied afterwards.",
        "advice": ["Keep the room closed and run the purifier all day.", "Watch CO₂. A closed room full of students needs short breaks in another indoor space."],
        "research": [
            {"title": "Asthma-Associated Emergency Department Visits During a Wildfire Smoke Event, New York, June 2023", "by": "Meek et al., CDC MMWR, 2023",
             "finding": "On 7 June the daily mean PM2.5 in the New York City area was 122.3 µg/m³ and asthma emergency visits in the state rose by 81.9 %.",
             "url": "https://www.cdc.gov/mmwr/volumes/72/wr/mm7234a6.htm"},
            {"title": "Low-cost sensors to assess wildfire smoke exposure in schools", "by": "J. Expo. Sci. Environ. Epidemiol., 2024",
             "finding": "In four schools the indoor level was between 0.22 and 0.91 of the outdoor smoke. Our closed classroom gives about 0.6, which is inside this range.",
             "url": "https://stacks.cdc.gov/view/cdc/169969"}],
    },
    "smog": {
        "name": "Severe smog", "group": "Polluted", "place": "New Delhi, India", "airport": "Delhi airport",
        "start": 9, "tvoc": "high", "inputs": {"window": 0.0},
        "air": "Winter smog at its worst. Cold, still air traps traffic, dust and crop-fire smoke near the ground. PM2.5 never fell below 479 µg/m³ and reached 1000.",
        "why": "It was the most polluted day of that year in Delhi until then, with an official air quality index of 484. Schools moved online because of it.",
        "advice": ["Hold classes online if possible. Even a closed room fills with outdoor particles.", "If students are in, run more than one purifier and keep everything shut."],
        "research": [
            {"title": "Tracing the haze: stubble burning and air quality in Delhi", "by": "Kotrike and Sridhar, Air Quality, Atmosphere and Health, 2026",
             "finding": "Links the October and November haze over Delhi to crop fires in Punjab and Haryana (correlation 0.78).",
             "url": "https://doi.org/10.1007/s11869-026-01885-x"},
            {"title": "Delhi shuts schools, bans construction as pollution levels hit new high", "by": "Al Jazeera, 18 November 2024",
             "finding": "Air quality index of 484, the highest of the year so far. Physical classes stopped for most students.",
             "url": "https://www.aljazeera.com/news/2024/11/18/delhi-shuts-schools-bans-construction-as-pollution-levels-hit-new-high"}],
    },
    "traffic": {
        "name": "Traffic and industry", "group": "Polluted", "place": "Dhaka, Bangladesh", "airport": "Dhaka airport",
        "start": 9, "tvoc": "high", "inputs": {"window": 0.0},
        "air": "A crowded city with heavy traffic and brick kilns in the dry winter. PM2.5 is above 200 µg/m³ in the morning and at night, and eases to about 70 in the afternoon.",
        "why": "It is a normal January weekday in one of the most polluted large cities, with no storm or festival behind the numbers.",
        "advice": ["Air the room in the early afternoon, the cleanest part of the day.", "Keep road-side windows closed in the morning and use the purifier."],
        "research": [
            {"title": "Characterizing variations in ambient PM2.5 at the U.S. Embassy in Dhaka", "by": "Sarwar et al., Atmospheric Environment, 2023",
             "finding": "Same monitor as ours. The winter mean was about 165 to 175 µg/m³, against about 30 to 35 in the monsoon.",
             "url": "https://doi.org/10.1016/j.atmosenv.2023.119587"}],
    },
    "fireworks": {
        "name": "Festival fireworks", "group": "Polluted", "place": "Chennai, India", "airport": "Chennai airport",
        "start": 18, "tvoc": "usual", "inputs": {"window": 0.25},
        "air": "Diwali. The afternoon is clean at about 15 µg/m³. When the crackers start in the evening, PM2.5 climbs to 681 µg/m³ within about two hours, then drops again before midnight.",
        "why": "The same monitor records a clean afternoon and an extreme evening on one date, so the effect of fireworks is easy to see.",
        "advice": ["Close the windows before sunset.", "Run the purifier in the evening and air the room the next morning, once the level is low."],
        "research": [
            {"title": "Statistical evaluation of PM2.5 during Diwali at Chennai, India", "by": "Ammasi Krishnan et al., Natural Hazards, 2020",
             "finding": "PM2.5 varied from 30 to 147 µg/m³ around Diwali, with an average of 68.",
             "url": "https://ideas.repec.org/a/spr/nathaz/v103y2020i3d10.1007_s11069-020-04149-8.html"}],
    },
    "fog": {
        "name": "Dense fog", "group": "Weather", "place": "New Delhi, India", "airport": "Delhi airport",
        "start": 8, "tvoc": "high", "inputs": {"window": 0.0},
        "air": "Cold, saturated air at 7 °C with visibility reported as zero in the morning. Fog drops form on particles and hold them near the ground, so PM2.5 is very high too.",
        "why": "Delhi airport reported fog without a break from midnight to early afternoon on this date.",
        "advice": ["Keep the windows shut until the fog lifts in the afternoon.", "The room is cold and damp. A heater helps with both."],
        "research": [
            {"title": "Role of atmospheric aerosols in severe winter fog over the Indo-Gangetic Plain", "by": "Bharali et al., Atmospheric Chemistry and Physics, 2024",
             "finding": "Shows that particles and fog drive each other. With particle effects included, the model fog formed 1 to 2 hours earlier.",
             "url": "https://acp.copernicus.org/articles/24/6635/2024/"},
            {"title": "Fog blankets Delhi, freezing Sunday grips city", "by": "ANI in Gulf News, 14 January 2024",
             "finding": "Confirms visibility near zero at Palam and Safdarjung in Delhi.",
             "url": "https://gulfnews.com/world/asia/india/india-fog-blankets-delhi-freezing-sunday-grips-city-flights-delayed-1.1705206201968"}],
    },
    "cold": {
        "name": "Extreme winter cold", "group": "Weather", "place": "Ulaanbaatar, Mongolia", "airport": "Ulaanbaatar (Buyant-Ukhaa) airport",
        "start": 8, "tvoc": "high", "inputs": {"window": 0.0, "heater": True},
        "air": "The coldest capital in the world, between -38 and -28 °C. Homes burn coal to stay warm, so PM2.5 peaks at 376 µg/m³ in the morning and rises again at night.",
        "why": "It shows two problems at once: air that is too cold to let in, and smoke from the heating itself.",
        "advice": ["Keep the heater on and the windows closed.", "Heated winter air is very dry. A humidifier or a bowl of water helps."],
        "research": [
            {"title": "Characteristics of Indoor PM2.5 in Gers Using Coal Stoves in Ulaanbaatar", "by": "Lim et al., Int. J. Environ. Res. Public Health, 2018",
             "finding": "Coal burning in the ger districts is the main source of the city's air pollution. Homes with traditional stoves averaged 204 µg/m³ indoors.",
             "url": "https://doi.org/10.3390/ijerph15112524"},
            {"title": "Environment and air pollution", "by": "UNICEF Mongolia",
             "finding": "Coal-burning stoves are the most important source in the cold season.",
             "url": "https://www.unicef.org/mongolia/environment-air-pollution"}],
    },
    "snow": {
        "name": "Snowfall", "group": "Weather", "place": "Buffalo, New York, USA", "airport": "Buffalo airport",
        "start": 12, "tvoc": "low", "inputs": {"window": 0.0, "heater": True},
        "air": "A lake-effect snowstorm. It is below freezing all day and snow falls in almost every hour. Snow and wind keep the air clean: PM2.5 stays under 10 µg/m³ even beside a main road.",
        "why": "The storm of 17 to 20 November 2022 is one of the best documented snowstorms in recent years.",
        "advice": ["The air outside is clean but freezing. Open the windows for a few minutes, then close them.", "Keep the heater on and watch CO₂, because nobody wants to open a window."],
        "research": [
            {"title": "PM2.5 Concentration Decreases with Snowfall as Revealed by Surface Observation Data", "by": "Fujino et al., SOLA, 2025",
             "finding": "PM2.5 fell by 27.3 % from one hour before snowfall began to one hour after.",
             "url": "https://www.jstage.jst.go.jp/article/sola/21/0/21_2025-013/_article/-char/en"},
            {"title": "Lake effect storm, November 17 to 20, 2022", "by": "US National Weather Service, Buffalo",
             "finding": "Official storm summary: up to 81.2 inches (206 cm) of snow at Hamburg, near Buffalo.",
             "url": "https://www.weather.gov/source/buf/lakeEffectArchive/2022-2023/a.txt"}],
    },
}

SOURCES = [
    {"what": "PM2.5, every hour", "name": "AirNow hourly data files", "by": "US Environmental Protection Agency",
     "how": "Reference monitors run by state agencies, and by US embassies and consulates abroad. One public file per hour. We took the 24 files of the day and kept the line of this station.",
     "url": "https://www.airnow.gov/about-the-data/", "label": "About AirNow data"},
    {"what": "Temperature, humidity, wind, visibility", "name": "Airport weather reports (METAR)", "by": "Iowa Environmental Mesonet, Iowa State University",
     "how": "Airports report the weather every 30 to 60 minutes for pilots. We downloaded the reports of the airport near the monitor and read the value at each hour.",
     "url": "https://mesonet.agron.iastate.edu/request/download.phtml", "label": "METAR archive"},
    {"what": "CO₂ outdoors", "name": "Global CO₂ trend", "by": "NOAA Global Monitoring Laboratory",
     "how": "Set to 420 ppm in every environment. The global mean was 425 ppm in September 2026, so the difference is too small to matter in a classroom.",
     "url": "https://gml.noaa.gov/ccgg/trends/global.html", "label": "NOAA CO₂ trend"},
    {"what": "TVOC outdoors", "name": "Our estimate from a Delhi study", "by": "Mishra et al., Atmospheric Chemistry and Physics, 2024",
     "how": "No public hourly record exists. The study measured about 260 µg/m³ in the polluted season and less than a quarter of that in the cleaner season. We converted this to 58 ppb for polluted days and 14 ppb for clean days, and use 35 ppb otherwise.",
     "url": "https://acp.copernicus.org/articles/24/13129/2024/", "label": "Read the study"},
]

NOTES = [
    "Outdoor PM2.5 and weather are measured. The indoor values are calculated by our classroom model, so they are a simulation and not a measurement in a real school there.",
    "AirNow data is preliminary. It has quality checks but not the full validation used for official statistics.",
    "Each environment is one real day in one city. It is an example of that kind of air and not an average for the country.",
    "The recorded day repeats from the start when the clock passes midnight.",
]

WX = {"RA": "rain", "DZ": "drizzle", "SN": "snow", "FG": "fog", "BR": "mist", "HZ": "haze", "FU": "smoke", "DU": "dust", "SA": "sand", "TS": "thunder"}
DESCR = {"SH": "", "BL": "blowing ", "FZ": "freezing ", "MI": "shallow ", "TS": "thunder, "}


def weather_text(codes: str) -> str:
    """METAR weather codes in plain words: '+SN BLSN' -> 'heavy snow, blowing snow'."""
    out = []
    for c in codes.split():
        pre, body = {"+": ("heavy ", c[1:]), "-": ("light ", c[1:])}.get(c[0], ("", c))
        d = ""
        if len(body) >= 4 and body[:2] in DESCR:
            d, body = DESCR[body[:2]], body[2:]
        out.append(pre + d + (" and ".join(WX.get(body[i:i + 2], body[i:i + 2].lower()) for i in range(0, len(body), 2))))
    return ", ".join(dict.fromkeys(out))


with open(os.path.join(HERE, "environment_data.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)
assert DATA.keys() == ENVIRONMENTS.keys()


def at(key: str, minute: float) -> dict:
    """Recorded outdoor conditions at a minute of the local day, linear between the hourly values."""
    d = DATA[key]
    x = min(23.0, max(0.0, (minute % 1440 - d["minute"]) / 60.0))
    i = min(22, int(x))
    w = x - i
    out = {k: round(d[k][i] + w * (d[k][i + 1] - d[k][i]), 2) for k in ("pm25", "temp", "rh", "wind", "vis")}
    near = int(x + 0.5)
    out.update(hour=near, wx=d["wx"][near], wx_text=weather_text(d["wx"][near]))
    return out


def set_outdoor(room: Classroom, key: str, minute: float) -> dict:
    now = at(key, minute)
    o = room.outdoor
    o.co2, o.tvoc = 420.0, TVOC[ENVIRONMENTS[key]["tvoc"]]
    o.pm25, o.temp, o.rh = now["pm25"], now["temp"], now["rh"]
    return now


def enter(room: Classroom, key: str, minute: float, inputs: dict | None = None):
    """Put the room into the environment as it would be 20 minutes into a lesson."""
    d, i = DATA[key], room.inputs
    for k, v in {"occupants": 36, "activity": "lecture", "window": 0.0, "door": 0.0, "ac": False, "heater": False,
                 **ENVIRONMENTS[key]["inputs"], **(inputs or {})}.items():
        setattr(i, k, v)
    room.pulses.clear()
    room.true_humidity = True
    set_outdoor(room, key, minute - 20)
    o = room.outdoor
    # heated room, airy room that follows the outdoor air, or closed room that follows the daily mean
    temp = 20.0 if i.heater else o.temp + 0.5 if i.window >= 0.5 else sum(d["temp"]) / 24 + 1.0
    room.state = RoomState(co2=520.0, pm25=0.45 * o.pm25 + 6.0, temp=temp, rh=room.outdoor_rh_indoors(temp), tvoc=o.tvoc + 50.0)
    t = room.t
    for m in range(-20, 0):
        set_outdoor(room, key, minute + m)
        room.step(60.0)
    room.t = t
    return set_outdoor(room, key, minute)


def leave(room: Classroom):
    room.true_humidity = False
    room.outdoor = Outdoor()
    room.inputs = RoomInputs(fan=room.inputs.fan, purifier=room.inputs.purifier)


SHUT = {"window": 0.0, "door": 0.0}
CHOICES = [
    ("closed", "Everything closed", SHUT),
    ("open", "Windows and door open", {"window": 1.0, "door": 1.0}),
    ("fan", "Closed, exhaust fan on", {**SHUT, "fan": True}),
    ("purifier", "Closed, purifier on", {**SHUT, "purifier": True}),
    ("half", "Closed, purifier on, half the class", {**SHUT, "purifier": True, "occupants": 18}),
]
COOLED = ("ac", "Closed, purifier and AC on", {**SHUT, "purifier": True, "ac": True})


def whole(v: float) -> int:
    return math.floor(v + 0.5)       # same rounding as the table on the page


def compare(key: str, minute: float, rules: dict | None = None, minutes: int = 45) -> dict:
    """Run the same lesson five ways through the recorded weather and report the air at the end."""
    now = at(key, minute)
    choices = []
    for cid, label, change in [COOLED if c[0] == "fan" and now["temp"] >= 30 else c for c in CHOICES]:
        room = Classroom(seed=3)
        enter(room, key, minute)
        for k, v in change.items():
            setattr(room.inputs, k, v)
        for m in range(minutes):
            set_outdoor(room, key, minute + m)
            room.step(60.0)
        end = {p: round(getattr(room.state, p), 1) for p in PARAMS}
        a = assess(end, rules)
        choices.append({"id": cid, "label": label, "end": end, "status": a["status"], "cls": a["cls"]})
    by = {c["id"]: c["end"] for c in choices}
    o, p, h = by["open"], by["purifier"], by["half"]
    if o["pm25"] >= 35 and o["pm25"] > p["pm25"]:
        text = (f"Keep the room closed. Open windows let PM2.5 reach {whole(o['pm25'])} µg/m³, a closed room with a purifier ends at {whole(p['pm25'])}. "
                f"The price is CO₂: {whole(p['co2'])} ppm with 36 students and {whole(h['co2'])} ppm with half the class, so give the students breaks elsewhere.")
    else:
        text = (f"Let the outdoor air in. With windows open CO₂ stays at {whole(o['co2'])} ppm and PM2.5 at {whole(o['pm25'])} µg/m³. "
                f"With everything closed CO₂ climbs to {whole(by['closed']['co2'])} ppm.")
    if now["temp"] < 5:
        text += f" It is {whole(now['temp'])} °C outside, so the open-window room cools to {whole(o['temp'])} °C even with the heater on. Open them for a few minutes at a time."
    elif "ac" in by:
        text += f" Heat is the other problem: the room reaches {whole(o['temp'])} °C with open windows and {whole(by['ac']['temp'])} °C with the AC."
    return {"minutes": minutes, "hour": minute / 60, "choices": choices, "verdict": text}


def catalogue() -> dict:
    """Everything the Environment page shows."""
    items = []
    for k, e in ENVIRONMENTS.items():
        d = DATA[k]
        pm = d["pm25"]
        items.append({"id": k, **{f: e[f] for f in ("name", "group", "place", "airport", "start", "air", "why", "advice", "research")}, **d,
                      "wx_text": [weather_text(w) for w in d["wx"]], "tvoc": TVOC[e["tvoc"]],
                      "mean": round(sum(pm) / 24, 1), "peak": max(pm), "peak_hour": pm.index(max(pm)),
                      "who": round(sum(pm) / 24 / WHO_24H, 1)})
    return {"items": items, "sources": SOURCES, "notes": NOTES, "who": WHO_24H}
