# CognIAQ

Real-time classroom air quality with a spiking neural network (SNN) on an ESP32.

Five readings (CO2, PM2.5, TVOC, temperature, humidity) go into a small SNN that estimates how likely the
air is to hold back concentration. The system then recommends or takes an action and checks that the room
really improved.

**Live:** https://cogniaq.vercel.app

## Run it on a PC

Double-click `start_cogniaq.bat`. It needs Python 3.10 or newer and installs the missing packages on the first
start. The console opens at http://127.0.0.1:8077.

Without the batch file:

    pip install -r requirements.txt
    python backend/server.py

| | Live site | PC version |
|---|---|---|
| Where it runs | Python inside the visitor's browser tab | FastAPI server on the PC |
| Virtual ESP32 and classroom | yes, one per visitor | yes |
| Wokwi ESP32 (MQTT) | no | yes |
| Physical ESP32 (USB) | no | yes |
| Saved readings | until the tab is closed | SQLite file in `data/` |

Both use the same SNN, agent, rules and virtual node code.

## Demo in five minutes

1. Open **Overview** and wait about 20 seconds, until 10 samples are collected.
2. **Hardware Lab**: choose speed **30x** and the scenario **Packed lecture, room sealed**. The wiring, the serial
   monitor and the OLED show what the node does.
3. Back on **Overview**: the risk goes from LOW to MODERATE to HIGH and an incident opens.
4. Press **Opened windows** and **Exhaust fan on**. The system re-monitors for 3 minutes of room time and reports
   whether the room improved. If nobody acts for 10 minutes of room time, it escalates.
5. **Settings > Decision engine**: choose **Autonomous agent** and run the scenario again. The agent forecasts
   every plan, switches the relays itself and only asks people for what it cannot do, such as opening windows.
6. Open any reading in the sidebar for its trend, limits, effect on the risk score and sensor.

7. **Environment**: pick rain, smoke, fog, snow or any of the 13 recorded days. The classroom moves into that
   weather, and the page shows the source of every number with links.

To let the room recover completely with 60 people in it, also lower the occupants or switch the AC on.

## Environments

Every environment is one real day. Hourly PM2.5 comes from US EPA AirNow monitors, and temperature, humidity, wind
and visibility come from the reports of the nearest airport (Iowa Environmental Mesonet). Outdoor TVOC is an
estimate and outdoor CO2 is fixed at 420 ppm. The air inside the room is simulated.

| Environment | Place and date | Average PM2.5 |
|---|---|---|
| Clean fresh air | Acadia National Park, Maine, USA, 2024-09-12 | 4 µg/m³ |
| Normal city day | Chennai, India, 2025-02-05 | 46 µg/m³ |
| Heavy rain | Chennai, India, 2024-11-30 | 19 µg/m³ |
| Hot and humid | Kolkata, India, 2024-06-15 | 33 µg/m³ |
| Heatwave | New Delhi, India, 2024-05-29 | 63 µg/m³ |
| Dust storm | Beijing, China, 2021-03-15 | 227 µg/m³ |
| Wildfire smoke | Queens, New York, USA, 2023-06-07 | 200 µg/m³ |
| Severe smog | New Delhi, India, 2024-11-18 | 671 µg/m³ |
| Traffic and industry | Dhaka, Bangladesh, 2025-01-15 | 187 µg/m³ |
| Festival fireworks | Chennai, India, 2024-10-31 | 172 µg/m³ |
| Dense fog | New Delhi, India, 2024-01-14 | 388 µg/m³ |
| Extreme winter cold | Ulaanbaatar, Mongolia, 2023-12-20 | 134 µg/m³ |
| Snowfall | Buffalo, New York, USA, 2022-11-19 | 6 µg/m³ |

The words and sources are in `cogniaq/environments.py`, the numbers in `cogniaq/environment_data.json`.
`python tools/fetch_environments.py` downloads the original files again and rebuilds the numbers.

## Real firmware in Wokwi

1. Open https://wokwi.com/projects/new/esp32.
2. Replace `sketch.ino` and `diagram.json` with the files in `wokwi/`, and add `libraries.txt`, `snn_model.h`
   and `cogniaq_core.h` as new files.
3. Press play. The simulated ESP32 joins Wi-Fi and publishes over MQTT.
4. In the PC version open **Settings > Device** and choose **Wokwi / MQTT**.

The public MQTT broker can be read and written by anyone who knows the topic. Use it for demos only.

## Physical ESP32

Open `firmware/cogniaq_esp32/` in the Arduino IDE, install the libraries from `wokwi/libraries.txt`, set your
Wi-Fi at the top of the sketch and upload. Choose **USB serial** under **Settings > Device**. The wiring is shown
in **Hardware Lab**.

## Folders

| Folder | Contents |
|---|---|
| `cogniaq/` | SNN, rules, closed loop, agent, room and sensor models, recorded environments, hub (shared API logic) |
| `backend/` | PC server: FastAPI, WebSocket, MQTT, USB and virtual links |
| `simulator/` | virtual ESP32 node with sensor protocols and OLED |
| `firmware/`, `wokwi/` | ESP32 code and the same code prepared for Wokwi |
| `frontend/` | the console |
| `web/` | runs the Python part in the browser for the live site |
| `model/` | training script, weights and model card |
| `tests/` | automated tests |
| `dist/` | built live site, created by `tools/build_web.py` (not in git) |
| `data/` | saved readings and settings on this PC (not in git) |

To show your team on the About page of the PC version, create `data/team.json`:
`{"Team": "...", "Institution": "..."}`

## After changing something

    python -m pytest tests            # needs requirements-dev.txt
    python tools/sync_wokwi.py        # after firmware changes
    python tools/build_web.py         # rebuild the live site
    cd dist && vercel deploy --prod   # publish it

## Results and limits

| On 9,000 held-out simulated windows | Accuracy | Macro F1 |
|---|---|---|
| SNN, direct encoding (used) | 94.4 % | 0.941 |
| SNN, rate encoding | 71.3 % | 0.699 |
| Rule check on the last reading | 83.2 % | 0.809 |

- The network was trained and tested on simulated classrooms only. Its accuracy in a real classroom is not known yet.
- The labels come from a documented risk rule based on published thresholds, not from measured student performance.
- The risk level describes the room, not a person. It is not medical advice.
- The firmware compiles for the ESP32, and its SNN and rule code gives the same result as the Python code on 5,000
  random windows. It has not been run on a physical board yet.
- The MQ-135 gives an indicative TVOC value and needs calibration in clean air.
