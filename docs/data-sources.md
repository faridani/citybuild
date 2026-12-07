# Data sources

citybuild reads only open data. Each workspace downloads its own copy into `downloads/`, with a receipt beside every
file (URL, request, time, SHA-256, size, ETag); a changed response is an error, never a silent replacement. Use the
`CITY_SNAPSHOT` environment variable to start a new, separate snapshot.

`citybuild sources` prints this list. The San Francisco config (`citybuild/cities/san-francisco.json`) holds the exact
dataset identifiers, columns and query parameters.

| Source | Licence | Used for | Cities |
|---|---|---|---|
| [OpenStreetMap (Overpass API)](https://www.openstreetmap.org/) | ODbL 1.0; attribution: (c) OpenStreetMap contributors | streets and their lanes, widths, surfaces and signals; buildings and building:part (3D massing for OpenBuild); parks, landuse, water, coastline; trees, street furniture, transit routes; the county boundary | * |
| [USGS 3DEP elevation (3DEPElevation ImageServer)](https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer) | Public domain (US Government work) | the 2 m terrain grid under every road, building and park | * |
| [USGS Elevation Point Query Service](https://epqs.nationalmap.gov/v1/json) | Public domain (US Government work) | spot heights that the data validation compares with the grid | * |
| [USGS 3DEP lidar point cloud, CA_SanFrancisco_1_B23 (Entwine Point Tiles on AWS)](https://s3-us-west-2.amazonaws.com/usgs-lidar-public/CA_SanFrancisco_1_B23/) | Public domain (US Government work) | measured roofs (flat, shed, gable, gambrel, hip, pyramid, mansard, or the measured surface), the levels of stepped buildings, tree crowns, unmapped raised structures, the open-ground terrain option and the quality report (citybuild lidar, quality); landmark heights, roof shapes, dome profiles and fit scores, suspension bridge and lattice tower dimensions (citybuild openbuild, structure) | san-francisco |
| [DataSF: Building Footprints (ynuv-fyni)](https://data.sfgov.org/d/ynuv-fyni) | PDDL 1.0 | footprints with the city's 2010 lidar median and maximum roof heights and ground elevation | san-francisco |
| [DataSF: Assessor Historical Secured Property Tax Rolls (wv5m-vpq2), latest closed roll](https://data.sfgov.org/d/wv5m-vpq2) | PDDL 1.0 | year built, storeys and use per parcel (building characteristics only; no owner, sale or value fields are requested), which choose a building's architectural style | san-francisco |
| [DataSF: Land Use 2023 (fdfd-xptc)](https://data.sfgov.org/d/fdfd-xptc) | PDDL 1.0 | residential, retail and industrial use per parcel: shop fronts and facade style | san-francisco |
| [DataSF: Street Tree List (tkzw-k3nq)](https://data.sfgov.org/d/tkzw-k3nq) | PDDL 1.0 | street trees with species and trunk size | san-francisco |
| [DataSF: Muni routes (9exe-acju) and stops (i28k-bkz6)](https://data.sfgov.org/d/9exe-acju) | PDDL 1.0 | transit lines, stops and shelters | san-francisco |
| [Poly Haven (surface textures asphalt_02, white_stucco_02, leafy_grass, grass_ground; model tree_small_02)](https://polyhaven.com) | CC0 1.0 | render surface detail and one broadleaf instance tree (citybuild assets) | * |
| [Overture Maps Foundation (places, buildings) via GeoParquet on its public bucket](https://overturemaps.org/) | places CDLA Permissive 2.0; buildings ODbL 1.0 | place categories (never names, brands or contacts) that choose shop signs; footprints from datasets other than OpenStreetMap where no mapped footprint covers them (citybuild overture, then prepare) | * |
| [Microsoft Global ML Building Footprints](https://github.com/microsoft/GlobalMLBuildingFootprints) | ODbL 1.0 | footprints where OpenStreetMap is sparse, read through Overture Maps buildings (dataset "Microsoft ML Buildings") | * |
| [Wikidata](https://www.wikidata.org/) | CC0 1.0 | facts about landmarks through their OSM wikidata tag: height, floors, architectural style (facade grammar), inception, materials, colour, what it is (citybuild openbuild, structure); facts only, never images or text | * |
| [USGS The National Map: NAIP Plus orthoimagery (USGSNAIPPlus ImageServer)](https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPPlus/ImageServer) | Public domain (USGS / USDA NAIP) | one colour per roof: the median of its sunlit, non-foliage pixels, snapped to a muted swatch (citybuild aerial; OpenBuild roof colours); no image pixel goes into a mesh or texture | * |
| [Open 3D city models (CityJSON, LOD1-LOD2)](https://www.cityjson.org/datasets/) | per dataset (record it with --licence) | surveyed building models imported as landmark packages where a city publishes them openly (citybuild import-cityjson) | any city that publishes one |

## Notes

- **Lidar.** `citybuild lidar` measures every footprint's roof (flat, shed, gable, gambrel, hip, pyramid, mansard; a
  smoothed measured surface when `sources.lidar.surface_roofs` is on), the levels of stepped buildings, tree crowns and
  raised structures no footprint covers (added as buildings only with `sources.lidar.add_unmapped`); `--ground` merges
  the survey's open ground into the elevation grid. `citybuild quality` compares generated tiles with the survey.
- **Aerial colours.** `citybuild aerial` takes one colour per roof from public-domain orthoimagery (sunlit,
  non-foliage pixels, median, snapped to a muted swatch). No image pixel is stored in a mesh or texture.
- **Overture.** Only place categories (never names, brands, phones or websites) and footprints from datasets other
  than OpenStreetMap are kept; `sources.overture.exclude_datasets` drops any dataset a project may not use.
- **Wikidata.** Facts only (height, floors, style, inception, materials, colour, instance of), through the OSM
  `wikidata` tag of a landmark.
- **Requests.** Every request identifies a generic client (`citybuild/0.1`), waits at least 1.15 s after the previous
  one to the same host, retries with bounded back-off and writes atomically. Overpass jobs are split into a grid
  (4 x 4 by default) so no single query monopolises a public server.
- **Assessor roll.** Only the latest closed roll and only building characteristics are requested (year built, storeys,
  use, area, neighbourhood): no owner, sale or value fields.
- **Heights.** A building's height comes from an explicit OpenStreetMap `height` when one exists, else the city's
  2010 lidar median for its footprint, else storeys, else a labelled default; every building records its
  `height_source`. `citybuild lidar` adds measured roofs (eave, ridge, axis, flat or gable) from the USGS 3DEP point
  cloud.
- **Attribution.** Anything derived from OpenStreetMap, including renders and meshes, is a produced work under the
  ODbL and must carry "© OpenStreetMap contributors".
- **Not used.** No proprietary map imagery or 3D data (Google, Apple, Bing and similar) and no photographs go into any
  mesh or texture.
