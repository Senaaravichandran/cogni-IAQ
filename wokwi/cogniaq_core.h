// CognIAQ decision core: portable C++ (no Arduino dependencies).
// Mirrors cogniaq/config.py, snn.py, rules.py, decision.py and sensors.py, so the
// node and the gateway give the same answer for the same 10 x 5 window.
#pragma once
#include <math.h>
#include <stdint.h>
#include <string.h>
#include "snn_model.h"

enum Param { P_CO2 = 0, P_PM25, P_TEMP, P_RH, P_TVOC, N_PARAM };
static const char *const PARAM_KEY[N_PARAM] = {"co2", "pm25", "temp", "rh", "tvoc"};
static const char *const RISK_LABEL[3] = {"LOW", "MODERATE", "HIGH"};

// ---- preprocessing ---------------------------------------------------------
static const double NORM_MIN[N_PARAM] = {400.0, 0.0, 18.0, 20.0, 0.0};
static const double NORM_MAX[N_PARAM] = {2500.0, 150.0, 35.0, 90.0, 1000.0};
static const double PLAUS_MIN[N_PARAM] = {300.0, 0.0, -10.0, 0.0, 0.0};
static const double PLAUS_MAX[N_PARAM] = {5000.0, 999.9, 60.0, 100.0, 5000.0};

static inline double normalise(int p, double v) {
  double x = (v - NORM_MIN[p]) / (NORM_MAX[p] - NORM_MIN[p]);
  return x < 0.0 ? 0.0 : (x > 1.0 ? 1.0 : x);
}
static inline bool plausible(int p, double v) {
  return !isnan(v) && v >= PLAUS_MIN[p] && v <= PLAUS_MAX[p];
}

// MQ-135: 5 V module, RL 10k, R0 20k, AO through a 10k/20k divider into a 12-bit ADC.
static inline double mq135_ppb(int raw) {
  double vout = (raw * 3.3 / 4095.0) / (2.0 / 3.0);
  if (vout < 0.01) return 0.0;
  double ratio = (10000.0 * (5.0 - vout) / vout) / 20000.0;
  if (ratio <= 0.0) return 5000.0;
  double c = 100.0 * (pow(ratio / 3.6, 1.0 / -0.45) - 1.0);
  return c < 0.0 ? 0.0 : c;
}

// ---- LIF-SNN 5-32-16-3 -------------------------------------------------------
struct SnnResult {
  int cls;
  int counts[SNN_N_OUT];
};

class Snn {
 public:
  // window[t][p], oldest row first, values in [0, 1]
  SnnResult infer(const double window[SNN_T][SNN_N_IN], uint32_t seq) {
    memset(u1, 0, sizeof u1); memset(u2, 0, sizeof u2); memset(u3, 0, sizeof u3);
    rng = seq * 2654435761u + 0x9E3779B9u;
    if (!rng) rng = 0x12345678u;
    SnnResult r = {0, {0, 0, 0}};
    double memsum[SNN_N_OUT] = {0, 0, 0}, pre[SNN_N_OUT];
    for (int t = 0; t < SNN_T; t++) {
      double in[SNN_N_IN];
      for (int i = 0; i < SNN_N_IN; i++)
        in[i] = SNN_ENCODING_DIRECT ? window[t][i] : (uniform() < window[t][i] ? 1.0 : 0.0);
      for (int j = 0; j < SNN_N_H1; j++) {
        double acc = 0.0;
        for (int i = 0; i < SNN_N_IN; i++) acc += (double)SNN_W1[i][j] * in[i];
        s1[j] = fire(u1[j], acc, nullptr);
      }
      for (int j = 0; j < SNN_N_H2; j++) {
        double acc = 0.0;
        for (int i = 0; i < SNN_N_H1; i++) if (s1[i]) acc += (double)SNN_W2[i][j];
        s2[j] = fire(u2[j], acc, nullptr);
      }
      for (int j = 0; j < SNN_N_OUT; j++) {
        double acc = 0.0;
        for (int i = 0; i < SNN_N_H2; i++) if (s2[i]) acc += (double)SNN_W3[i][j];
        r.counts[j] += fire(u3[j], acc, &pre[j]);
        memsum[j] += pre[j];
      }
    }
    for (int k = 1; k < SNN_N_OUT; k++)  // ties: membrane sum, then the more cautious class
      if (r.counts[k] > r.counts[r.cls] || (r.counts[k] == r.counts[r.cls] && memsum[k] >= memsum[r.cls])) r.cls = k;
    return r;
  }

 private:
  double u1[SNN_N_H1], u2[SNN_N_H2], u3[SNN_N_OUT];
  uint8_t s1[SNN_N_H1], s2[SNN_N_H2];
  uint32_t rng;

  static uint8_t fire(double &u, double input, double *pre) {
    double v = SNN_BETA * u + input;
    if (pre) *pre = v;
    if (v >= SNN_VTH) { u = 0.0; return 1; }
    u = v;
    return 0;
  }
  double uniform() {
    rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
    return (rng >> 8) * (1.0 / 16777216.0);
  }
};

// ---- rule check --------------------------------------------------------------
struct Rules {
  double co2_mod = 1000, co2_high = 1500, pm_mod = 35, pm_high = 55, tvoc_mod = 220, tvoc_high = 660;
  double t_low = 18, t_mod = 27, t_high = 30;
  double rh_low_high = 25, rh_low = 30, rh_mod = 60, rh_high = 70;
};

static inline int paramStatus(const Rules &r, int p, double v) {
  switch (p) {
    case P_CO2:  return v >= r.co2_high ? 2 : v >= r.co2_mod ? 1 : 0;
    case P_PM25: return v >= r.pm_high ? 2 : v >= r.pm_mod ? 1 : 0;
    case P_TVOC: return v >= r.tvoc_high ? 2 : v >= r.tvoc_mod ? 1 : 0;
    case P_TEMP: return v >= r.t_high ? 2 : (v >= r.t_mod || v < r.t_low) ? 1 : 0;
    default:     return (v >= r.rh_high || v < r.rh_low_high) ? 2 : (v >= r.rh_mod || v < r.rh_low) ? 1 : 0;
  }
}

static inline int ruleCheck(const Rules &r, const double v[N_PARAM], int status[N_PARAM]) {
  int top = 0, pollutants = 0;
  for (int p = 0; p < N_PARAM; p++) {
    status[p] = paramStatus(r, p, v[p]);
    if (status[p] > top) top = status[p];
    if (status[p] >= 1 && (p == P_CO2 || p == P_PM25 || p == P_TVOC)) pollutants++;
  }
  return pollutants >= 2 ? 2 : top;
}

// ---- hysteresis: HIGH at once, MODERATE after two windows, fall after three -----
struct AlertLevel {
  int level = 0, lower = 0, rising = 0;
  int update(int fused) {
    if (fused > level) {
      lower = 0;
      if (fused == 2 || ++rising >= 2) { level = fused; rising = 0; }
      return level;
    }
    rising = 0;
    if (fused == level) lower = 0;
    else if (++lower >= 3) { level = fused; lower = 0; }
    return level;
  }
};
