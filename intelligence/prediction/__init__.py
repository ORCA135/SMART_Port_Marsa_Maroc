"""Leakage-safe prediction of vessel waiting time and congestion risk (Milestone 5).

IMPORTANT: models are trained on SYNTHETIC simulation data. They demonstrate that the
synthetic assumptions can be learned; they are NOT validated for the Port of Casablanca.
"""

PIPELINE_VERSION = "prediction-pipeline/1.0.0"

LIMITATIONS = (
    "Trained exclusively on synthetic data produced by this platform's generator and SimPy "
    "simulation (FIFO berth policy). Predictions reflect the synthetic assumptions, not real "
    "Port of Casablanca / Marsa Maroc operations, and have not been validated against real "
    "data. Do not use them for operational decisions."
)
