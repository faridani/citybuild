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
| [USGS 3DEP lidar point clouds (Entwine Point Tiles on AWS): CA_SanFrancisco_1_B23; CA_AlamedaCo_1/2/3_2021; fallbacks for the East Bay: USGS_LPC_CA_NoCAL_Wildfires_B5b_2018, ARRA-CA_SanFranCoast_2010; Marin: USGS_LPC_CA_NoCal_Wildfires_B5b_QL1_2018, fallbacks USGS_LPC_CA_WestCoastElNinoUTM10_2016_LAS_2017, ARRA-CA_GoldenGate_2010](https://s3-us-west-2.amazonaws.com/usgs-lidar-public/) | Public domain (US Government work) | measured roofs (flat, shed, gable, gambrel, hip, pyramid, mansard, or the measured surface), the levels of stepped buildings, tree crowns, unmapped raised structures, the open-ground terrain option and the quality report (citybuild lidar, quality); landmark heights, roof shapes, dome profiles and fit scores, suspension bridge and lattice tower dimensions (citybuild openbuild, structure) | san-francisco, east-bay, marin |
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
| [USGS 3DEP lidar point clouds for the Sierra Nevada: CA_SierraNevada_1-14 (2022), CA_PlacerCo_2012, CA_UpperSouthAmerican_Eldorado_2019, CA_CalaverasTuolumne_2011, NV_WestCentralEarthMRI_3/6 (2020)](https://s3-us-west-2.amazonaws.com/usgs-lidar-public/) | Public domain (US Government work) | regional mode: tree crowns from the canopy height model (citybuild region --trees lidar); later town heights and landform terrain | tahoe-yosemite |
| [USGS NHDPlus High Resolution (hydrography)](https://hydro.nationalmap.gov/arcgis/rest/services/NHDPlus_HR/MapServer) | Public domain (US Government work) | regional mode (citybuild region): lakes and reservoirs at their surface, river areas and streams on the terrain, glaciers as snow | tahoe-yosemite |
| [LANDFIRE 2024 existing vegetation cover, height and type (LF2024 EVC, EVH, EVT; CONUS image services)](https://lfps.usgs.gov/arcgis/rest/services/Landfire_LF2024/) | Public domain (US Government work) | regional mode (citybuild region): the terrain's colour texture (shares of rock, duff, forest floor, shrub, grass, snow, developed and water bed per 30 m cell, mixed with slope and curvature) and tree instances from tree cover and height where there is no lidar | tahoe-yosemite |
| [NLCD land cover and tree canopy cover (MRLC)](https://www.mrlc.gov/) | Public domain (US Government work) | regional mode (planned): ground cover and canopy share | tahoe-yosemite |
| [USGS Geographic Names Information System (GNIS)](https://prd-tnm.s3.amazonaws.com/StagedProducts/GeographicNames/DomesticNames/) | Public domain (US Government work) | regional mode (citybuild region): names of summits, cliffs, falls, lakes and valleys with elevations (names.json per chunk) | tahoe-yosemite |
| [NPS Land Resources Division boundaries; USFS administrative forest boundaries, roads and trails (Enterprise Data Warehouse)](https://services1.arcgis.com/fBc8EJBxQRMcHlei/arcgis/rest/services/NPS_Land_Resources_Division_Boundary_and_Tract_Data_Service/FeatureServer) | Public domain (US Government work) | regional mode (planned): park and forest outlines, forest roads and trails | tahoe-yosemite |
| [OpenStreetMap extracts (Geofabrik: norcal, nevada)](https://download.geofabrik.de/north-america/us/california/norcal.html) | ODbL 1.0; attribution: (c) OpenStreetMap contributors | regional mode: roads and trails per chunk, read locally from the extracts (downloaded once, with receipts) instead of one Overpass query per chunk; places and buildings for towns planned; the routes of the roads a regional area follows (`citybuild region-route`; the simplified routes kept in `cities/bay-to-sierra.json` are a derived database, ODbL 1.0). Interiors: the indoor mapping of the workspace's bounds, per tile (`sources.osm.extracts` or `--osm-extract`) | tahoe-yosemite, bay-to-sierra; any workspace building interiors |

## Notes

- **Cities without a civic portal.** `cities/east-bay.json` builds Berkeley, Albany, El Cerrito, Emeryville, Oakland,
  Piedmont and Alameda from OpenStreetMap and Overture footprints with heights measured by the lidar survey
  (`sources.lidar.heights`; `citybuild lidar --heights`), styles from OpenStreetMap building types where no year is known
  (`styles.unknown_year: osm_tags`: houses take the Sunset family's facades but not San Francisco's Sunset rows, so they
  keep their measured gable and hip roofs, a street door with steps rather than a recessed stair, and a garage in one of
  three; San Francisco's Sunset district and Edwardian flats, which the fallback styles place by coordinate there, are
  off unless `styles.sunset_west_of_m` and `styles.edwardian_east_of_m` name them), the storeys under a house's main
  floor where its lot falls away from the street (`styles.lower_storeys`: each bay of the falling sides whose ground lies a
  2.9 m storey or two below the main floor shows those storeys, windows in every other bay, with the plinth under the
  lowest), and the three Alameda County 2021 lidar collections (each tile reads the collection
  whose index holds points there). Where they have no returns, fallback collections fill in, each only where the ones
  before it have none: San Francisco's 2023 survey on Yerba Buena Island, the 2018 Northern California wildfire survey
  (block 5b) in El Cerrito, Richmond, Kensington and along the ridge, and the 2010 San Francisco coast survey at
  Oakland's airport and the San Leandro shore. A strip of the Oakland hills along Skyline Boulevard east of Montclair
  (about 37.81 to 37.84 N, 122.18 to 122.20 W) is in no public 3DEP collection; its footprints are reported as outside
  the survey and keep OpenStreetMap levels or the 2-storey default. Its land includes every island the OpenStreetMap coastline draws
  inside the seven cities (`domain.coastline_islands`): Alameda, Coast Guard Island, Ballena Isle and a San Leandro
  Bay islet, not only the two islands listed by a point.
- **Marin.** `cities/marin.json` builds south Marin the same way: the Marin Headlands, Sausalito, Marin City,
  Strawberry, the south of Mill Valley, Tiburon, Belvedere and Angel Island. Its land is Marin County's (OSM's
  administrative boundary, admin_level 6), so Marin City, Strawberry and the Headlands come in without city limits and
  San Francisco's islands stay out; every island the coastline draws inside the county counts. The 2018 Northern
  California wildfire survey (block 5b, quality level 1) covers 97% of the frame; San Francisco's 2023 survey, the 2016
  West Coast El Nino survey and the 2010 Golden Gate survey fill its gaps in that order. The frame starts 6 km north
  of the origin, inside San Francisco's frame, so its domain also carries the Golden Gate Bridge corridor: at the
  bridge's north end the tiles of both workspaces hold the corridor, and Marin's also hold the Marin shore.
- **Regional mode.** `citybuild region` (config `cities/tahoe-yosemite.json`) reads the 3DEP DEM, LANDFIRE 2024,
  NHDPlus HR, GNIS and OpenStreetMap per 4 km chunk, each response cached with its receipt (URL, time, SHA-256) and
  listed in the chunk's manifest; see [regional.md](regional.md).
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
