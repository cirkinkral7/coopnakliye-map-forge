"""Deterministic geometry helpers. Coordinates come from seed, never from free-form model guesses."""

from __future__ import annotations

import math
import random
from typing import Any, Iterable, Sequence

Vec3 = list[float]


def _as_vec3(value: Sequence[float]) -> Vec3:
    if len(value) < 3:
        raise ValueError("Expected a 3D coordinate")
    return [float(value[0]), float(value[1]), float(value[2])]


def _dist_xz(a: Sequence[float], b: Sequence[float]) -> float:
    return math.hypot(float(a[0]) - float(b[0]), float(a[2]) - float(b[2]))


def _dist_3(a: Sequence[float], b: Sequence[float]) -> float:
    return math.sqrt(
        (float(a[0]) - float(b[0])) ** 2
        + (float(a[1]) - float(b[1])) ** 2
        + (float(a[2]) - float(b[2])) ** 2
    )


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def grade_pct(a: Sequence[float], b: Sequence[float]) -> float:
    horizontal = max(_dist_xz(a, b), 0.01)
    return abs(float(b[1]) - float(a[1])) / horizontal * 100.0


def heading_deg(a: Sequence[float], b: Sequence[float]) -> float:
    dx = float(b[0]) - float(a[0])
    dz = float(b[2]) - float(a[2])
    return math.degrees(math.atan2(dx, dz))


def turn_radius_m(prev: Sequence[float], current: Sequence[float], nxt: Sequence[float]) -> float:
    ax, az = float(current[0]) - float(prev[0]), float(current[2]) - float(prev[2])
    bx, bz = float(nxt[0]) - float(current[0]), float(nxt[2]) - float(current[2])
    la = math.hypot(ax, az)
    lb = math.hypot(bx, bz)
    if la < 0.01 or lb < 0.01:
        return 999.0
    dot = max(-1.0, min(1.0, (ax * bx + az * bz) / (la * lb)))
    angle = math.acos(dot)
    if angle < 1e-3:
        return 999.0
    chord = min(la, lb)
    return chord / (2.0 * math.sin(angle / 2.0))


def propose_waypoints(
    start: Sequence[float],
    end: Sequence[float],
    max_grade_pct: float,
    roughness: float,
    seed: int = 42,
    point_count: int = 6,
    surfaces: Sequence[str] | None = None,
    widths: Sequence[float] | None = None,
) -> list[dict[str, Any]]:
    """Build a deterministic spline from start to end that respects max grade."""
    rng = random.Random(int(seed))
    start_v = _as_vec3(start)
    end_v = _as_vec3(end)
    count = max(2, int(point_count))
    roughness = max(0.0, min(1.0, float(roughness)))
    max_grade_pct = max(1.0, float(max_grade_pct))

    raw: list[Vec3] = []
    for index in range(count):
        t = index / (count - 1)
        x = _lerp(start_v[0], end_v[0], t)
        z = _lerp(start_v[2], end_v[2], t)
        y = _lerp(start_v[1], end_v[1], t)
        if 0 < index < count - 1:
            lateral = (rng.random() - 0.5) * 2.0 * roughness * 18.0
            dx = end_v[0] - start_v[0]
            dz = end_v[2] - start_v[2]
            length = math.hypot(dx, dz) or 1.0
            nx, nz = -dz / length, dx / length
            x += nx * lateral
            z += nz * lateral
            y += (rng.random() - 0.5) * roughness * 1.5
        raw.append([round(x, 3), round(y, 3), round(z, 3)])

    raw[0] = [round(start_v[0], 3), round(start_v[1], 3), round(start_v[2], 3)]
    raw[-1] = [round(end_v[0], 3), round(end_v[1], 3), round(end_v[2], 3)]

    for index in range(1, len(raw)):
        prev = raw[index - 1]
        current = raw[index]
        horizontal = max(_dist_xz(prev, current), 0.01)
        allowed_dy = horizontal * (max_grade_pct / 100.0)
        dy = current[1] - prev[1]
        if abs(dy) > allowed_dy:
            current[1] = round(prev[1] + math.copysign(allowed_dy, dy), 3)

    default_surfaces = ["asphalt", "gravel", "rock", "mud_deep", "bridge_narrow", "asphalt"]
    default_widths = [6.5, 6.0, 5.5, 5.2, 4.8, 7.5]
    points: list[dict[str, Any]] = []
    for index, pos in enumerate(raw):
        surface_list = list(surfaces) if surfaces else default_surfaces
        width_list = list(widths) if widths else default_widths
        points.append(
            {
                "pos": pos,
                "width": float(width_list[min(index, len(width_list) - 1)]),
                "surface": str(surface_list[min(index, len(surface_list) - 1)]),
            }
        )
    return points


def _spline_points(spline: Sequence[dict[str, Any]] | Sequence[Sequence[float]]) -> list[Vec3]:
    points: list[Vec3] = []
    for item in spline:
        if isinstance(item, dict):
            points.append(_as_vec3(item["pos"] if "pos" in item else item["position"]))
        else:
            points.append(_as_vec3(item))
    return points


def _point_along(points: Sequence[Vec3], distance: float) -> tuple[Vec3, Vec3]:
    remaining = distance
    for index in range(len(points) - 1):
        a = points[index]
        b = points[index + 1]
        seg = _dist_3(a, b)
        if remaining <= seg or index == len(points) - 2:
            t = 0.0 if seg < 1e-6 else min(1.0, remaining / seg)
            pos = [_lerp(a[0], b[0], t), _lerp(a[1], b[1], t), _lerp(a[2], b[2], t)]
            tangent = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
            return pos, tangent
        remaining -= seg
    return points[-1], [0.0, 0.0, 1.0]


def spline_length(points: Sequence[Vec3]) -> float:
    return sum(_dist_3(points[i], points[i + 1]) for i in range(len(points) - 1))


def place_obstacles_along_spline(
    spline_id: str,
    density: float,
    clearance_m: float,
    spline_points: Sequence[dict[str, Any]] | Sequence[Sequence[float]] | None = None,
    seed: int = 42,
    prefab_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Place allowlisted props beside a spline with deterministic offsets."""
    if not spline_points:
        raise ValueError("spline_points is required")
    rng = random.Random(f"{seed}:{spline_id}")
    points = _spline_points(spline_points)
    length = spline_length(points)
    density = max(0.0, float(density))
    clearance_m = max(0.5, float(clearance_m))
    count = max(1, int(round(length / max(18.0, 40.0 / max(density, 0.15)))))
    props = list(prefab_ids) if prefab_ids else ["barrier_concrete"]
    placed: list[dict[str, Any]] = []
    half_width = 3.25
    if spline_points and isinstance(spline_points[0], dict):
        half_width = float(spline_points[0].get("width", 6.5)) * 0.5

    for index in range(count):
        distance = (index + 1) * (length / (count + 1))
        pos, tangent = _point_along(points, distance)
        tx, tz = tangent[0], tangent[2]
        mag = math.hypot(tx, tz) or 1.0
        nx, nz = -tz / mag, tx / mag
        side = -1.0 if index % 2 == 0 else 1.0
        offset = half_width + clearance_m + rng.random() * 0.6
        yaw = heading_deg([0.0, 0.0, 0.0], [tx, 0.0, tz]) + side * 12.0
        placed.append(
            {
                "prefab_id": props[index % len(props)],
                "position": [
                    round(pos[0] + nx * side * offset, 3),
                    round(pos[1], 3),
                    round(pos[2] + nz * side * offset, 3),
                ],
                "rotation_euler": [0.0, round(yaw, 3), 0.0],
            }
        )
    return placed


def check_truck_clearance(
    route_points: Sequence[dict[str, Any]] | Sequence[Sequence[float]],
    obstacles: Sequence[dict[str, Any]] | None = None,
    truck_width_m: float = 2.5,
    truck_length_m: float = 5.5,
    min_road_width_m: float = 4.4,
    safe_turn_radius_m: float = 8.0,
    road_edge_clearance_m: float = 1.5,
) -> dict[str, Any]:
    points_raw = list(route_points)
    widths: list[float] = []
    coords = _spline_points(points_raw)
    for item in points_raw:
        if isinstance(item, dict):
            widths.append(float(item.get("width", 6.5)))
        else:
            widths.append(6.5)

    errors: list[str] = []
    warnings: list[str] = []
    min_width = min(widths) if widths else 0.0
    if min_width < max(min_road_width_m, truck_width_m + 1.5):
        errors.append(
            f"Road width {min_width:.2f}m is below truck clearance "
            f"({truck_width_m:.2f}m + margin)."
        )

    radii: list[float] = []
    for index in range(1, len(coords) - 1):
        radius = turn_radius_m(coords[index - 1], coords[index], coords[index + 1])
        radii.append(radius)
        if radius < safe_turn_radius_m:
            errors.append(
                f"Turn radius {radius:.2f}m at waypoint {index} is below safe {safe_turn_radius_m:.2f}m."
            )

    obstacle_hits: list[str] = []
    for obstacle in obstacles or []:
        position = obstacle.get("position") or obstacle.get("pos")
        if not position:
            continue
        nearest = min(_dist_xz(position, point) for point in coords)
        nearest_width = widths[0]
        for idx, point in enumerate(coords):
            if abs(_dist_xz(position, point) - nearest) < 1e-6:
                nearest_width = widths[idx]
                break
        required = nearest_width * 0.5 + road_edge_clearance_m
        if nearest < required:
            obstacle_hits.append(
                f"{obstacle.get('prefab_id', 'obstacle')} is {nearest:.2f}m from road; needs {required:.2f}m."
            )
    errors.extend(obstacle_hits)

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "min_road_width_m": min_width,
        "min_turn_radius_m": min(radii) if radii else None,
        "truck_width_m": truck_width_m,
        "truck_length_m": truck_length_m,
    }


def check_winch_reach(
    route_points: Sequence[dict[str, Any]] | Sequence[Sequence[float]],
    anchors: Sequence[dict[str, Any]],
    scan_range_m: float = 22.0,
    break_distance_m: float = 28.0,
    hazard_positions: Sequence[Sequence[float]] | None = None,
) -> dict[str, Any]:
    coords = _spline_points(route_points)
    targets = [list(map(float, pos)) for pos in (hazard_positions or [])]
    if not targets and coords:
        targets = coords[1:-1] or coords

    errors: list[str] = []
    details: list[dict[str, Any]] = []
    if not anchors:
        errors.append("At least one winch anchor is required near hazards or steep ramps.")
        return {"ok": False, "errors": errors, "details": details}

    for target in targets:
        distances = [(_dist_3(target, anchor["position"]), anchor.get("id", "?")) for anchor in anchors]
        nearest_dist, nearest_id = min(distances, key=lambda item: item[0])
        details.append(
            {
                "target": target,
                "nearest_anchor": nearest_id,
                "distance_m": round(nearest_dist, 3),
            }
        )
        if nearest_dist > scan_range_m:
            errors.append(
                f"No winch anchor within scan_range {scan_range_m:.1f}m of {target}; "
                f"nearest {nearest_id} is {nearest_dist:.2f}m."
            )
        elif nearest_dist > break_distance_m:
            errors.append(
                f"Anchor {nearest_id} exceeds break_distance {break_distance_m:.1f}m ({nearest_dist:.2f}m)."
            )

    return {
        "ok": not errors,
        "errors": errors,
        "details": details,
        "scan_range_m": scan_range_m,
        "break_distance_m": break_distance_m,
    }


def check_route_grades(
    route_points: Sequence[dict[str, Any]] | Sequence[Sequence[float]],
    hard_max_grade_pct: float = 28.0,
    recommended_max_grade_pct: float = 18.0,
) -> dict[str, Any]:
    coords = _spline_points(route_points)
    errors: list[str] = []
    warnings: list[str] = []
    grades: list[float] = []
    for index in range(len(coords) - 1):
        grade = grade_pct(coords[index], coords[index + 1])
        grades.append(grade)
        if grade > hard_max_grade_pct:
            errors.append(
                f"Segment {index}->{index + 1} grade {grade:.2f}% exceeds hard max {hard_max_grade_pct:.2f}%."
            )
        elif grade > recommended_max_grade_pct:
            warnings.append(
                f"Segment {index}->{index + 1} grade {grade:.2f}% exceeds recommended {recommended_max_grade_pct:.2f}%."
            )
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "max_grade_pct": max(grades) if grades else 0.0,
        "grades_pct": [round(value, 3) for value in grades],
    }


def offset_point(origin: Sequence[float], yaw_deg: float, local_x: float, local_z: float) -> Vec3:
    yaw = math.radians(yaw_deg)
    cos_y = math.cos(yaw)
    sin_y = math.sin(yaw)
    x = float(origin[0]) + local_x * cos_y + local_z * sin_y
    z = float(origin[2]) - local_x * sin_y + local_z * cos_y
    return [round(x, 3), round(float(origin[1]), 3), round(z, 3)]
