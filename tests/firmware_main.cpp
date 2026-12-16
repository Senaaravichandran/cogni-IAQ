// Runs the real firmware core (cogniaq_core.h) on a PC. Input: one line per case, values separated by spaces.
#include <stdio.h>
#include "../firmware/cogniaq_esp32/cogniaq_core.h"

int main() {
  static Snn snn;
  Rules rules;
  AlertLevel alert;
  unsigned seq;
  while (scanf("%u", &seq) == 1) {
    double raw[SNN_T][SNN_N_IN], x[SNN_T][SNN_N_IN];
    for (int t = 0; t < SNN_T; t++)
      for (int p = 0; p < SNN_N_IN; p++) {
        if (scanf("%lf", &raw[t][p]) != 1) return 1;
        x[t][p] = normalise(p, raw[t][p]);
      }
    int status[N_PARAM];
    SnnResult r = snn.infer(x, seq);
    int rule = ruleCheck(rules, raw[SNN_T - 1], status);
    int level = alert.update(r.cls > rule ? r.cls : rule);
    printf("%d %d %d %d %d %d\n", r.cls, r.counts[0], r.counts[1], r.counts[2], rule, level);
  }
  return 0;
}
