"""Paket model catu daya (PSU multi-rel 12V/5V/3,3V) untuk simulasi ESP32."""

from .psu import PSU_DEFAULT_SPEC, PowerSupply, PowerSupplySpec

__all__ = [
    "PSU_DEFAULT_SPEC",
    "PowerSupplySpec",
    "PowerSupply",
]
