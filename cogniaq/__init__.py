"""CognIAQ core package.

Real-time classroom indoor-air-quality indexing and cognitive-performance
risk prediction with a Leaky Integrate-and-Fire Spiking Neural Network.

Modules
-------
config      parameter bounds, rule thresholds, defaults
labeling    documented severity / risk labelling rule (used for training data)
room        single-zone classroom mass-balance model (digital twin physics)
sensors     MH-Z19B, SDS011, DHT22 and MQ-135 sensor models + wire protocols
snn         5 -> 32 -> 16 -> 3 LIF network inference (bit-identical to firmware)
rules       interpretable rule-based IAQ assessment
decision    fusion of SNN + rules, hysteresis, recommendations
closed_loop alert lifecycle: alert -> recommend -> act -> verify -> escalate
agent       autonomous model-predictive agent (alternative decision engine)
store       SQLite persistence
"""

__version__ = "1.4.0"
