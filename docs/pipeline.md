# How citybuild builds a city

citybuild is a thin command-line layer (`citybuild/cli.py`) over four engines that run as plain scripts, one process
per job, in the workspace given by `CITYBUILD_WORKSPACE`. All paths and geographic constants come from
`citybuild/engine/world.py`, which reads the workspace's `citybuild.json`.

| Engine | Folder | Runs in | What it does |
|---|---|---|---|
| tile generator | `engine/citynext/` | Python (renders: Blender) | data preparation, facade kit, instance library, lidar roofs, tile generation, review renders, street survey, overview maps |
| OpenBuild | `engine/openbuild/` | Python (previews: Blender) | buildings and monuments from OpenStreetMap's 3D building parts, packaged as landmarks |
| street library | `engine/streetlib/` | Blender | procedural vehicles, trees, transit vehicles, signals and street furniture with LODs |
| palms | `engine/palms/` | Blender | procedural Canary Island date palms and Mexican fan palms |

Blender scripts pick their Cycles device and threads through `engine/device.py` (`CITYBUILD_DEVICE`,
`CITYBUILD_THREADS`).

## Stages

1. **fetch** (`citynext/fetch.py`): the city portal's datasets (Socrata, 10,000-row pages), OpenStreetMap through a grid
   of Overpass jobs plus the county boundary and hydrants, USGS 3DEP elevation as 2 km TIFF blocks at 2 m, the image
   service's catalogue and point-query spot heights. Cached with receipts in `downloads/city/`.
2. **prepare** (`citynext/reduce.py elevation|vectors`, `a2_architecture.style_plan`): the 2 m elevation grid
   (`data/elevation-cm.npy`); land and domain coverage from the coastline, islands, county boundary and bridge
   corridors; every feature normalised into local metres and partitioned into 500 m tiles with a 100 m halo
   (`data/Tiles/<tile>.json.gz`, layers `roads`, `controls`, `buildings`, `parcels`, `landcover`, `trees`, `furniture`,
   `transit`, `osm_transit`, `stops`, `pois`, `landmarks`); building heights from OSM or the city's lidar survey; the
   style plan that gives every building one of 19 styles and a colour scheme no neighbour within 8 m repeats.
   `--checks` adds the data validation (elevation coverage, tile seams, spot heights, scope points) and the engineering
   audit of unsupported structures.
3. **kit** (`a2_kit.py`, `a3_adaptive.py --kit`, `a3_budget_parts.py`, `palette.py`): the facade kit, 333 parts in
   19 styles with three LODs, then service and secondary parts (piers, light-well windows, fire escapes, roof plant),
   and the material palette. Pure Python glTF writing (`mesh.py`).
4. **assets**, **palms**, **library**, **streetlib**: CC0 textures and a tree from Poly Haven; procedural palms;
   the instance library (`library.py`: procedural benches, bins, hydrants, shelters, signals, street lights, poles,
   conifers; in Blender also the broadleaf tree, palm and shop signs); the detailed street library (89 assets:
   39 trees of 13 species, 14 vehicles, 4 transit vehicles, 6 signal assemblies, 26 furniture pieces).
5. **lidar** (`f6_lidar.py --write-roofs`): for each tile, the USGS 3DEP Entwine Point Tiles down to octree depth 8
   (about 4 points per m2), a 1 m surface and ground grid, and per footprint a two-plane ridge fitted over 36 axes
   against a single plane. Writes `city/Data/Lidar/<tile>.json.gz` (eave, ridge, axis, pitch, flat or gable), which the
   generator reads and which is part of each tile's cache key.
6. **generate** (`a3_batch.py` running `a4_generate.py` and `a3_finish.py` per tile): roads with shared junction
   elevations, lanes, paint, crossings, stairs, retaining walls and kerbs; terrain graded around them; buildings from
   footprints with foundations, entries, garages and kit facades; parks and lawns; trees, furniture and parking slots
   seated on the delivered surfaces; cuts for installed landmarks; hidden-face culling, budget-aware secondary detail and
   seam finishing between neighbouring tiles. Each tile is built in a staging folder and published only when complete
   and checksummed.
7. **render** (`a2_render.py`), **survey** (`f6_audit_render.py`), **overview** (`overview.py`): Cycles review images
   of a tile with its neighbours' far meshes (`a2_context.py`), street-level survey views every N metres, and plan-view
   maps.
8. **openbuild** (`openbuild/candidates.py`, `openbuild.py`, `preview.py`, `validate.py`): candidates are buildings with
   two or more mapped `building:part` shapes; a package carries LOD0-2, far and collision meshes, a cut outline and a
   receipt of every input and decision (`openbuild.json`). `--install ID` copies a reviewed package to `landmarks/`, where
   the next `generate --resume` cuts it out of the tiles it touches.

## Determinism and resuming

Generation is seeded from feature IDs; the same inputs and code give byte-identical meshes. Each tile's manifest stores
a fingerprint of its inputs (source data, local elevation, coverage, style plan, landmark cuts, kit parts, lidar roofs)
and of the code stages that made it; `generate --resume` rebuilds only tiles whose fingerprint changed.

## Optional protected square

A city config can set `world.protected_square_m` (and `world.legacy_terrain`, an existing 5 m height grid) to keep a
hand-made area around the origin untouched: generated geometry is clipped out of it and the terrain blends into its
grid over 40 m. It is off (0) by default.
