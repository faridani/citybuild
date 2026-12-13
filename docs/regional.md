# Regional mode: open country from Lake Tahoe to Yosemite (design)

citybuild's tile pipeline builds cities on 500 m tiles: every road, kerb, building and street tree in detail. Open
country is too large for that (Lake Tahoe to Yosemite is about 75,000 km², 300,000 tiles of 500 m) and needs different
things: terrain to the horizon, lakes and rivers, forests by the million, roads and trails, towns at full detail and
named landforms (Half Dome, El Capitan) at survey resolution. This is the plan for that mode and what is built of it.

## Built so far

`citybuild region` (config `cities/tahoe-yosemite.json`) builds 4 km chunks:

```bash
citybuild init yosemite --city tahoe-yosemite --around 37.7383,-119.5856,6000
citybuild -w yosemite region --chunks rep060_nm002,rep061_nm001     # or --around LAT,LON,RADIUS, or every chunk of the bounds
citybuild -w yosemite region-render --chunks rep060_nm002,rep061_nm001
```

Each chunk (`region/<chunk>/`) holds:
- terrain at three levels of detail from the 3DEP DEM (513 x 513 samples, 7.8 m) as an adaptive triangulation keeping
  every point more than 1.5 / 5 / 15 m off the next coarser grid, with shared edge points and a 4 m skirt so chunks
  meet, and smooth normals; every triangle wound to face its normals, so engines that cull back faces show it;
- one ground material with an embedded colour texture (512, 256 and 128 texels for the three LODs, 7.8 m a texel at
  LOD0): LANDFIRE 2024 cover shares per 30 m cell (rock, duff, forest floor, shrub, grass, snow, developed, water bed;
  the uncovered share of a vegetated cell is bare duff; developed cells are a share of lawn and trees with the rest a
  muted grey, as towns look from above at 30 m: low intensity 35% lawn and 30% trees, road corridors 35% and 25%, high
  intensity 10% lawn), blurred across cells, then bare granite where the slope passes
  34-52°, darker hollows and lighter ridges from the DEM's curvature, greener grass with height, and value noise in
  world coordinates. The DEM is fetched 12 samples and LANDFIRE 120 m beyond the chunk, so slope, curvature, blur and
  noise all meet the neighbour's without a seam. LOD1 and LOD2 add the forest canopy's colour by tree cover, for the
  distances where tree instances are not drawn;
- water from NHDPlus HR: lakes flat at the DEM's own height inside them (3DEP is hydro-flattened; the shore itself
  reads the bank, which had put Lake Tahoe 0.9 m high), river areas and streams on the terrain, glaciers as snow. The
  flattened DEM ends a lake in a bank metres above the water: within 20 m of a lake, banks up to 6 m shelve down to it
  (cliffs from 10 m stay), and gentle open ground within 12 m of a lake is beach sand, fading out 10 m under the water;
  roads, streams and trees stand on the terrain mesh as drawn (its LOD0 triangles), not on the finer DEM;
- tidal water: in the Bay and the Delta the DEM holds the channels' beds (the Carquinez Strait reads 37 m deep), so
  - the sea, bays and estuaries (NHD's SeaOcean and BayInlet areas, Estuary waterbodies) are flat at sea level, 0 m,
    where the city tiles draw the ocean; the bed under them stays under the surface and their shores shelve as a
    lake's do;
  - rivers never stand below sea level: a river on a bed below it is at sea level, and one on higher ground keeps its
    height;
  - canals and ditches keep the ground's height (the Delta's islands are drained below sea level);
- roads, tracks and trails from OpenStreetMap as draped ribbons. The DEM has no bridges and holds the channel's bed,
  so a draped Carquinez Bridge lay on the floor of the strait. So bridges stand on a straight grade between the ground
  at the whole bridge's two ends (its abutments), at least 1 m over the ground under them and 2 m over sea level:
  - OpenStreetMap often maps one bridge as several ways, and a chunk sees only the pieces near it. The extract pass
    (`osm_extract.py`) reads bridge ways within 10 km of the chunks. It joins those of the same road end to end (the
    same highway class, and the same ref where both have one; a ramp leaving a bridge is a bridge of its own). Each
    piece carries `bridge_chain`: its whole bridge's ends, and how much of the bridge lies beyond the piece's nodes.
  - Each end's ground is one DEM sample snapped to the 7.8 m grid, so the chunks a bridge crosses grade it alike.
  - Piers (`man_made=pier`) stand the same way, so their far ends keep 2 m over the sea.

  ![A section along the Carquinez Bridge](images/region-carquinez-bridge-section.png)

- tree instances from LANDFIRE tree cover and height (or from the lidar canopy with `--trees lidar`);
- GNIS names, with the DEM's elevation at the point (the GNIS text files no longer carry one);
- a manifest with every input's receipt and the frame's east-west stretch at the chunk.

LANDFIRE and 3DEP are fetched with `adjustAspectRatio=false`: by default the ArcGIS image services widen the latitude
span until degree pixels are square (26% more than asked here), which squeezed cover and trees north-south.

The Yosemite Valley test (8 chunks, El Capitan to Half Dome): 45,000 to 123,000 terrain triangles a chunk at LOD0,
2,300 to 11,500 at LOD2, 56,000 to 88,000 trees and 2.3 to 4.9 MB a chunk (26 MB for the eight); the build takes 4 to
10 seconds a chunk once its downloads are cached, the downloads a few minutes (USGS services reset connections often
and are retried).

`citybuild region-render` renders an aerial and every view in `region.views` whose camera and target both lie on the
chunks given (`from` and `to` as latitude, longitude and metres above sea level, or `above_ground_m` for the camera; a
camera is never put below the terrain; `overlook: true` for a camera over open ground).

The Tahoe-Yosemite config has these views, each checked for a clear line over the DEM:
- **Yosemite:** Tunnel View, Glacier Point, and El Capitan across the valley from the tip of Taft Point.
- **Tahoe:**
  - Emerald Bay from Inspiration Point;
  - Tahoe City from the slope above it (west-north-west of the town), the camera 12 m up;
  - South Lake Tahoe from Heavenly's open slopes above Ski Run Boulevard, towards Mount Tallac;
  - Heavenly's ridge above Stateline.

All are overlooks. Their cameras stand at OpenStreetMap viewpoints, or where 3DEP's heights and the trees drawn leave
the eye 30 m or more over the ground ahead and the lines to the town, the lake or the face open. The trees drawn are
street-library models scaled to each tree's height (below), wider in the crown than LANDFIRE's; a camera on a forested
slope sees over them only from some metres up (Tahoe City's is 12 m up). A camera at a cliff's lip is checked for ground beside it that rises into the frame: at 7.8 m a
rock a few tens of metres away renders as a flat wall. A render of Tahoe's chunks leaves Yosemite's views out and says so; with no view on the
chunks it renders two aerials. `renders/region/render.json` lists the views rendered and left out (and why), the trees
drawn and any not drawn. Trees are street-library models: when the workspace has no street library
(`paths.street-library` in `citybuild.json`) or it lacks the tree models, the command warns before and after the render,
and the renders have no trees.

Each tree's species comes from its ground elevation and its class (`regional/species.py`), mixed by its position so a
tree keeps its species from render to render. The shares follow the Sierra's west-slope forest belts:

| Elevation | Conifers | Broadleaves |
|---|---|---|
| up to 900 m | ponderosa pine 52%, incense cedar 30%, white fir 10%, Jeffrey pine 8% | live oak 60%, black oak 40% |
| 1,500 m | ponderosa 36%, cedar 25%, white fir 24%, Jeffrey 15% | black oak |
| 2,000 m | white fir 35%, Jeffrey 30%, red fir 15%, ponderosa 10%, cedar 10% | black oak |
| 2,400 m | red fir 55%, Jeffrey 30%, white fir 15% | black oak |
| 2,900 m and up | red fir 55%, Jeffrey 45% (for the open high-elevation pines) | black oak |

Between rows the shares change linearly. The specimen is the size whose nominal height is nearest the tree's (small,
medium or large), and the model is the full LOD0 within 120 m of a ground-level camera, LOD1 within 450 m and the
silhouette beyond. A street library built before these species draws them as the class's coastal model (Monterey pine,
coast live oak); `render.json` counts the trees by model and LOD (`trees_drawn`), by species (`tree_species`) and any
drawn as the coastal model (`species_drawn_as_coastal_model`).

The ground texture is projected from above, so on a cliff one 7.8 m texel runs down tens of metres of wall as a
streak. The renderer replaces it where the shading normal is steeper than 30-50° (a 7.8 m heightfield leans a real
wall back) with granite from 3D noise in world space (large and small patches, faint water stains, a little bump), so
walls read as rock in every direction and chunks still meet; all ground also gets a grain and bump at metre scale,
which the texels lack. An engine should do the same, blending a world-aligned or triplanar rock in by the normal's
slope.

The region layer is the backdrop seen from afar: a 7.8 m ground cannot carry lawns, kerbs and driveways in front of a
camera standing on it, and close-ups belong to full-detail destination tiles (stage 2 below). So its views are
overlooks, with the eye 30 m or more over the ground in front. render.json gives each view's eye height over the
highest ground 60 to 400 m ahead (`eye_over_ground_ahead_m`), and the render prints a note for any under 30 m. An
overlook (`overlook: true`) is a clearing: the renderer leaves out the trees within 20 m of its camera and within 60 m
inside its lens's view, so the view opens over the edge (`trees_cleared_at_cameras` in render.json; the chunk data
keeps them). Other views keep every tree.

What the views show today: the valley's shape, walls, forest and meadows in the right places, under a low sun with
height-dependent haze. The big walls are smooth curtains because a 7.8 m heightfield cannot hold a vertical face (the
landform packages below are the fix). The trees are Sierra species: pines with needle tufts on open crowns, firs as
dense layered spires, incense cedar with flat fans; at silhouette distance their cards carry small needle bursts and
sprays rather than the round clumps of a broadleaf crown.

Roads and trails come from Geofabrik's `norcal` and `nevada` extracts (`sources.osm.extracts`): `citybuild region`
downloads each once into `downloads/osm-extract` (a role a workspace can map to a folder shared with others), reads
them once with pyosmium (`pip install osmium`, or `pip install citybuild[osm-extract]`) and writes every chunk its
highway ways in Overpass's own shape (`downloads/region/osm-local/<chunk>.json`, with a receipt naming the extracts and
their SHA-256), so the chunks read OpenStreetMap locally at any number of workers. A config without extracts still
queries Overpass, one request at a time per machine (`sources.osm.overpass_slots`, default 1), backing off for
minutes when a server is busy: the public servers allow about two requests at a time per address.

The USGS services (3DEP elevation, NHDPlus HR, LANDFIRE) answer 502 or 504 when ten or so requests come at once from
one address, which ten chunk workers do. So:
- **A cap per host:** every citybuild process of a user on a machine shares four requests at a time to each of those
  hosts. Change the cap with `sources.fetch_slots` in the config (`{"host": n}`) or `CITYBUILD_FETCH_SLOTS`
  (`host=n,host=n`). Other hosts are not capped.
- **Retries when a server is busy:** a busy or briefly-down server gets at least 8 tries, whatever the caller allows.
  Busy means a 429 or 5xx, a timeout, or a dropped connection. The waits run from 20 s, doubling to 5 minutes, each
  scaled by a random 0.5 to 1.5 so many workers do not come back together. A `Retry-After` header is honoured. Other
  errors keep the caller's short retries.

Not built yet: towns at full detail (city configs for each), the landform packages, NLCD (LANDFIRE covers ground cover
for now), and park and forest boundaries.

## Areas along roads: the Bay to the Sierra

A trip from the Bay to the Sierra follows roads, so a region can be a set of areas, each the land within a half width
of a road, rather than one rectangle. `cities/bay-to-sierra.json` has four, 10 km either side, in the same frame and on
the same 4 km grid as Tahoe and Yosemite:

| Area | Road | From, through, to | Route | Chunks |
|---|---|---|---|---|
| `i80-carquinez-truckee` | I-80 | the Carquinez Bridge; Vallejo, Fairfield, Vacaville, Davis, Sacramento, Roseville, Auburn, Colfax, Donner Summit; Truckee | 257 km | 426 |
| `us50-sacramento-south-lake-tahoe` | US-50 | West Sacramento; Rancho Cordova, Folsom, Placerville, Pollock Pines, Echo Summit; South Lake Tahoe | 166 km | 209 |
| `ca120-manteca-big-oak-flat` | CA-120 | I-5 at Lathrop; Manteca, Oakdale, Knights Ferry, Chinese Camp, Groveland; Yosemite's Big Oak Flat entrance | 152 km | 238 |
| `delta-antioch-sacramento` | CA-160 | Antioch; the Antioch Bridge, Rio Vista, Isleton, Walnut Grove, Courtland, Hood; Freeport, at Sacramento | 76 km | 112 |

![The four areas and their chunks](images/region-bay-to-sierra.png)

- **An area's chunks** are the 4 km cells whose square meets its road widened by its half width (`region.areas`:
  `name`, `route` as latitude and longitude, `half_width_m`).
- **No two areas share a chunk:** a cell that two areas meet belongs to the one listed first. Near Sacramento the
  US-50 and Delta areas leave I-80's cells to it.
- **One area per run:**
  ```bash
  citybuild init corridors-i80 --city bay-to-sierra
  citybuild -w corridors-i80 region --area i80-carquinez-truckee --list        # the chunks, without building them
  citybuild -w corridors-i80 region --area i80-carquinez-truckee --workers 10 --skip-built ../tahoe/region
  ```
- **Chunks built elsewhere:** `--skip-built DIR...` leaves out the chunks another workspace has built (its region
  folders, which hold a `manifest.json` per chunk). The I-80, US-50 and CA-120 areas reach into Tahoe's and
  Yosemite's.
- **The routes** come from OpenStreetMap: `citybuild region-route` reads the ways with the road's `ref` and class from
  an extract. It takes the shortest path between the two ends and simplifies it to 400 m (each route stays within
  400 m of the mapped road).
  - A divided road's carriageways share no node, and a road sometimes runs on another road's ways. So any node may
    cross to another piece of the road within 150 m, and a piece's dead end may jump 3 km, each at twice the
    distance.
  - Each area records its route's source: the extract's name and SHA-256, the date, and the licence. The routes are
    a derived database of OpenStreetMap, ODbL 1.0.

  ```bash
  citybuild -w corridors-i80 region-route --extract norcal-latest.osm.pbf --ref "I 80" --classes motorway --from 38.0613,-122.2266 --to 39.3277,-120.178
  ```

## Frame

Regional work keeps a city's frame: the same origin and metres per degree, so a region and its cities line up. For
the San Francisco frame (origin 37.7596 N, 122.4269 W; 88,020 m east and 111,000 m north per degree) the flat frame
stretches east-west distances by `cos(37.7596°) / cos(latitude) - 1`: +1.9% at Lake Tahoe (39.1 N), -0.03% at
Yosemite Valley (37.74 N), up to +2.6% at the region's north edge (39.6 N). Every receipt records the frame and the
stretch at the chunk's centre. A later frame change (one origin per region) is possible but would move every package.

## What a region is made of

| Layer | Unit | Source | Resolution | Size (whole region, compressed) |
|---|---|---|---|---|
| Terrain | 4 km chunks (8 x 8 city tiles), three LODs | USGS 3DEP 1/3 arc-second DEM (about 10 m) everywhere, 1 m where the lidar DEM exists | LOD0 simplified to 0.5 m vertical error, LOD2 about 60 m | about 5 GB |
| Ground cover | a colour texture per chunk and LOD | LANDFIRE existing vegetation cover (30 m) mixed with the DEM's slope and curvature; NLCD land cover (30 m) planned | 7.8 m texels at LOD0 | in the terrain |
| Water | polygons with a surface height | USGS NHDPlus HR waterbodies, areas and flowlines | 1:24,000 | under 100 MB |
| Trees | instance lists (position, height, crown, class) | 3DEP lidar canopy height where flown (most of the Sierra in 2022), else LANDFIRE height and cover sampled on a Poisson disc | one per crown | about 2-4 GB at 8 bytes a tree |
| Roads and trails | ribbons on the terrain | OpenStreetMap (a Geofabrik extract, not Overpass), USFS roads and trails, NPS trails | as mapped | under 1 GB |
| Towns | ordinary 500 m city tiles | the city pipeline: OSM, Overture, Microsoft footprints, lidar heights and roofs | city detail | about 0.5 GB per 100 tiles |
| Landforms | landmark packages | 3DEP lidar at full density (1 m DEM or the point cloud) for named features | 0.5-1 m | 20-100 MB each |
| Names and boundaries | labels, park and forest outlines | USGS GNIS, NPS and USFS boundaries | as published | small |

Budget for the game's PC (about 50 GB free): terrain LOD0 only near towns and routes, LOD1-2 elsewhere; trees as
instances of a small library (the street library's Sierra conifers and oaks), never as
geometry; vegetation lists per chunk, loaded by distance.

## Towns at full detail

Truckee, Tahoe City, Kings Beach, South Lake Tahoe, Stateline, Incline Village, Placerville, Sonora, Jamestown,
Groveland, Mariposa, Oakhurst, El Portal, Yosemite Valley (Curry Village, Yosemite Village), Lee Vining: each a city
config like `cities/east-bay.json` (OSM and Overture buildings, lidar heights and roofs, `styles.unknown_year:
osm_tags`), in the same frame and grid, with the regional terrain around it. The lidar collections that cover them are
listed below.

## Landforms

Half Dome, El Capitan, Sentinel Dome, Glacier Point, Cathedral Rocks, Yosemite Falls' cliff, Mount Tallac, Emerald
Bay's headlands: terrain patches from the 1 m lidar DEM (or a point cloud mesh where cliffs overhang: a vertical face
is nearly empty in a 1 m heightfield), packaged like OpenBuild landmarks and cut into the regional terrain.

## Sources

See [data-sources.md](data-sources.md) for the full table with licences. For the Tahoe-Yosemite region:

- **Elevation:** USGS 3DEP elevation image service (1/3 arc-second everywhere; it serves 1 m where the lidar DEM
  exists), public domain.
- **Lidar point clouds (Entwine, AWS):** `CA_SierraNevada_1` to `_14` (2022; 1-6 cover Tahoe and the northern Sierra,
  3, 5, 11, 12 and 13 cover Yosemite, Mariposa and Sonora), `CA_PlacerCo_2012`, `CA_UpperSouthAmerican_Eldorado_2019`,
  `CA_CalaverasTuolumne_2011`; Tahoe's Nevada shore `NV_WestCentralEarthMRI_3_2020` and `_6_2020`. Public domain.
- **Hydrography:** USGS NHDPlus High Resolution (hydro.nationalmap.gov), public domain.
- **Vegetation:** LANDFIRE 2024 existing vegetation type, height and cover (lfps.usgs.gov), public domain; NLCD land
  cover and tree canopy cover (MRLC), public domain.
- **Roads and trails:** OpenStreetMap through Geofabrik's `norcal` and `nevada` extracts (ODbL); USFS roads and
  trails (USFS Enterprise Data Warehouse) and NPS trails, public domain.
- **Names:** USGS GNIS (public domain); OpenStreetMap peaks and places (ODbL); Wikidata facts (CC0).
- **Boundaries:** NPS Land Resources Division boundaries; USFS administrative forest boundaries; both public domain.
- **Buildings in towns:** OpenStreetMap, Overture (Microsoft ML Buildings among its datasets), lidar heights; aerial
  colours from USGS NAIP Plus.

## Order of work

1. An OpenStreetMap extract reader (Geofabrik `.osm.pbf` through pyosmium) writing the snapshot format the city
   pipeline already reads, so big areas do not depend on public Overpass servers. *Built for regional roads and trails
   (`regional/osm_extract.py`); city workspaces still fetch from Overpass, one request at a time per machine.*
2. Terrain chunks: 3DEP DEM per 4 km chunk simplified to a vertical error, skirts, a ground colour texture from
   LANDFIRE (NLCD still to add). *Built (adaptive grid selection rather than quadric-error simplification).*
3. Water from NHDPlus HR with surface heights from the DEM. *Built.*
4. Tree instance lists from lidar canopy (the city `trees` function per chunk) and from LANDFIRE where no lidar. *Built.*
5. Roads and trails draped on the terrain. *Built.*
6. Town configs, starting with Yosemite Valley and South Lake Tahoe. *Not built.*
7. Landform packages for Half Dome and El Capitan. *Not built; the review renders show why they come next.*
8. Sierra tree species in the street library (ponderosa and Jeffrey pine, incense cedar, red and white fir, black oak)
   in place of the coastal pine and oak, chosen per tree by elevation and class. *Built; giant sequoia (a few named
   groves) not built.*
