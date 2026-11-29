"""Small, dependency-free geometry helpers.

Everything on the map lives in "map km": an Albers equal-area projection of the
contiguous US, shifted so the top-left of the map is (0, 0) and y points *down*
(like screen coordinates). Both the hex grid and the browser use this space.
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from typing import IO, Iterable, Iterator

R_EARTH_KM = 6371.0088


class Albers:
    """Albers equal-area conic, standard USGS parameters for the lower 48."""

    def __init__(self, lat1=29.5, lat2=45.5, lat0=37.5, lon0=-96.0):
        p1, p2, p0 = map(math.radians, (lat1, lat2, lat0))
        self.lon0 = math.radians(lon0)
        self.n = (math.sin(p1) + math.sin(p2)) / 2
        self.c = math.cos(p1) ** 2 + 2 * self.n * math.sin(p1)
        self.rho0 = R_EARTH_KM * math.sqrt(self.c - 2 * self.n * math.sin(p0)) / self.n

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        rho = R_EARTH_KM * math.sqrt(self.c - 2 * self.n * math.sin(math.radians(lat))) / self.n
        theta = self.n * (math.radians(lon) - self.lon0)
        return rho * math.sin(theta), self.rho0 - rho * math.cos(theta)

    def inverse(self, x: float, y: float) -> tuple[float, float]:
        """Albers km → (lon, lat)."""
        dy = self.rho0 - y
        rho = math.hypot(x, dy)
        theta = math.atan2(x, dy)
        s = (self.c - (rho * self.n / R_EARTH_KM) ** 2) / (2 * self.n)
        return math.degrees(self.lon0 + theta / self.n), math.degrees(math.asin(max(-1.0, min(1.0, s))))


class AlbersEllipsoid:
    """Ellipsoidal Albers equal-area (Snyder 1987, eqs. 14-3..14-6), output in metres.

    Defaults are EPSG:5070 (NAD83 / Conus Albers): GRS80, lat0 23, lon0 -96,
    standard parallels 29.5 and 45.5. Used to look up rasters such as NLCD.
    """

    def __init__(self, lat1=29.5, lat2=45.5, lat0=23.0, lon0=-96.0, a=6378137.0, inv_f=298.257222101):
        f = 1 / inv_f
        self.a = a
        self.e2 = f * (2 - f)
        self.e = math.sqrt(self.e2)
        self.lon0 = math.radians(lon0)
        p1, p2, p0 = map(math.radians, (lat1, lat2, lat0))
        m1, m2 = self._m(p1), self._m(p2)
        q1, q2, q0 = self._q(p1), self._q(p2), self._q(p0)
        self.n = (m1 * m1 - m2 * m2) / (q2 - q1)
        self.c = m1 * m1 + self.n * q1
        self.rho0 = a * math.sqrt(self.c - self.n * q0) / self.n

    def _m(self, phi: float) -> float:
        s = math.sin(phi)
        return math.cos(phi) / math.sqrt(1 - self.e2 * s * s)

    def _q(self, phi: float) -> float:
        s, e = math.sin(phi), self.e
        return (1 - self.e2) * (s / (1 - self.e2 * s * s) - math.log((1 - e * s) / (1 + e * s)) / (2 * e))

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        rho = self.a * math.sqrt(self.c - self.n * self._q(math.radians(lat))) / self.n
        theta = self.n * (math.radians(lon) - self.lon0)
        return rho * math.sin(theta), self.rho0 - rho * math.cos(theta)


class _InsetRegion:
    """One map inset (Alaska, Hawaii): its own Albers parameters and scale, placed in a box in map km.

    Defined by a plain JSON-safe dict so the whole projection round-trips through the _world
    interim: {id, lat1, lat2, lat0, lon0, scale, min_x, max_y, x0, y0, w, h, lat_box, lon_boxes,
    wrap?}. (min_x, max_y) are the fit in the region's own Albers km, exactly like
    MapProjection's; (x0, y0, w, h) is the region's box in map km. A region with "wrap" crosses
    the antimeridian (the Aleutians run to +172E in the Census rings): its forward calls use
    continuous longitudes west of -180 (+172 -> -188) so the chain projects coherently.
    """

    def __init__(self, d: dict):
        self.d = d
        self.albers = Albers(d["lat1"], d["lat2"], d["lat0"], d["lon0"])

    def routes(self, lon: float, lat: float) -> bool:
        lo, hi = self.d["lat_box"]
        return lo <= lat <= hi and any(a <= lon <= b for a, b in self.d["lon_boxes"])

    def forward(self, lon: float, lat: float) -> tuple[float, float]:
        if self.d.get("wrap") and lon > 0:
            lon -= 360.0
        x, y = self.albers(lon, lat)
        s = self.d["scale"]
        return (x - self.d["min_x"]) * s + self.d["x0"], (self.d["max_y"] - y) * s + self.d["y0"]

    def contains_xy(self, x: float, y: float) -> bool:
        return self.d["x0"] <= x <= self.d["x0"] + self.d["w"] and self.d["y0"] <= y <= self.d["y0"] + self.d["h"]

    def inverse(self, x: float, y: float) -> tuple[float, float]:
        s = self.d["scale"]
        xa = (x - self.d["x0"]) / s + self.d["min_x"]
        ya = self.d["max_y"] - (y - self.d["y0"]) / s
        lon, lat = self.albers.inverse(xa, ya)
        if self.d.get("wrap") and lon < -180.0:
            lon += 360.0
        return lon, lat


@dataclass
class MapProjection:
    """lon/lat → map km (origin top-left, y down).

    With `insets` (a list of inset region dicts, see _InsetRegion), forward calls for points
    inside an inset's lon/lat box route to that inset, and inverse calls for points inside an
    inset's map-km box route back. Every other point uses the CONUS Albers exactly as before,
    so a projection without insets behaves identically to the original class.
    """

    min_x: float
    max_y: float
    margin: float
    insets: list | None = None

    def __post_init__(self):
        self._albers = Albers()
        self._regions = [_InsetRegion(d) for d in self.insets] if self.insets else []
        self._by_id = {r.d["id"]: r for r in self._regions}

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        for r in self._regions:
            if r.routes(lon, lat):
                return r.forward(lon, lat)
        x, y = self._albers(lon, lat)
        return x - self.min_x + self.margin, self.max_y - y + self.margin

    def region_for(self, lon: float, lat: float) -> dict | None:
        """The inset dict routing (lon, lat), or None when the CONUS projection routes it."""
        for r in self._regions:
            if r.routes(lon, lat):
                return r.d
        return None

    def scale_at(self, x: float, y: float) -> float:
        """The drawing scale of the region whose map-km box holds the point (1.0 for CONUS).

        A hex drawn in a region of scale s covers hex_area / s**2 of true ground, so anything
        converting between hexes and true area (the density lens, the conservation check)
        must divide by scale_at(cell centre)**2 for that cell."""
        for r in self._regions:
            if r.contains_xy(x, y):
                return r.d["scale"]
        return 1.0

    def project_in(self, region: dict | None, lon: float, lat: float) -> tuple[float, float]:
        """Project through one chosen region (None = CONUS), ignoring the routing boxes.

        For geometry that per-point routing would tear apart (a river line whose vertices
        straddle an inset boundary): pick the region once, project all of it through that
        one transform.
        """
        if region is None:
            x, y = self._albers(lon, lat)
            return x - self.min_x + self.margin, self.max_y - y + self.margin
        return self._by_id[region["id"]].forward(lon, lat)

    def inverse(self, x: float, y: float) -> tuple[float, float]:
        """map km → (lon, lat)."""
        for r in self._regions:
            if r.contains_xy(x, y):
                return r.inverse(x, y)
        return self._albers.inverse(x + self.min_x - self.margin, self.max_y + self.margin - y)

    def to_dict(self) -> dict:
        d = {"min_x": self.min_x, "max_y": self.max_y, "margin": self.margin}
        if self.insets:
            d["insets"] = self.insets
        return d


def ring_contains(ring: list[tuple[float, float]], x: float, y: float) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


class Shape:
    """A (multi)polygon as a bag of rings; even-odd rule handles holes."""

    def __init__(self, rings: Iterable[list[tuple[float, float]]]):
        self.rings = [r for r in rings if len(r) >= 3]
        xs = [p[0] for r in self.rings for p in r] or [0]
        ys = [p[1] for r in self.rings for p in r] or [0]
        self.bbox = (min(xs), min(ys), max(xs), max(ys))

    def contains(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.bbox
        if x < x0 or x > x1 or y < y0 or y > y1:
            return False
        inside = False
        for r in self.rings:
            if ring_contains(r, x, y):
                inside = not inside
        return inside


class ShapeIndex:
    """Bucket shapes by coarse grid square so point lookups only test a few shapes."""

    def __init__(self, shapes: list[Shape], cell_km: float = 100.0):
        self.shapes = shapes
        self.cell = cell_km
        self.buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
        for k, s in enumerate(shapes):
            x0, y0, x1, y1 = s.bbox
            for gx in range(int(x0 // cell_km), int(x1 // cell_km) + 1):
                for gy in range(int(y0 // cell_km), int(y1 // cell_km) + 1):
                    self.buckets[(gx, gy)].append(k)

    def locate(self, x: float, y: float) -> int:
        for k in self.buckets.get((int(x // self.cell), int(y // self.cell)), ()):
            if self.shapes[k].contains(x, y):
                return k
        return -1


# --- file formats -----------------------------------------------------------

KML_NS = "{http://www.opengis.net/kml/2.2}"


def read_kml_placemarks(fileobj: IO[bytes]) -> Iterator[tuple[dict, list[list[tuple[float, float]]]]]:
    """Yield (properties, rings) for each Placemark in a Census cartographic KML."""
    for _, el in ET.iterparse(fileobj):
        if el.tag != KML_NS + "Placemark":
            continue
        props = {sd.get("name"): (sd.text or "") for sd in el.iter(KML_NS + "SimpleData")}
        rings = []
        for coords in el.iter(KML_NS + "coordinates"):
            pts = []
            for tok in (coords.text or "").split():
                lon, lat = tok.split(",")[:2]
                pts.append((round(float(lon), 5), round(float(lat), 5)))
            rings.append(pts)
        yield props, rings
        el.clear()


def geojson_rings(geom: dict) -> list[list[tuple[float, float]]]:
    t, c = geom["type"], geom["coordinates"]
    polys = [c] if t == "Polygon" else c if t == "MultiPolygon" else []
    return [[(round(x, 5), round(y, 5)) for x, y, *_ in ring] for poly in polys for ring in poly]


def geojson_lines(geom: dict) -> list[list[tuple[float, float]]]:
    t, c = geom["type"], geom["coordinates"]
    lines = [c] if t == "LineString" else c if t == "MultiLineString" else []
    return [[(round(x, 5), round(y, 5)) for x, y, *_ in line] for line in lines]


def load_geojson(path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["features"]


def bbox_intersects(points: Iterable[tuple[float, float]], bbox: tuple[float, float, float, float]) -> bool:
    x0, y0, x1, y1 = bbox
    return any(x0 <= x <= x1 and y0 <= y <= y1 for x, y in points)
