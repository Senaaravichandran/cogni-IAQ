"""Download the measured days behind the Environment page -> cogniaq/environment_data.json

    python tools/fetch_environments.py [cache folder]

PM2.5    US EPA AirNow hourly files (reference monitors, including US embassies and consulates)
         https://files.airnowtech.org/airnow/YYYY/YYYYMMDD/HourlyData_YYYYMMDDHH.dat     (UTC)
Weather  airport reports (METAR) from the Iowa Environmental Mesonet archive
         https://mesonet.agron.iastate.edu/request/download.phtml

Values are not smoothed or changed. A missing hour is filled from its two neighbours and listed in
"filled". Weather is read off the straight line between the two airport reports around each hour.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "cogniaq", "environment_data.json")
AIRNOW = "https://files.airnowtech.org/airnow/{t:%Y}/{t:%Y%m%d}/HourlyData_{t:%Y%m%d%H}.dat"
IEM = ("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station={s}&data=tmpc&data=relh&data=sknt&data=vsby"
       "&data=wxcodes&year1={a:%Y}&month1={a:%m}&day1={a:%d}&year2={b:%Y}&month2={b:%m}&day2={b:%d}&tz=Etc/UTC"
       "&format=onlycomma&latlon=no&missing=null&trace=null&report_type=3&report_type=4")

# id: (local date, hours ahead of UTC, AirNow site id, airport)
DAYS = {
    "clean":     ("2024-09-12", -4, "230090103", "BHB"),
    "normal":    ("2025-02-05", 5.5, "DS1010002", "VOMM"),
    "rain":      ("2024-11-30", 5.5, "DS1010002", "VOMM"),
    "humid":     ("2024-06-15", 5.5, "DS1010003", "VECC"),
    "heat":      ("2024-05-29", 5.5, "DS1010001", "VIDP"),
    "dust":      ("2021-03-15", 8, "BJ1010001", "ZBAA"),
    "smoke":     ("2023-06-07", -4, "360810124", "LGA"),
    "smog":      ("2024-11-18", 5.5, "DS1010001", "VIDP"),
    "traffic":   ("2025-01-15", 6, "DK1010001", "VGHS"),
    "fireworks": ("2024-10-31", 5.5, "DS1010002", "VOMM"),
    "fog":       ("2024-01-14", 5.5, "DS1010001", "VIDP"),
    "cold":      ("2023-12-20", 8, "UB1010001", "ZMUB"),
    "snow":      ("2022-11-19", -5, "360290023", "BUF"),
}


def get(url: str, path: str) -> str:
    if not os.path.exists(path) or not os.path.getsize(path):
        for k in range(6):
            try:
                body = urllib.request.urlopen(url, timeout=60).read()
                break
            except OSError as e:
                err = e
                time.sleep(3 * (k + 1))
        else:
            raise SystemExit(f"{url}: {err}")
        with open(path, "wb") as f:
            f.write(body)
    return open(path, encoding="latin-1").read()


def zone(h: float):
    return dt.timezone(dt.timedelta(hours=h))


def hours(date: str, tz: float) -> list:
    """The 24 UTC file hours whose local start time falls on `date`."""
    a = dt.datetime.fromisoformat(date).replace(tzinfo=zone(tz)).astimezone(dt.timezone.utc)
    if a.minute:
        a += dt.timedelta(minutes=60 - a.minute)
    return [a + dt.timedelta(hours=h) for h in range(24)]


def pm(site: str, ts: list, cache: str):
    vals, name, agency = [], "", ""
    for t in ts:
        v = None
        for ln in get(AIRNOW.format(t=t), os.path.join(cache, f"{t:%Y%m%d%H}.dat")).splitlines():
            q = ln.split("|")
            if len(q) > 8 and q[2].lstrip("0") == site.lstrip("0") and q[5] == "PM2.5":
                v, name, agency = float(q[7]), q[3], q[8]
        vals.append(v)
    return vals, name, agency


def weather(station: str, ts: list, cache: str):
    a, b = ts[0].date() - dt.timedelta(days=1), ts[-1].date() + dt.timedelta(days=2)
    rows = []
    for ln in get(IEM.format(s=station, a=a, b=b), os.path.join(cache, f"{station}_{ts[0]:%Y%m%d}.csv")).splitlines()[1:]:
        q = ln.split(",")
        if len(q) >= 7:
            t = dt.datetime.fromisoformat(q[1]).replace(tzinfo=dt.timezone.utc)
            rows.append([t] + [None if x == "null" else float(x) for x in q[2:6]] + [q[6]])
    out = {"temp": [], "rh": [], "wind": [], "vis": [], "wx": []}
    for t in ts:
        for i, k, f in ((1, "temp", 1.0), (2, "rh", 1.0), (3, "wind", 1.852), (4, "vis", 1.609)):
            r = [x for x in rows if x[i] is not None]
            p = max((x for x in r if x[0] <= t), key=lambda x: x[0])
            n = min((x for x in r if x[0] >= t), key=lambda x: x[0])
            gap = (n[0] - p[0]).total_seconds()
            assert gap <= 4 * 3600, (station, t, k, gap)
            w = (t - p[0]).total_seconds() / gap if gap else 0
            out[k].append(round((p[i] + w * (n[i] - p[i])) * f, 1))
        near = [x[5] for x in rows if abs((x[0] - t).total_seconds()) <= 1800 and x[5] != "null"]
        out["wx"].append(near[0] if near else "")
    return out


def main():
    cache = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data", "environment_cache")
    os.makedirs(cache, exist_ok=True)
    plan = {k: hours(d, z) for k, (d, z, _, _) in DAYS.items()}
    with ThreadPoolExecutor(12) as ex:
        list(ex.map(lambda t: get(AIRNOW.format(t=t), os.path.join(cache, f"{t:%Y%m%d%H}.dat")),
                    sorted({t for ts in plan.values() for t in ts})))
    with ThreadPoolExecutor(2) as ex:
        met = dict(zip(plan, ex.map(lambda k: weather(DAYS[k][3], plan[k], cache), plan)))
    data = {}
    for k, (date, tz, site, station) in DAYS.items():
        ts = plan[k]
        v, name, agency = pm(site, ts, cache)
        filled = [i for i, x in enumerate(v) if x is None]
        assert len(filled) <= 2, (k, filled)
        for i in filled:
            v[i] = round((v[i - 1] + v[i + 1]) / 2, 1)
        first = ts[0].astimezone(zone(tz))
        data[k] = {"date": date, "utc_offset": tz, "site_id": site, "site": name, "agency": agency, "station": station,
                   "minute": first.minute, "filled": filled, "pm25": v, **met[k],
                   "pm_urls": [AIRNOW.format(t=t) for t in ts],
                   "weather_url": IEM.format(s=station, a=ts[0].date(), b=ts[-1].date() + dt.timedelta(days=1))}
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("{\n" + ",\n".join(f'"{k}": {json.dumps(d, separators=(",", ":"))}' for k, d in data.items()) + "\n}\n")
    for k, d in data.items():
        print(f"{k:<10}{d['date']} {d['site'][:26]:<27}PM {min(d['pm25']):>5}..{max(d['pm25']):>6} mean {sum(d['pm25']) / 24:6.1f}  "
              f"T {min(d['temp'])}..{max(d['temp'])}  RH {min(d['rh'])}..{max(d['rh'])}  vis {min(d['vis'])}  "
              f"filled {d['filled']} wx {sorted(set(' '.join(d['wx']).split()))}")


if __name__ == "__main__":
    main()
