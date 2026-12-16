/*  CognIAQ node firmware v1.4.0  (ESP32 DevKitC, Arduino core 3.x)

    sense -> validate -> normalise -> 10 x 5 FIFO -> LIF-SNN + rule check
          -> cautious fusion -> LED / buzzer / relays / OLED -> telemetry

    One sketch, two builds:
      WOKWI_SIM 1  Wokwi simulator. Wokwi has no MH-Z19B, SDS011 or MQ-135 part,
                   so three potentiometers stand in for CO2, PM2.5 and TVOC.
                   The DHT22, OLED, LED, buzzer and relays are the real parts.
      WOKWI_SIM 0  physical node with every sensor on its own bus.

    Telemetry is one JSON object per line on USB serial (115200) and on
    <MQTT_TOPIC>/tel, /hw, /log, /boot.  Commands arrive as JSON lines on serial
    or on <MQTT_TOPIC>/cmd.

    Libraries: DHT sensor library for ESPx, Adafruit SSD1306, Adafruit GFX
    Library, PubSubClient, ArduinoJson (v7).                                   */

#define WOKWI_SIM 1

#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <ArduinoJson.h>
#include <DHTesp.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <Wire.h>
#include <mbedtls/base64.h>
#include "cogniaq_core.h"

#if WOKWI_SIM
const char *WIFI_SSID = "Wokwi-GUEST";
const char *WIFI_PASS = "";
#else
const char *WIFI_SSID = "YOUR_WIFI_NAME";      // edit before flashing
const char *WIFI_PASS = "YOUR_WIFI_PASSWORD";
#endif
const char *MQTT_HOST = "broker.hivemq.com";   // public test broker: demo data only
const int MQTT_PORT = 1883;
#define MQTT_TOPIC "cogniaq/df92444367/node-01"                 // must match Settings > Device source
const char *DEVICE_ID = "cogniaq-node-01";
const char *FW_VERSION = "1.4.0";

const int PIN_DHT = 15, PIN_MQ135 = 34, PIN_SDA = 21, PIN_SCL = 22;
const int PIN_LED = 25, PIN_BUZZER = 26, PIN_FAN = 27, PIN_PURIFIER = 14;
const int PIN_POT_CO2 = 35, PIN_POT_PM = 32;   // Wokwi only
const int MHZ_RX = 16, MHZ_TX = 17, SDS_RX = 5, SDS_TX = 4;
const uint32_t SAMPLE_MS = 2000;

Adafruit_SSD1306 oled(128, 64, &Wire, -1);
DHTesp dht;
WiFiClient net;
PubSubClient mqtt(net);
Snn snn;
Rules rules;
AlertLevel alertLevel;

double window_[SNN_T][SNN_N_IN];
int filled = 0;
uint32_t seq = 0, lastSample = 0, lastWifiTry = 0, lastMqttTry = 0;
bool alertOnModerate = true, buzzerOnHigh = true, muted = false;
bool fanOn = false, purifierOn = false, ledOn = false, buzzerOn = false;
char engineTag[4] = "SNN", note[20] = "";
uint8_t mhzFrame[9], sdsFrame[10];
bool mhzOk = false, sdsOk = false;
float pm10 = 0;
int adcTvoc = 0;
char out[2300];

// ------------------------------------------------------------------ output
void emitLine(const char *sub, const char *line) {
  Serial.println(line);
  if (mqtt.connected()) {
    char topic[96];
    snprintf(topic, sizeof topic, "%s/%s", MQTT_TOPIC, sub);
    mqtt.publish(topic, line);
  }
}

void logf(char lvl, const char *tag, const char *fmt, ...) {
  char msg[200], line[260];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(msg, sizeof msg, fmt, ap);
  va_end(ap);
  snprintf(line, sizeof line, "%c (%7lu) %s: %s", lvl, (unsigned long)millis(), tag, msg);
  emitLine("log", line);
}

void sendBoot() {
  snprintf(out, sizeof out,
           "{\"t\":\"boot\",\"dev\":\"%s\",\"fw\":\"%s\",\"model\":\"%s\",\"encoding\":\"%s\",\"interval\":%.1f,\"wokwi\":%d}",
           DEVICE_ID, FW_VERSION, SNN_MODEL_ID, SNN_ENCODING_DIRECT ? "direct" : "rate", SAMPLE_MS / 1000.0, WOKWI_SIM);
  emitLine("boot", out);
}

void hex(char *dst, const uint8_t *b, int n) {
  for (int i = 0; i < n; i++) sprintf(dst + 3 * i, i + 1 < n ? "%02X " : "%02X", b[i]);
}

// ------------------------------------------------------------------ sensors
double readCO2() {
#if WOKWI_SIM
  return round(400.0 + analogRead(PIN_POT_CO2) * 2100.0 / 4095.0);
#else
  static const uint8_t CMD[9] = {0xFF, 0x01, 0x86, 0, 0, 0, 0, 0, 0x79};
  while (Serial2.available()) Serial2.read();
  Serial2.write(CMD, 9);
  mhzOk = false;
  if (Serial2.readBytes(mhzFrame, 9) != 9 || mhzFrame[0] != 0xFF || mhzFrame[1] != 0x86) return NAN;
  uint8_t cs = 0;
  for (int i = 1; i < 8; i++) cs += mhzFrame[i];
  if ((uint8_t)(0xFF - cs + 1) != mhzFrame[8]) return NAN;
  mhzOk = true;
  return mhzFrame[2] * 256 + mhzFrame[3];
#endif
}

// The SDS011 streams one 10-byte frame per second: keep the newest valid one.
double readPM25() {
#if WOKWI_SIM
  return round(analogRead(PIN_POT_PM) * 1500.0 / 4095.0) / 10.0;
#else
  static double last = NAN;
  static uint32_t lastOk = 0;
  static uint8_t b[10];
  static int n = 0;
  while (Serial1.available()) {
    uint8_t c = Serial1.read();
    if (n == 0 && c != 0xAA) continue;
    if (n == 1 && c != 0xC0) { n = 0; continue; }
    b[n++] = c;
    if (n < 10) continue;
    n = 0;
    uint8_t cs = 0;
    for (int i = 2; i < 8; i++) cs += b[i];
    if (cs != b[8] || b[9] != 0xAB) continue;
    memcpy(sdsFrame, b, 10);
    last = (b[2] | b[3] << 8) / 10.0;
    pm10 = (b[4] | b[5] << 8) / 10.0f;
    lastOk = millis();
  }
  sdsOk = lastOk && millis() - lastOk < 5000;
  return sdsOk ? last : NAN;
#endif
}

double readTVOC() {
  uint32_t sum = 0;
  for (int i = 0; i < 16; i++) sum += analogRead(PIN_MQ135);
  adcTvoc = sum / 16;
#if WOKWI_SIM
  return round(adcTvoc * 1000.0 / 4095.0);
#else
  return round(mq135_ppb(adcTvoc) * 10.0) / 10.0;
#endif
}

// ------------------------------------------------------------------ display
const char *dominantText(const int st[N_PARAM]) {
  static const char *const MSG[N_PARAM] = {"VENTILATE ROOM", "CHECK DUST SOURCE", "REDUCE HEAT", "CHECK HUMIDITY", "CHECK VOC SOURCE"};
  static const int ORDER[N_PARAM] = {P_CO2, P_PM25, P_TVOC, P_TEMP, P_RH};
  for (int s = 2; s >= 1; s--)
    for (int i = 0; i < N_PARAM; i++) if (st[ORDER[i]] == s) return MSG[ORDER[i]];
  return "CHECK ROOM";
}

void drawStatus(const double v[N_PARAM], const SnnResult &s, int level, const int st[N_PARAM]) {
  oled.clearDisplay();
  oled.setTextColor(SSD1306_WHITE);
  oled.setTextSize(1);
  oled.setCursor(0, 0); oled.print("COGNIAQ R204");
  oled.setCursor(110, 0); oled.print(engineTag);
  oled.drawFastHLine(0, 9, 128, SSD1306_WHITE);
  if (filled < SNN_T) {
    oled.setCursor(0, 13); oled.print("WARMING UP");
    oled.setCursor(0, 23); oled.printf("BUFFER %d/10", filled);
  } else {
    oled.setTextSize(2); oled.setCursor(0, 12); oled.print(level == 1 ? "MOD" : RISK_LABEL[level]);
    oled.setTextSize(1);
    oled.setCursor(74, 12); oled.print("SNN L/M/H");
    oled.setCursor(74, 21); oled.printf("%d/%d/%d", s.counts[0], s.counts[1], s.counts[2]);
  }
  oled.setCursor(0, 32); oled.printf("CO2 %.0fPPM", v[P_CO2]);
  oled.setCursor(80, 32); oled.printf("PM %.0f", v[P_PM25]);
  oled.setCursor(0, 42); oled.printf("T %.1fC RH %.0f%%", v[P_TEMP], v[P_RH]);
  oled.setCursor(98, 42); oled.printf("V%.0f", v[P_TVOC] > 999 ? 999 : v[P_TVOC]);
  if (level >= 1 || note[0]) {
    bool inv = seq % 2 == 0;
    if (inv) oled.fillRect(0, 53, 128, 11, SSD1306_WHITE); else oled.drawRect(0, 53, 128, 11, SSD1306_WHITE);
    oled.setTextColor(inv ? SSD1306_BLACK : SSD1306_WHITE);
    oled.setCursor(2, 55);
    if (note[0]) oled.print(note); else oled.printf("! %s", dominantText(st));
  } else {
    oled.setCursor(0, 55); oled.print("AIR OK");
    oled.setCursor(116, 55); oled.printf("%c%c", fanOn ? 'F' : '-', purifierOn ? 'P' : '-');
  }
  oled.display();
}

// ------------------------------------------------------------------ commands
void handleCommand(const char *json, size_t len) {
  JsonDocument d;
  if (deserializeJson(d, json, len)) return;
  const char *cmd = d["cmd"] | "";
  if (!strcmp(cmd, "relay")) {
    const char *ch = d["ch"] | "";
    bool on = d["on"] | false;
    if (!strcmp(ch, "fan")) { fanOn = on; digitalWrite(PIN_FAN, on); }
    else if (!strcmp(ch, "purifier")) { purifierOn = on; digitalWrite(PIN_PURIFIER, on); }
    else return;
    logf('I', "relay", "%s -> %s", ch, on ? "ON" : "OFF");
  } else if (!strcmp(cmd, "mute")) {
    muted = d["on"] | true;
    logf('I', "alert", "buzzer %s", muted ? "muted" : "unmuted");
  } else if (!strcmp(cmd, "engine")) {
    strcpy(engineTag, !strcmp(d["name"] | "", "agent") ? "AGT" : "SNN");
  } else if (!strcmp(cmd, "note")) {
    strlcpy(note, d["text"] | "", sizeof note);
  } else if (!strcmp(cmd, "cfg")) {
    alertOnModerate = d["alert_on_moderate"] | alertOnModerate;
    buzzerOnHigh = d["buzzer_on_high"] | buzzerOnHigh;
    JsonObject r = d["rules"];
    if (r) {
      rules.co2_mod = r["co2"]["moderate"] | rules.co2_mod;    rules.co2_high = r["co2"]["high"] | rules.co2_high;
      rules.pm_mod = r["pm25"]["moderate"] | rules.pm_mod;     rules.pm_high = r["pm25"]["high"] | rules.pm_high;
      rules.tvoc_mod = r["tvoc"]["moderate"] | rules.tvoc_mod; rules.tvoc_high = r["tvoc"]["high"] | rules.tvoc_high;
      rules.t_mod = r["temp"]["moderate"] | rules.t_mod;       rules.t_high = r["temp"]["high"] | rules.t_high;
      rules.rh_mod = r["rh"]["moderate"] | rules.rh_mod;       rules.rh_high = r["rh"]["high"] | rules.rh_high;
    }
    logf('I', "cfg", "configuration updated from gateway");
  } else if (!strcmp(cmd, "ping")) {
    logf('I', "link", "pong");
  } else if (!strcmp(cmd, "reboot")) {
    logf('W', "cogniaq", "rebooting on request");
    delay(200);
    ESP.restart();
  }
}

void onMqtt(char *, byte *payload, unsigned int len) { handleCommand((const char *)payload, len); }

void pollSerial() {
  static char line[700];
  static size_t n = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') { if (n) handleCommand(line, n); n = 0; }
    else if (n < sizeof line) line[n++] = c;
  }
}

void maintainNetwork() {
  if (WiFi.status() != WL_CONNECTED) {
    if (millis() - lastWifiTry > 15000 || !lastWifiTry) {
      lastWifiTry = millis();
      WiFi.begin(WIFI_SSID, WIFI_PASS, WOKWI_SIM ? 6 : 0);
    }
    return;
  }
  if (!mqtt.connected() && (millis() - lastMqttTry > 5000 || !lastMqttTry)) {
    lastMqttTry = millis();
    char id[40];
    snprintf(id, sizeof id, "cogniaq-%08lx", (unsigned long)esp_random());
    if (mqtt.connect(id)) {
      mqtt.subscribe(MQTT_TOPIC "/cmd");
      logf('I', "wifi", "ip %s RSSI %d dBm", WiFi.localIP().toString().c_str(), WiFi.RSSI());
      logf('I', "mqtt", "connected, publishing to %s", MQTT_TOPIC);
      sendBoot();
    } else {
      logf('W', "mqtt", "connect failed, state %d", mqtt.state());
    }
  }
  mqtt.loop();
}

// ------------------------------------------------------------------ main sample
void sampleOnce() {
  uint32_t t0 = micros();
  double v[N_PARAM];
  v[P_CO2] = readCO2();
  v[P_PM25] = readPM25();
  TempAndHumidity th = dht.getTempAndHumidity();
  v[P_TEMP] = round(th.temperature * 10.0) / 10.0;
  v[P_RH] = round(th.humidity * 10.0) / 10.0;
  v[P_TVOC] = readTVOC();
  seq++;

  for (int p = 0; p < N_PARAM; p++)
    if (!plausible(p, v[p])) { logf('W', "pre", "sample %lu rejected, no valid %s", (unsigned long)seq, PARAM_KEY[p]); return; }

  if (filled == SNN_T) memmove(window_[0], window_[1], sizeof(window_[0]) * (SNN_T - 1));
  else filled++;
  double *x = window_[filled - 1];
  for (int p = 0; p < N_PARAM; p++) x[p] = normalise(p, v[p]);

  int st[N_PARAM], rule = ruleCheck(rules, v, st), fused = rule, level = 0;
  bool full = filled == SNN_T;
  SnnResult s = {0, {0, 0, 0}};
  uint32_t snnUs = 0;
  if (full) {
    uint32_t a = micros();
    s = snn.infer(window_, seq);
    snnUs = micros() - a;
    fused = s.cls > rule ? s.cls : rule;       // cautious fusion
    level = alertLevel.update(fused);
  }
  ledOn = level >= 2 || (level == 1 && alertOnModerate);
  buzzerOn = level >= 2 && buzzerOnHigh && !muted;
  digitalWrite(PIN_LED, ledOn);
  drawStatus(v, s, level, st);

  char snnJson[80] = "null", flags[60] = "";
  if (full) snprintf(snnJson, sizeof snnJson, "{\"cls\":%d,\"counts\":[%d,%d,%d],\"us\":%lu}", s.cls, s.counts[0], s.counts[1], s.counts[2], (unsigned long)snnUs);
  for (int p = 0; p < N_PARAM; p++)
    if (st[p]) { if (flags[0]) strcat(flags, ","); strcat(flags, "\""); strcat(flags, PARAM_KEY[p]); strcat(flags, "\""); }
  snprintf(out, sizeof out,
           "{\"t\":\"tel\",\"dev\":\"%s\",\"fw\":\"%s\",\"seq\":%lu,\"ms\":%lu,\"dt_room\":%.1f,"
           "\"r\":{\"co2\":%.0f,\"pm25\":%.1f,\"temp\":%.1f,\"rh\":%.1f,\"tvoc\":%.1f},"
           "\"x\":[%.15g,%.15g,%.15g,%.15g,%.15g],\"buf\":%d,\"snn\":%s,\"rule\":{\"cls\":%d,\"flags\":[%s]},"
           "\"fused\":%d,\"src\":\"%s\",\"level\":%d,"
           "\"out\":{\"led\":%d,\"buzzer\":%d,\"fan\":%d,\"purifier\":%d},\"muted\":%d,\"engine\":\"%s\",\"rssi\":%d,\"heap\":%lu}",
           DEVICE_ID, FW_VERSION, (unsigned long)seq, (unsigned long)millis(), SAMPLE_MS / 1000.0,
           v[0], v[1], v[2], v[3], v[4], x[0], x[1], x[2], x[3], x[4], filled, snnJson, rule, flags,
           fused, !full ? "RULES" : s.cls == rule ? "AGREE" : s.cls > rule ? "SNN" : "RULES", level,
           ledOn, buzzerOn, fanOn, purifierOn, muted, engineTag, WiFi.RSSI(), (unsigned long)ESP.getFreeHeap());
  emitLine("tel", out);

  // hardware frame: raw bus bytes (physical build), ADC, pins and the OLED framebuffer
  char mhz[32] = "", sds[32] = "";
  if (mhzOk) hex(mhz, mhzFrame, 9);
  if (sdsOk) hex(sds, sdsFrame, 10);
  static char b64[1400];
  size_t b64len = 0;
  mbedtls_base64_encode((unsigned char *)b64, sizeof b64, &b64len, oled.getBuffer(), 1024);
  b64[b64len < sizeof b64 ? b64len : sizeof b64 - 1] = 0;
  snprintf(out, sizeof out,
           "{\"t\":\"hw\",\"seq\":%lu,\"wokwi\":%d,\"bus\":{\"mhz19_tx\":\"%s\",\"mhz19_rx\":\"%s\",\"sds011\":\"%s\",\"dht22\":\"\",\"i2c\":\"3C 40 + 1024 B\"},"
           "\"adc\":{\"gpio34\":%d,\"mv\":%d},\"pm10\":%.1f,\"loop_us\":%lu,\"snn_us\":%lu,"
           "\"pins\":{\"25\":%d,\"26\":%d,\"27\":%d,\"14\":%d,\"34\":%d},\"oled\":\"%s\"}",
           (unsigned long)seq, WOKWI_SIM, mhzOk ? "FF 01 86 00 00 00 00 00 79" : "", mhz, sds, adcTvoc, (int)(adcTvoc * 3300L / 4095), pm10,
           (unsigned long)(micros() - t0), (unsigned long)snnUs, ledOn, buzzerOn, fanOn, purifierOn, adcTvoc, b64);
  emitLine("hw", out);

  logf('I', "sense", "#%lu CO2=%.0fppm PM2.5=%.1f T=%.1fC RH=%.1f%% TVOC=%.0fppb", (unsigned long)seq, v[0], v[1], v[2], v[3], v[4]);
  if (full)
    logf('I', "snn", "window #%lu -> %s spikes L/M/H=%d/%d/%d rules=%s fused=%s %lu us", (unsigned long)seq, RISK_LABEL[s.cls],
         s.counts[0], s.counts[1], s.counts[2], RISK_LABEL[rule], RISK_LABEL[fused], (unsigned long)snnUs);
  else
    logf('I', "buf", "buffer %d/%d", filled, SNN_T);
}

void setup() {
  Serial.setRxBufferSize(1024);
  Serial.begin(115200);
  for (int p : {PIN_LED, PIN_BUZZER, PIN_FAN, PIN_PURIFIER}) { pinMode(p, OUTPUT); digitalWrite(p, LOW); }
  analogReadResolution(12);
  Wire.begin(PIN_SDA, PIN_SCL);
  if (!oled.begin(SSD1306_SWITCHCAPVCC, 0x3C)) Serial.println("E oled: SSD1306 not found at 0x3C");
  oled.clearDisplay(); oled.display();
  dht.setup(PIN_DHT, DHTesp::DHT22);
#if !WOKWI_SIM
  Serial2.begin(9600, SERIAL_8N1, MHZ_RX, MHZ_TX);
  Serial2.setTimeout(200);
  Serial1.begin(9600, SERIAL_8N1, SDS_RX, SDS_TX);
#endif
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMqtt);
  mqtt.setBufferSize(2500);
  WiFi.mode(WIFI_STA);
  logf('I', "cogniaq", "CognIAQ node firmware v%s (%s)", FW_VERSION, DEVICE_ID);
  logf('I', "snn", "model %s loaded: LIF 5-32-16-3, T=%d", SNN_MODEL_ID, SNN_T);
  sendBoot();
}

void loop() {
  maintainNetwork();
  pollSerial();
  if (millis() - lastSample >= SAMPLE_MS) { lastSample = millis(); sampleOnce(); }
  static bool sounding = false;
  bool want = buzzerOn && (millis() / 250) % 4 == 0;   // short beep once a second
  if (want != sounding) { sounding = want; if (want) tone(PIN_BUZZER, 2700); else noTone(PIN_BUZZER); }
  delay(5);
}
