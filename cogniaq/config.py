"""Static configuration shared by the firmware twin, backend and training code.

Every number here is mirrored in firmware/cogniaq_esp32/cogniaq_config.h.
"""

PARAMS = ["co2", "pm25", "temp", "rh", "tvoc"]

PARAM_META = {
    "co2":  {"label": "CO₂",        "unit": "ppm",    "sensor": "MH-Z19B (NDIR, UART)",     "decimals": 0},
    "pm25": {"label": "PM2.5",           "unit": "µg/m³", "sensor": "SDS011 (laser, UART)", "decimals": 1},
    "temp": {"label": "Temperature",     "unit": "°C",  "sensor": "DHT22 (single-wire)",      "decimals": 1},
    "rh":   {"label": "Humidity",        "unit": "%RH",    "sensor": "DHT22 (single-wire)",      "decimals": 1},
    "tvoc": {"label": "TVOC",            "unit": "ppb",    "sensor": "MQ-135 (analog, ADC1_CH6)", "decimals": 0},
}

# Min-max normalisation bounds (survey Table 3, Eq. 1).  x_hat = clip((x-min)/(max-min), 0, 1)
NORM_MIN = {"co2": 400.0, "pm25": 0.0,   "temp": 18.0, "rh": 20.0, "tvoc": 0.0}
NORM_MAX = {"co2": 2500.0, "pm25": 150.0, "temp": 35.0, "rh": 90.0, "tvoc": 1000.0}

# Plausibility limits used by the preprocessing module (reject sensor faults).
PLAUSIBLE = {
    "co2":  (300.0, 5000.0),
    "pm25": (0.0, 999.9),
    "temp": (-10.0, 60.0),
    "rh":   (0.0, 100.0),
    "tvoc": (0.0, 5000.0),
}

# Rule-based IAQ module bounds.  MODERATE when a value crosses `moderate`,
# HIGH when it crosses `high` (about +50 % for the pollutants, as in the report).
# Temperature and humidity are two-sided comfort bands.
DEFAULT_RULES = {
    "co2":  {"moderate": 1000.0, "high": 1500.0},          # Fan et al. 2023 meta-analysis bands
    "pm25": {"moderate": 35.0,   "high": 55.0},            # WHO IT-3 / US-EPA 24 h ~ 35; WHO AQG = 15
    "tvoc": {"moderate": 220.0,  "high": 660.0},           # UBA level 3 (1-3 mg/m3) at 4.5 ug/m3 per ppb
    "temp": {"low": 18.0, "moderate": 27.0, "high": 30.0}, # warm-classroom performance studies
    "rh":   {"low_high": 25.0, "low": 30.0, "moderate": 60.0, "high": 70.0},
}

RISK_LABELS = ["LOW", "MODERATE", "HIGH"]

# SNN hyper-parameters (survey Sec. 6.4).
SNN_LAYERS = [5, 32, 16, 3]
SNN_BETA = 0.8
SNN_VTH = 1.0
WINDOW = 10            # 10 x 5 temporal window = 10 time steps

# Device defaults.
SAMPLE_INTERVAL_S = 2.0
DEVICE_ID = "cogniaq-node-01"
ROOM_NAME = "IT Block · Room 204"

DEFAULT_SETTINGS = {
    "engine": "snn",                 # "snn" | "agent"
    "source": "virtual",             # "virtual" | "mqtt" | "serial"
    "virtual_host": "127.0.0.1",
    "virtual_port": 7373,
    "mqtt_host": "broker.hivemq.com",
    "mqtt_port": 1883,
    "mqtt_topic": "cogniaq/df92444367/node-01",
    "serial_port": "COM5",
    "serial_baud": 115200,
    "alert_on_moderate": True,
    "buzzer_on_high": True,
    "verify_min": 3,                 # minutes (room time) to re-monitor before judging an action
    "action_timeout_min": 10,        # minutes (room time) to wait for an action before escalating
    "escalate_after": 2,             # failed verifications before escalation
    "agent_horizon_min": 15,
    "agent_autonomy": "full",        # "full" | "advisory"
    "agent_energy_weight": 0.35,
    "sim_speed": 10,
    "rules": DEFAULT_RULES,
}


def normalise(param: str, value: float) -> float:
    lo, hi = NORM_MIN[param], NORM_MAX[param]
    x = (value - lo) / (hi - lo)
    if x < 0.0:
        return 0.0
    if x > 1.0:
        return 1.0
    return x
