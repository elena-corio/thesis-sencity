"""A local copy of OpenStreetMap for one city, so a new area or route does not wait for the public Overpass server.

  python -m tool.osm_local              # downloads what is missing into runs/osm/vienna/ (free, resumes)
  python -m tool.osm_local --limit 16   # the 16 tiles nearest Stephansplatz: the inner districts (on Render, ~15 min)
  python -m tool.osm_local --limit 2    # only two tiles, to try it
  python -m tool.osm_local --refresh    # downloads every tile again
  python -m tool.osm_local --pack       # packs runs/osm/vienna/ into backend/tool/data/osm_vienna.zip (committed)

The city is cut into square tiles, each the raw Overpass answer for walkable ways, parks, squares and buildings. A
request reads the tiles it touches: from the packed copy (osm_local.pack, one zip in the repo, so Render has it without
a download, cut finer so a request holds less in memory), else from the download folder (osm_local.dir). The pack keeps only what tool.osm.parse and parse_buildings
read: the tags in `kept_tags`, and node ids on streets, parks and squares. Coordinates stay as Overpass gives them
(rounding them moved some segments). Repack after changing the OSM tag lists in config/tool.yaml. Street segments are
still cut per circle, from the same data and by the same code as before. If a tile is missing, or the request is outside the city, the caller asks Overpass as usual. Only OpenStreetMap
data is stored: no photos, nothing about the person.
"""
import argparse
import ctypes
import gc
import json
import math
import os
import sys
import threading
import time
import zipfile
from pathlib import Path

import requests

from .config import REPO_ROOT, load_config
from .osm import _post

M_PER_DEG_LAT = 111_320


def _indexes(low: float, high: float, origin: float, size: float, count: int) -> range:
    first = max(0, math.floor((low - origin) / size))
    return range(first, min(count - 1, math.floor((high - origin) / size)) + 1)


def _grid(local: dict) -> tuple[int, int]:
    west, south, east, north = local["bbox"]
    return math.ceil(round((east - west) / local["tile_deg"], 9)), math.ceil(round((north - south) / local["tile_deg"], 9))


def tiles_for(box: tuple, local: dict) -> list[tuple[int, int]] | None:
    """The (column, row) of every tile a (west, south, east, north) box touches, or None if it leaves the city."""
    west0, south0, east0, north0 = local["bbox"]
    west, south, east, north = box
    if west < west0 or south < south0 or east > east0 or north > north0:
        return None
    cols, rows = _grid(local)
    size = local["tile_deg"]
    return [(c, r) for c in _indexes(west, east, west0, size, cols) for r in _indexes(south, north, south0, size, rows)]


def tile_path(tile: tuple[int, int], local: dict) -> Path:
    return REPO_ROOT / local["dir"] / tile_name(tile)


def tile_name(tile: tuple[int, int]) -> str:
    return f"{tile[0]}_{tile[1]}.json"


def _bounds(el: dict) -> tuple | None:
    """(west, south, east, north) of an element from Overpass "out geom"."""
    b = el.get("bounds")
    if b:
        return b["minlon"], b["minlat"], b["maxlon"], b["maxlat"]
    points = el.get("geometry") or [g for m in el.get("members", []) for g in m.get("geometry") or []]
    if not points:
        return None
    lons, lats = [p["lon"] for p in points], [p["lat"] for p in points]
    return min(lons), min(lats), max(lons), max(lats)


def _touches(a: tuple, b: tuple) -> bool:
    return a[0] <= b[2] and a[2] >= b[0] and a[1] <= b[3] and a[3] >= b[1]


def _pack_grid(local: dict) -> dict:
    """The pack's own grid: the same box, cut finer (osm_local.pack_tile_deg), so a request reads less."""
    return {**local, "tile_deg": local.get("pack_tile_deg", local["tile_deg"])}


def _tiles_data(box: tuple, local: dict):
    """The parsed tiles for the box: all from the pack if it has them, else all from the download folder; None when
    neither can answer. A generator, so only one tile is in memory at a time."""
    pack = REPO_ROOT / local["pack"] if local.get("pack") else None
    if pack and pack.exists():
        tiles = tiles_for(box, _pack_grid(local))
        try:
            with zipfile.ZipFile(pack) as z:
                names = set(z.namelist())
                if tiles and all(tile_name(t) in names for t in tiles):
                    for t in tiles:
                        yield json.loads(z.read(tile_name(t)))
                    return
        except (OSError, ValueError, zipfile.BadZipFile):
            pass
    tiles = tiles_for(box, local)
    if not tiles or not all(tile_path(t, local).exists() for t in tiles):
        yield None
        return
    for t in tiles:
        yield json.loads(tile_path(t, local).read_text(encoding="utf-8"))


# Render's server has 512 MB (2026-11-29: it ran out with several areas at once). One read at a time, and the memory a
# read used goes back to the system afterwards, so requests at the same moment do not add up.
_one_read = threading.Lock()


def release_memory() -> None:
    """Hand freed memory back to the system (glibc keeps it otherwise); nothing on Windows or macOS."""
    gc.collect()
    if sys.platform.startswith("linux"):
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):
            pass


def _read(box: tuple, cfg: dict, keep=None) -> dict | None:
    """The elements near the box, once each, in Overpass's shape; None when the local copy cannot answer."""
    local = cfg.get("osm_local")
    if not local:
        return None
    with _one_read:
        try:
            return _read_tiles(box, local, keep)
        finally:
            release_memory()


def _read_tiles(box: tuple, local: dict, keep) -> dict | None:
    found = {}
    try:
        for data in _tiles_data(box, local):
            if data is None:
                return None
            for el in data["elements"]:
                key = (el["type"], el["id"])
                if key in found or (keep and not keep(el)):
                    continue
                bounds = _bounds(el)
                if bounds and _touches(bounds, box):
                    found[key] = el
            del data
    except (OSError, ValueError):
        return None
    return {"elements": list(found.values())}


def around(lat: float, lon: float, radius_m: float, cfg: dict) -> dict | None:
    """Everything for a circle (fetch_overpass with buildings). A little more than the circle is fine: it is clipped."""
    margin = radius_m + max(30, cfg["osm"]["buildings_margin_m"])
    dlat = margin / M_PER_DEG_LAT
    dlon = dlat / math.cos(math.radians(lat))
    return _read((lon - dlon, lat - dlat, lon + dlon, lat + dlat), cfg)


def _ring_box(ring_lonlat: list) -> tuple:
    lons, lats = [p[0] for p in ring_lonlat], [p[1] for p in ring_lonlat]
    return min(lons), min(lats), max(lons), max(lats)


def ways_in(ring_lonlat: list, cfg: dict) -> dict | None:
    """Walkable ways for a polygon (fetch_ways_in)."""
    return _read(_ring_box(ring_lonlat), cfg, lambda el: "highway" in el.get("tags", {}))


def buildings_in(ring_lonlat: list, cfg: dict) -> dict | None:
    """Building footprints for a polygon (fetch_buildings_in)."""
    return _read(_ring_box(ring_lonlat), cfg, lambda el: "building" in el.get("tags", {}))


def tile_query(tile: tuple[int, int], cfg: dict) -> str:
    local, osm = cfg["osm_local"], cfg["osm"]
    west0, south0, _east, _north = local["bbox"]
    size = local["tile_deg"]
    bbox = f"{south0 + tile[1] * size:.5f},{west0 + tile[0] * size:.5f},{south0 + (tile[1] + 1) * size:.5f},{west0 + (tile[0] + 1) * size:.5f}"
    hw = "|".join(osm["walkable_highways"])
    areas = " ".join(f'way["{k}"="{v}"]({bbox}); relation["{k}"="{v}"]({bbox});' for k, values in osm["area_tags"].items() for v in values)
    return f"""
[out:json][timeout:{local['timeout_s']}];
(
  way["highway"~"^({hw})$"]({bbox});
  {areas}
  way["building"]({bbox}); relation["building"]({bbox});
);
out geom;
"""


def by_distance(local: dict) -> list[tuple[int, int]]:
    """Every tile, nearest osm_local.centre first (metres between the tile's middle and the centre); without a centre,
    the box's middle."""
    west, south, east, north = local["bbox"]
    size = local["tile_deg"]
    clon, clat = local.get("centre") or ((west + east) / 2, (south + north) / 2)
    cols, rows = _grid(local)

    def metres(t):
        lon, lat = west + (t[0] + 0.5) * size, south + (t[1] + 0.5) * size
        return math.hypot((lon - clon) * M_PER_DEG_LAT * math.cos(math.radians(clat)), (lat - clat) * M_PER_DEG_LAT)
    return sorted(((c, r) for c in range(cols) for r in range(rows)), key=metres)


def download(cfg: dict, limit: int | None = None, refresh: bool = False) -> int:
    """Fetch the tiles still missing, gently, one at a time. Returns how many failed."""
    local = cfg["osm_local"]
    cols, rows = _grid(local)
    # Nearest the centre first, so a partial download is usable early; with --limit, the limit counts from the centre
    # (tiles already there count too), so --limit 16 always means "the 16 nearest", whatever was fetched before.
    ordered = by_distance(local)[:limit] if limit else by_distance(local)
    todo = [t for t in ordered if refresh or not tile_path(t, local).exists()]
    print(f"{cols * rows} tiles in all, {len(ordered)} wanted, {len(todo)} to fetch", flush=True)
    server = {"overpass_url": cfg["osm"]["overpass_url"], "timeout_s": local["timeout_s"]}
    failed = 0
    for i, tile in enumerate(todo, 1):
        started = time.perf_counter()
        try:
            data = _post(tile_query(tile, cfg), server)
        except (requests.RequestException, ValueError) as e:
            failed += 1
            print(f"{i}/{len(todo)} tile {tile}: failed ({type(e).__name__}), run the script again to retry", flush=True)
            time.sleep(local["pause_s"] * 5)
            continue
        path = tile_path(tile, local)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"elements": data["elements"]}, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, path)
        print(f"{i}/{len(todo)} tile {tile}: {len(data['elements'])} elements, {time.perf_counter() - started:.0f} s", flush=True)
        time.sleep(local["pause_s"])
    return failed


def kept_tags(cfg: dict) -> set[str]:
    """The tag keys tool.osm.parse and parse_buildings read; the pack drops every other tag."""
    osm = cfg["osm"]
    return {"highway", "area", "name", "building"} | set(osm.get("exclude_tags", {})) | set(osm["area_tags"])


def slim(el: dict, keep: set[str]) -> dict:
    """An element with only what the app reads. Node ids stay where parse needs them (streets, parks, squares), not on
    plain buildings. Coordinates are kept exactly: rounding them to 6 decimals changed some segments."""
    tags = {k: v for k, v in el.get("tags", {}).items() if k in keep}
    out = {"type": el["type"], "id": el["id"], "tags": tags}
    if "bounds" in el:
        out["bounds"] = el["bounds"]
    if "geometry" in el:
        out["geometry"] = el["geometry"]
        if "nodes" in el and set(tags) - {"building", "name"}:
            out["nodes"] = el["nodes"]
    if "members" in el:
        out["members"] = [{"type": "way", "role": m.get("role", ""), "geometry": m.get("geometry") or []}
                          for m in el["members"] if m.get("type") == "way"]
    return out


def _tile_box(tile: tuple[int, int], local: dict) -> tuple:
    west, south, _e, _n = local["bbox"]
    size = local["tile_deg"]
    return west + tile[0] * size, south + tile[1] * size, west + (tile[0] + 1) * size, south + (tile[1] + 1) * size


def pack(cfg: dict) -> int:
    """Every downloaded tile, slimmed and cut into the pack's finer grid (osm_local.pack_tile_deg), into one zip at
    osm_local.pack. Each small tile holds the elements of its download tile that reach into it, so an element can be
    in several. Returns how many small tiles it holds."""
    local = cfg["osm_local"]
    fine = _pack_grid(local)
    keep = kept_tags(cfg)
    target = REPO_ROOT / local["pack"]
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    raw = [t for t in by_distance(local) if tile_path(t, local).exists()]
    written = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for tile in raw:
            elements = [slim(e, keep) for e in json.loads(tile_path(tile, local).read_text(encoding="utf-8"))["elements"]]
            west, south, east, north = _tile_box(tile, local)
            w0, s0, e0, n0 = local["bbox"]
            eps = 1e-9  # the small tiles strictly inside this download tile, and inside the city's box
            inner = (max(west, w0) + eps, max(south, s0) + eps, min(east, e0) - eps, min(north, n0) - eps)
            for small in tiles_for(inner, fine) or []:
                box = _tile_box(small, fine)
                inside = [e for e in elements if (b := _bounds(e)) and _touches(b, box)]
                z.writestr(tile_name(small), json.dumps({"elements": inside}, separators=(",", ":")))
                written += 1
    os.replace(tmp, target)
    print(f"{len(raw)} downloaded tiles packed into {written} small tiles in {local['pack']}: "
          f"{target.stat().st_size / 1e6:.1f} MB", flush=True)
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description="Download a local copy of OpenStreetMap for the city in config/tool.yaml (osm_local).")
    ap.add_argument("--limit", type=int, default=None, help="only the N tiles nearest osm_local.centre (16: the inner districts)")
    ap.add_argument("--refresh", action="store_true", help="fetch every tile again")
    ap.add_argument("--pack", action="store_true", help="pack the downloaded tiles into osm_local.pack (no download)")
    args = ap.parse_args()
    if args.pack:
        pack(load_config())
        return
    failed = download(load_config(), args.limit, args.refresh)
    print("done" if not failed else f"{failed} tiles failed: run the script again to fetch only those")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
