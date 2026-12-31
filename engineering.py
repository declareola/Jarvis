"""Engineering calculations and CAD generation (department 06).

Honest arithmetic for common design questions (Ohm's law, voltage dividers,
series/parallel networks, simply-supported beam deflection, gears, energy
cost) plus parametric OpenSCAD scripts Sir can render in OpenSCAD or a CAD
tool. JARVIS computes and drafts; it does not stamp safety-critical designs.
"""

from __future__ import annotations

import math
from typing import Any


class EngineeringError(Exception):
    pass


def _num(params: dict[str, Any], name: str, required: bool = True, default: float | None = None) -> float:
    value = params.get(name, default)
    if value is None:
        if required:
            raise EngineeringError(f"'{name}' is required.")
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EngineeringError(f"'{name}' must be a number.")
    return float(value)


def calculate(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    kind = (kind or "").strip().lower()
    if kind == "ohms_law":
        known = {k: params.get(k) for k in ("voltage", "current", "resistance", "power")}
        present = {k: float(v) for k, v in known.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        if len(present) != 2:
            raise EngineeringError("ohms_law needs exactly two of voltage, current, resistance, power.")
        v = present.get("voltage"); i = present.get("current"); r = present.get("resistance"); p = present.get("power")
        if v is not None and i is not None:
            r = v / i if i else None; p = v * i
        elif v is not None and r is not None:
            i = v / r if r else None; p = (v * v / r) if r else None
        elif i is not None and r is not None:
            v = i * r; p = i * i * r
        elif i is not None and p is not None:
            v = p / i if i else None; r = v / i if i else None
        elif r is not None and p is not None:
            v = math.sqrt(p * r); i = v / r if r else None
        elif v is not None and p is not None:
            i = p / v if v else None; r = v / i if i else None
        else:
            raise EngineeringError("Those two values cannot determine the others.")
        result = {k: (round(float(val), 6) if val is not None else None) for k, val in
                  (("voltage", v), ("current", i), ("resistance", r), ("power", p))}
        return {"kind": kind, "inputs": present, "result": result, "units": {"voltage": "V", "current": "A", "resistance": "ohm", "power": "W"}}

    if kind == "voltage_divider":
        vin = _num(params, "input_voltage"); r1 = _num(params, "r1"); r2 = _num(params, "r2")
        if r1 + r2 <= 0:
            raise EngineeringError("r1 + r2 must be positive.")
        return {"kind": kind, "output_voltage": round(vin * r2 / (r1 + r2), 6),
                "current_ma": round(1000 * vin / (r1 + r2), 6)}

    if kind == "resistor_network":
        resistors = params.get("resistors")
        if not isinstance(resistors, list) or not resistors or len(resistors) > 50:
            raise EngineeringError("resistors must be a list of 1 to 50 numbers.")
        values = []
        for item in resistors:
            if isinstance(item, bool) or not isinstance(item, (int, float)) or float(item) <= 0:
                raise EngineeringError("Each resistor must be a positive number.")
            values.append(float(item))
        voltage = _num(params, "voltage", required=False, default=None) if "voltage" in params else None
        series = sum(values)
        parallel = 1 / sum(1 / v for v in values)
        result: dict[str, Any] = {"series_ohms": round(series, 6), "parallel_ohms": round(parallel, 6)}
        if voltage is not None:
            result["series_current_a"] = round(voltage / series, 6) if series else None
            result["parallel_current_a"] = round(voltage / parallel, 6) if parallel else None
            result["series_power_w"] = round(voltage * voltage / series, 6) if series else None
            result["parallel_power_w"] = round(voltage * voltage / parallel, 6) if parallel else None
        return {"kind": kind, "resistors": values, "result": result}

    if kind == "beam_deflection":
        # Simply supported beam, centred point load. Inputs: mm, N, MPa (=N/mm2), mm^4.
        load_n = _num(params, "load_n"); length_mm = _num(params, "length_mm")
        elastic_mpa = _num(params, "elastic_modulus_mpa"); inertia_mm4 = _num(params, "second_moment_mm4")
        if min(load_n, length_mm, elastic_mpa, inertia_mm4) <= 0:
            raise EngineeringError("load_n, length_mm, elastic_modulus_mpa and second_moment_mm4 must be positive.")
        length_m = length_mm / 1000
        elastic_pa = elastic_mpa * 1e6
        inertia_m4 = inertia_mm4 * 1e-12
        deflection_m = load_n * length_m**3 / (48 * elastic_pa * inertia_m4)
        max_stress_hint = None
        return {"kind": kind, "model": "simply supported beam, centred point load",
                "deflection_mm": round(deflection_m * 1000, 6),
                "span_deflection_ratio": round(deflection_m / length_m, 8) if length_m else None,
                "max_stress_hint": max_stress_hint,
                "caveat": "First-order estimate only. Check section, supports, load case and safety factor before building."}

    if kind == "gear_ratio":
        driver = _num(params, "driver_teeth"); driven = _num(params, "driven_teeth")
        rpm_in = _num(params, "input_rpm", required=False, default=0)
        if driver <= 0 or driven <= 0:
            raise EngineeringError("Teeth counts must be positive.")
        ratio = driven / driver
        return {"kind": kind, "reduction": round(ratio, 6), "output_rpm": round(rpm_in / ratio, 6) if rpm_in else None,
                "torque_multiplier_ideal": round(ratio, 6)}

    if kind == "energy_cost":
        power_w = _num(params, "power_w"); hours = _num(params, "hours_per_day"); days = _num(params, "days")
        tariff = _num(params, "tariff_per_kwh")
        if min(power_w, hours, days, tariff) < 0:
            raise EngineeringError("Energy inputs must not be negative.")
        kwh = power_w / 1000 * hours * days
        return {"kind": kind, "energy_kwh": round(kwh, 6), "cost": round(kwh * tariff, 6),
                "currency_note": "Same currency as tariff_per_kwh."}

    if kind == "allowable_stress":
        yield_mpa = _num(params, "yield_strength_mpa"); safety = _num(params, "safety_factor")
        if yield_mpa <= 0 or safety <= 0:
            raise EngineeringError("yield_strength_mpa and safety_factor must be positive.")
        return {"kind": kind, "allowable_stress_mpa": round(yield_mpa / safety, 6)}

    raise EngineeringError("kind must be ohms_law, voltage_divider, resistor_network, beam_deflection, gear_ratio, energy_cost or allowable_stress.")


def _positive(params: dict[str, Any], name: str, default: float) -> float:
    value = _num(params, name, required=False, default=default)
    if value <= 0 or value > 10000:
        raise EngineeringError(f"'{name}' must be between 0 and 10000 mm.")
    return value


def generate_cad_script(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    kind = (kind or "enclosure").strip().lower()
    width = _positive(params, "width_mm", 120)
    depth = _positive(params, "depth_mm", 80)
    height = _positive(params, "height_mm", 45)
    wall = _positive(params, "wall_mm", 3)
    corner_radius = _num(params, "corner_radius_mm", required=False, default=2)
    if corner_radius < 0 or corner_radius > min(width, depth, height) / 2:
        raise EngineeringError("corner_radius_mm is out of range for these dimensions.")
    if wall * 2 >= min(width, depth, height):
        raise EngineeringError("wall_mm is too thick for these dimensions.")

    if kind == "enclosure":
        script = f"""// JARVIS parametric enclosure — units mm. Render in OpenSCAD, export STL.
// Outer {width} x {depth} x {height}, wall {wall} mm, corner radius {corner_radius} mm.
$fn = 64;
outer_w = {width}; outer_d = {depth}; outer_h = {height}; wall = {wall}; r = {corner_radius};
module rounded_box(w, d, h, r) {{
  hull() {{
    for (x = [-1, 1], y = [-1, 1])
      translate([x * (w/2 - r), y * (d/2 - r), 0]) cylinder(h = h, r = r);
  }}
}}
difference() {{
  rounded_box(outer_w, outer_d, outer_h, r);
  translate([0, 0, wall])
    rounded_box(outer_w - 2*wall, outer_d - 2*wall, outer_h - wall, max(r - wall, 0.5));
}}
"""
        bom = [f"Fabricate one hollow enclosure, outer {width}×{depth}×{height} mm, wall {wall} mm.",
               "Add a lid and cable entry to suit the electronics before fabrication."]
    elif kind == "bracket":
        script = f"""// JARVIS parametric L-bracket — units mm.
width = {width}; leg = {height}; wall = {wall}; depth = {depth};
linear_extrude(depth)
  polygon([ [0,0], [width,0], [width,wall], [wall,wall], [wall,leg], [0,leg] ]);
"""
        bom = [f"One L-bracket {width} mm wide, {height} mm leg, {wall} mm thick, {depth} mm deep.",
               "Drill/fasten holes after confirming mating parts; check bending stress at the inner corner."]
    elif kind == "spacer":
        diameter = _positive(params, "diameter_mm", 30)
        hole = _num(params, "hole_mm", required=False, default=6)
        if hole < 0 or hole >= diameter:
            raise EngineeringError("hole_mm must be smaller than diameter_mm.")
        script = f"""// JARVIS parametric spacer/washer — units mm.
outer_d = {diameter}; hole_d = {hole}; thickness = {height};
difference() {{
  cylinder(h = thickness, d = outer_d);
  translate([0, 0, -1]) cylinder(h = thickness + 2, d = hole_d);
}}
"""
        bom = [f"{int(height) if float(height).is_integer() else height} mm thick spacer, {diameter} mm OD, {hole} mm hole."]
    else:
        raise EngineeringError("CAD kind must be enclosure, bracket or spacer.")
    return {"kind": kind, "parameters_mm": {"width": width, "depth": depth, "height": height, "wall": wall},
            "script": script, "bill_of_materials": bom,
            "caveat": "Draft geometry for review in OpenSCAD/CAD. Verify fit, tolerances and material strength before fabrication."}
