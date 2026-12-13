# How citybuild builds a city

citybuild is a thin command-line layer (`citybuild/cli.py`) over four engines that run as plain scripts, one process
per job, in the workspace given by `CITYBUILD_WORKSPACE`. All paths and geographic constants come from
`citybuild/engine/world.py`, which reads the workspace's `citybuild.json`.

| Engine | Folder | Runs in | What it does |
|---|---|---|---|
| tile generator | `engine/citynext/` | Python (renders: Blender) | data preparation, facade kit, instance library, lidar roofs, tile generation, review renders, street survey, overview maps |
| OpenBuild | `engine/openbuild/` | Python (previews: Blender) | buildings and monuments from OpenStreetMap's 3D building parts, measured against the lidar survey, styled from Wikidata, packaged as landmarks; generic suspension bridges and lattice towers; CityJSON import |
| street library | `engine/streetlib/` | Blender | procedural vehicles, trees, transit vehicles, signals and street furniture with LODs |
| palms | `engine/palms/` | Blender | procedural Canary Island date palms and Mexican fan palms |

Blender scripts pick their Cycles device and threads through `engine/device.py` (`CITYBUILD_DEVICE`,
`CITYBUILD_THREADS`). Two shared modules sit beside the engines: `engine/lidar_kit.py` (point cloud reading, grids,
roof models, levels, tree crowns, raised structures) and `engine/aerial_kit.py` (roof colours from orthoimagery).

## Stages

1. **fetch** (`citynext/fetch.py`): the city portal's datasets (Socrata, 10,000-row pages), OpenStreetMap through a grid
   of Overpass jobs plus the county boundary and hydrants, USGS 3DEP elevation as 2 km TIFF blocks at 2 m, the image
   service's catalogue and point-query spot heights. Cached with receipts in `downloads/city/`.
2. **prepare** (`citynext/reduce.py elevation|vectors`, `a2_architecture.style_plan`): the 2 m elevation grid
   (`data/elevation-cm.npy`, centimetres over the datum: int16, or int32 when the ground rises more than 327.67 m above
   the datum, as the East Bay hills do; `--only elevation` remakes the grid alone and drops an earlier lidar ground merge,
   so `lidar --ground` runs again); land and domain coverage from the coastline, islands (a point on each, or with
   `domain.coastline_islands` every piece the coastline draws as land: land lies left of an OSM coastline), county
   boundary and bridge corridors; every feature normalised into local metres and partitioned into 500 m tiles with a 100 m halo
   (`data/Tiles/<tile>.json.gz`, layers `roads`, `controls`, `buildings`, `parcels`, `landcover`, `trees`, `furniture`,
   `transit`, `osm_transit`, `stops`, `pois`, `landmarks`; an OSM footprint marked as under the ground, as no building
   or as a gone one is left out, `engine/osm_rules.py` without its layer rule, and so is a configured bridge's own
   structure inside its corridor, which is a model of its own: piers, pylons, tower legs, struts and portals that start
   above the water, and the tower outlines those parts make up); building heights from OSM or the city's lidar survey; the
   style plan that gives every building one of 19 styles and a colour scheme no neighbour within 8 m repeats.
   `--checks` adds the data validation (elevation coverage, tile seams, spot heights, scope points) and the engineering
   audit of unsupported structures.
3. **kit** (`a2_kit.py`, `a3_adaptive.py --kit`, `a3_budget_parts.py`, `palette.py`): the facade kit, 333 parts in
   19 styles with three LODs, then service and secondary parts (piers, light-well windows, fire escapes, roof plant),
   and the material palette. Pure Python glTF writing (`mesh.py`).
4. **assets**, **palms**, **library**, **streetlib**: CC0 textures and a tree from Poly Haven; procedural palms;
   the instance library (`library.py`: procedural benches, bins, hydrants, shelters, signals, street lights, poles,
   conifers; in Blender also the broadleaf tree, palm and shop signs); the detailed street library (107 assets:
   57 trees of 19 species, 14 vehicles, 4 transit vehicles, 6 signal assemblies, 26 furniture pieces). The trees are
   the city's 13 street species and six of the Sierra Nevada for the regional layer (`streetlib/sierra.py`): ponderosa
   and Jeffrey pine (a clear trunk of orange plated bark under an open crown of needle tufts), red and white fir (dense
   spires of flat needle sprays), incense cedar (a flared, fibrous trunk under fans of scale leaves held upright) and
   California black oak, each small, medium and large with LOD0-2. Their far LODs keep needle bursts and sprays.
5. **lidar** (`f6_lidar.py --write-roofs`, `lidar_kit.py`): for each tile, the USGS 3DEP Entwine Point Tiles down to
   octree depth 8 (13 to 19 points per m2 in San Francisco's 2023 survey, about one in Alameda County's 2021 surveys,
   whose octrees span more ground) and four 1 m grids: surface, bare earth, single-return surface and foliage share
   (first returns with more echoes). Grid cells without a return take a neighbour's value, so only cells with returns
   in or within 3 m of them count as surveyed (`lidar_kit.seen`); a footprint mostly outside them is `unsurveyed` and
   gets no measurements, and a tile whose land is mostly outside them carries no tree crowns (the generator plants its
   own). Per footprint the single-return roof cells are fitted with seven roof models, each the lowest of a few planes
   so the generator can cut exact facets: flat, shed, gable (36 axes, seven ridge offsets), gambrel (two pitches a
   side), hip and pyramid (every wall of the footprint's hull rising at one pitch, optionally cut level at a measured
   deck) and mansard (a steep band that must hold 15% of the roof cells); a richer model wins only
   when it is 5 cm and 15% closer. Large flat footprints are split into their measured levels (height histogram peaks
   2.6 m apart, each level's outline polygonised); roofs no model fits keep their smoothed surface (used only with
   `sources.lidar.surface_roofs`). Across the tile: tree crowns (canopy height model outside footprints, foliage or rough,
   local maxima in a window that grows with height, crown radius from the cells each top claims) and raised, level,
   single-return areas no footprint covers. Writes `city/Data/Lidar/<tile>.json.gz` (schema 2), which the generator reads
   and which is part of each tile's cache key. `--heights` (always for configs with `sources.lidar.heights`, cities
   without a height survey) writes each measured building's height into every tile that holds it and makes the style
   plan again (`lidar_heights.py`): the median of the single-return roof cells where they cover 40% of the footprint;
   under foliage the roof cells seen between the leaves, or the prepared height capped by the canopy; otherwise the
   95th percentile of the surface clear of foliage less 1 m, at least 2.5 m (small buildings with too few roof cells for
   a model). The prepared height is kept beside it, so running again starts from it. A config may list several lidar
   collections; each tile reads the ones whose index nodes at the requested depth cover it, then (index nodes are
   hundreds of metres wide, so a collection that covers a tile in its index may have points over half of it) the others
   add points only to the 1 m cells of the tile's land and buildings (lakes and ponds aside) still without a return,
   and after them the collections marked `{"url": ..., "fallback": true}`, read to the depth whose cells match the first
   collection's. Two surveys never mix in one place. Grids an older version cached are read again when they leave more
   than 1% of that land without returns (a city with one collection keeps them); so are OpenBuild's and the bridge
   builder's survey boxes. Raw nodes are cached as fetched. A response that is empty or broken (a point node without
   its LAS header, JSON that does not parse) counts as a failed try and is never cached. A cached node like that, or
   one laspy cannot read, is fetched again. `--ground` then merges the survey's open ground (surface within
   0.3 m of the ground, where the survey has returns) into the elevation grid (`lidar_ground.py`; the service grid is
   kept as `elevation-cm.service.npy`; ground beyond int16's range moves the grid to int32).
6. **aerial** (`aerial.py`, `aerial_kit.py`): one colour per roof from public-domain orthoimagery (USGS NAIP Plus): the
   median of the roof's sunlit, non-foliage pixels, snapped in CIE Lab to one of 12 muted roof swatches. Writes
   `city/Data/Aerial/<tile>.json.gz`; part of the cache key. No image pixel goes into a mesh or texture.
7. **overture** (`overture.py`, before `prepare`): Overture Maps place categories (no names or contacts) and footprints
   from datasets other than OpenStreetMap, read from GeoParquet with DuckDB; `prepare` merges places into the `pois`
   layer (shop signs follow the nearest category) and footprints no mapped footprint covers into `buildings`.
8. **generate** (`a3_batch.py` running `a4_generate.py` and `a3_finish.py` per tile): roads with shared junction
   elevations, lanes, paint, crossings, stairs, retaining walls and kerbs; terrain graded around them; buildings from
   footprints with foundations, entries, garages and kit facades, measured roofs (walls stop at the lowest roof edge and
   rise with the roof at gable ends, shed high sides and hull notches) or measured levels as tiers, roofs in their aerial
   colour (a building stands on the terrain at its front; in cities whose heights the lidar measured, a lot more than
   1 m above that stands on its measured ground with steps down to the street, and one more than 1 m below keeps the
   front's level and stops its walls at the measured top); parks and lawns; mapped trees at their measured height,
   measured crowns nobody mapped (in place of procedural park planting), furniture and parking slots seated on the
   delivered surfaces; cuts for installed landmarks; hidden-face culling, budget-aware secondary detail, entry flights
   laid again where the first did not converge (a recessed entry whose 23-step stair would climb a storey taller than
   4.025 m, with risers over 17.5 cm, becomes a street door in the same place, with steps down where its threshold stands
   above the ground, or the window of the cells beside it where no flight of at most 12 steps reaches the ground; where
   the build baked that part into the building mesh, its box crossing a landmark cut or the tile edge, the swap is made
   in the mesh, whose triangles of the part are found exactly as the build made, clipped and trimmed them), mapped stairs
   too steep for their line laid as switchbacks or closed (a stair a landmark's cut covers is the landmark's; one a cut
   only grazes stays the city's, its faces found trimmed as the cut trimmed them) and seam finishing between neighbouring
   tiles. Each tile is built in a staging folder and published only when complete and
   checksummed.
9. **render** (`a2_render.py`), **survey** (`f6_audit_render.py`), **overview** (`overview.py`): Cycles review images
   of a tile with its neighbours' far meshes (`a2_context.py`), street-level survey views every N metres, and plan-view
   maps. **quality** (`f6_lidar.py` against the generated tile, `quality.py`): every building's generated top against the
   survey's top over the part of its roof clear of foliage (a crown over a roof is not its top; footprints at least half
   under foliage, whose clear cells still catch the canopy's edges, or outside the survey are counted apart, not
   compared), per tile and overall (`reports/quality.md`, `.json`,
   `-map.png`), with the measured roof shapes, tree crowns, unmapped structures and footprints the survey does not see.
10. **openbuild** (`openbuild/candidates.py`, `openbuild.py`, `lidarshape.py`, `wikidata.py`, `preview.py`,
   `validate.py`, `interest.py`): candidates are buildings with two or more mapped `building:part` shapes (with `--notable`
   also single outlines OSM marks with a wikidata, historic or tourism tag; with `--interesting` also single outlines of
   100 m2 or more that are civic, cultural, religious, school, hospital, transport or hotel buildings, 25 m or 7 levels
   tall, heritage or built before 1946, domed, spired or towered, or named on 400 m2 or more; each row records why;
   with `--wide` also documented ones (wikipedia, wikidata, historic or start_date), 15 m or 5 levels tall, named on
   150 m2, commercial, office or retail on 1,000 m2, or 15 m tall in the survey (the tile data's measured height, so
   after `prepare`, and for cities with `sources.lidar.heights` after `lidar`), with ids after all of `--interesting`'s;
   `--wide-level 2` lowers those floors to 12 m or 4 levels, 12 m measured, named on 100 m2 and commercial on 500 m2,
   and `--wide-level 3` to 10 m or 3 levels and 10 m measured, each level's own buildings taking their ids after the
   levels below, so no id a lower level gives changes).
   In every mode a building OSM puts under the ground is left out (`engine/osm_rules.py`: location=underground, indoor
   or underwater, building=underground, or a negative layer with no height or levels, as for stations under a plaza),
   and so is one mapped as gone; `candidates.json` lists them under `left_out`. Each part's top, roof shape and pitch are measured from
   the dense survey (octree depth 10, 0.5 m grids; clean single-return, non-foliage cells at least 1 m from another
   part's wall); a measured top replaces a mapped one that is more than max(2 m, 10%) off when the roof reads as one
   surface; mapped domes keep their shape with a measured rise and profile; a single outline with two or more measured
   levels becomes one part per level. Wikidata gives height, floors, materials and the style family, which picks the
   facade grammar: classical and Beaux-Arts (rustication, pilasters, string courses, hoods, arched ground floor), Gothic
   (lancets between buttresses), Romanesque (round arches, corbel table), Art Deco (piers past the parapet, spandrels,
   fluting on round shafts), modern (ribbon windows). Roofs OSM leaves uncoloured take their aerial colour. Parts tagged
   as roofs on posts (`building=roof`, colonnades, canopies) get columns. The finished model is scored against the survey
   (RMS, median, 90th percentile). A package carries LOD0-2, far and collision meshes, a cut outline and a receipt of
   every input and decision (`openbuild.json`). `--install ID` copies a reviewed package to `landmarks/`, where the next
   `generate --resume` cuts it out of the tiles it touches.
11. **structure** (`openbuild/structures.py`): a suspension bridge from the OSM bridge ways of its name, with the deck
   height, deck width, tower positions and tops, the main cable curve and the anchorages read from the lidar profile
   along the deck (rules for trusses, suspenders and tower legs); a single-tower self-anchored span (fewer than two
   towers on the straight line; the Bay Bridge's curved east span) measured along its mapped carriageways instead: the
   tower as the highest return near any of them, each deck's height at its own way, both cable planes followed from the
   tower to where a fitted parabola meets the decks (rules for the four legs, box girders, cross beams, suspenders and the
   cable loop); `--colour` paints it where Wikidata has no colour; a lattice tower from horizontal lidar slices (leg
   bearings, taper, platform levels; Wikidata height carries the antenna masts). **import-cityjson**
   (`openbuild/cityjson.py`): an open CityJSON model (LOD1-2) as a landmark package, surfaces triangulated in their own
   planes, materials from their semantics.

## Determinism and resuming

Generation is seeded from feature IDs; the same inputs and code give byte-identical meshes. Each tile's manifest stores
a fingerprint of its inputs (source data, local elevation, coverage, style plan, landmark cuts, kit parts, lidar roofs)
and of the code stages that made it; `generate --resume` rebuilds only tiles whose fingerprint changed. The finishing
passes that follow the build (parking, culling, paint, entry flights, secondary detail) keep receipts of their own
outside the fingerprint: when one of them changes, `generate --resume` finishes again only the tiles its receipt no
longer covers, without building them again.

## Optional protected square

A city config can set `world.protected_square_m` (and `world.legacy_terrain`, an existing 5 m height grid) to keep a
hand-made area around the origin untouched: generated geometry is clipped out of it and the terrain blends into its
grid over 40 m. It is off (0) by default.
