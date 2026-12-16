"""Generate wokwi/ from firmware/ so the simulated and the physical node share one source."""
import os
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW = os.path.join(ROOT, "firmware", "cogniaq_esp32")
WK = os.path.join(ROOT, "wokwi")

src = open(os.path.join(FW, "cogniaq_esp32.ino"), encoding="utf-8").read()
assert src.count("#define WOKWI_SIM 0") == 1
with open(os.path.join(WK, "sketch.ino"), "w", encoding="utf-8", newline="\n") as f:
    f.write(src.replace("#define WOKWI_SIM 0", "#define WOKWI_SIM 1"))
for h in ("cogniaq_core.h", "snn_model.h"):
    shutil.copyfile(os.path.join(FW, h), os.path.join(WK, h))
print("wokwi/ updated from firmware/")
