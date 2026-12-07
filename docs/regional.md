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
  meet, smooth normals, and ground cover materials from LANDFIRE 2024 existing vegetation cover;
- water from NHDPlus HR (lakes flat at their surface, river areas and streams on the terrain, glaciers as snow);
- roads, tracks and trails from OpenStreetMap as draped ribbons;
- tree instances from LANDFIRE tree cover and height (or from the lidar canopy with `--trees lidar`);
- GNIS names with elevations;
- a manifest with every input's receipt and the frame's east-west stretch at the chunk.

The Yosemite Valley test (8 chunks, El Capitan to Half Dome): 79,000 to 123,000 terrain triangles a chunk at LOD0,
8,000 to 12,000 at LOD2, about 60,000 trees and 3 to 5 MB a chunk; the build takes about 2 seconds a chunk once its
downloads are cached, the downloads a few minutes (USGS services retry often).

Not built yet: OpenStreetMap extracts (chunks still query Overpass), towns at full detail (city configs for each), the
landform packages, NLCD (LANDFIRE covers ground cover for now), and park and forest boundaries.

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
| Ground cover | per terrain triangle material | LANDFIRE existing vegetation type (30 m), NLCD land cover (30 m), NAIP colour (one per material per chunk) | 30 m | in the terrain |
| Water | polygons with a surface height | USGS NHDPlus HR waterbodies, areas and flowlines | 1:24,000 | under 100 MB |
| Trees | instance lists (position, height, crown, class) | 3DEP lidar canopy height where flown (most of the Sierra in 2022), else LANDFIRE height and cover sampled on a Poisson disc | one per crown | about 2-4 GB at 8 bytes a tree |
| Roads and trails | ribbons on the terrain | OpenStreetMap (a Geofabrik extract, not Overpass), USFS roads and trails, NPS trails | as mapped | under 1 GB |
| Towns | ordinary 500 m city tiles | the city pipeline: OSM, Overture, Microsoft footprints, lidar heights and roofs | city detail | about 0.5 GB per 100 tiles |
| Landforms | landmark packages | 3DEP lidar at full density (1 m DEM or the point cloud) for named features | 0.5-1 m | 20-100 MB each |
| Names and boundaries | labels, park and forest outlines | USGS GNIS, NPS and USFS boundaries | as published | small |

Budget for the game's PC (about 50 GB free): terrain LOD0 only near towns and routes, LOD1-2 elsewhere; trees as
instances of a small library (the street library's conifers and broadleaves, more Sierra species later), never as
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
   pipeline already reads, so big areas do not depend on public Overpass servers.
2. Terrain chunks: 3DEP DEM per 4 km chunk, quadric-error simplification to a vertical error, skirts between LODs,
   ground-cover materials from LANDFIRE and NLCD.
3. Water from NHDPlus HR with surface heights from the DEM.
4. Tree instance lists from lidar canopy (the city `trees` function per chunk) and from LANDFIRE where no lidar.
5. Roads and trails draped on the terrain.
6. Town configs, starting with Yosemite Valley and South Lake Tahoe.
7. Landform packages for Half Dome and El Capitan.
