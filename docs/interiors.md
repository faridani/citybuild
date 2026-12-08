# Interiors: the package contract (proposal)

Status: a proposal to agree before anything is built. It describes what citybuild would write for an explorable
interior and how a game reads it. The geometry is deterministic and has no AI in it, like everything else in citybuild.
It comes from OpenStreetMap's indoor mapping where that exists, from measured shells and published facts, and from
written rules where the map is thin.

## What the data allows

The survey of San Francisco's OpenStreetMap indoor mapping on 7 December 2026 used an Overpass query for indoor
tags. citybuild's city snapshot does not fetch them. Each element was counted in the smallest building outline that
holds it.

- 18,267 indoor-related elements:
  - 4,816 shops and amenities with a level
  - 3,899 platforms, 3,737 of them street stops outside any building
  - 1,111 entrances
  - 939 walls and doors
  - 550 steps, escalators and lifts
  - 310 rooms
  - 54 corridors
- 34 buildings have rooms or corridors (Simple Indoor Tagging), 14 have five or more, and 221 have two or more mapped
  levels.
- The best mapped:
  - Salesforce Transit Center: 71 rooms, 41 platforms, 326 shops and amenities on levels 0 to 4
  - the Market Street stations: Powell, Montgomery, Civic Center and Embarcadero, each with 5 to 10 rooms, 8 to 15
    corridors, 34 to 40 steps, escalators and lifts, and 8 to 10 platforms on levels -3 to 0
  - the Ferry Building: 57 rooms
  - the Japan Center malls and the Main Library

So OpenStreetMap carries about fifteen interiors. Most interiors must come from rules, fitted to a known shell.

## Two kinds of interior

1. **Interior packages**, one per building: `<workspace>/interiors/<id>/`. They are for stations, landmarks and
   anything mapped indoors. A package names its host:
   - `none`: an interior with no shell above ground, such as a station under a plaza
   - `landmark`: a landmark package the game already has, such as the Ferry Building, or a shell from OpenBuild,
     such as a shopping mall's
   - `tile-building`: a generated building
2. **Ground-floor interiors in generated tiles** (tier b): shops, cafes, lobbies and Victorian ground floors made by
   the tile generator with the facade they sit behind. They line up with the doors in `entries.json` and the facade
   kit's bays. They use the same contract, written per tile as `interiors.json.gz` and `interiors.glb.gz`.
   - **Caveat:** a game whose tiles come from its own copy of the generator gets these only when that copy has the
     feature, or when it moves its tiles to citybuild's generator.

## Frame and units

The frame is the workspace's: local east-north metres from the city origin, and heights in metres over the vertical
datum. It is the same as tiles and landmark packages.

- **Meshes:** glTF (gzip), with X east, Y up and Z south, positions relative to the package's `origin_enu_m`, as in
  landmark packages.
- **GeoJSON** (`plan.geojson`, `cuts.geojson`) uses global ENU metres, not longitude and latitude, as `cut.geojson`
  does.
- **Angles:** degrees counter-clockwise from east (`heading_degrees_enu`, as landmark packages).

## The package

| File | What |
|---|---|
| `interior.json` | the manifest: identity, host, levels, entries, light anchors, material palette, rules used, validation, sources, files with SHA-256 |
| `lod0.glb.gz` | full interior: floors, walls, ceilings, stairs, fittings, light fittings, signs without lettering |
| `lod1.glb.gz` | the same surfaces without fittings and props; for looking in through doors and glass |
| `collision.glb.gz` | walls, floors and fittings as closed solids |
| `walkable.glb.gz` | the surfaces the cat may stand on: floors, treads, escalator inclines, platform tops |
| `plan.geojson` | per level: spaces as volumes (polygon, floor and ceiling, kind), walls, openings, connectors and entries, with their sources |
| `cuts.geojson` | `ground_opening` where the interior meets the ground surface (stair wells, lift shafts); `host_opening` where a host shell needs a door or a roof light opened |
| `instances.json.gz` | things placed many times: props of the street library a game already has, by catalogue id (benches, planters, bins, lamps), and the package's own assets (plants) |
| `assets/<id>.glb.gz`, `assets/<id>-lod1.glb.gz` | the package's own assets, each in its own frame, with a lod1 (see "Package assets and instances") |
| `props.glb.gz` | every other prop as a mesh of the package, in its frame: fare gates, shelves, counters, pews |
| `preview/` | review renders and a plan sheet per level |

An interior with host `none` cuts the ground only at its `ground_opening`s. A station under a plaza leaves the plaza
whole apart from its stairs: this is the opposite of a landmark's reservation.

## interior.json

```json
{
  "schema": "citybuild-interior/1",
  "id": "powell-street-station-interior",
  "name": "Powell Street Station",
  "osm": "way/160331904",
  "host": {"kind": "none"},
  "origin_enu_m": [2240.0, 3290.0, 0.0],
  "levels": [
    {"index": -1, "name": "concourse", "floor_m": -14.0, "ceiling_m": -9.5, "source": "OSM level -1; depth: published figure or rule"},
    {"index": -2, "name": "Muni platform", "floor_m": -20.0, "ceiling_m": -15.5, "source": "OSM level -2"},
    {"index": -3, "name": "BART platform", "floor_m": -26.0, "ceiling_m": -21.5, "source": "OSM level -3"}
  ],
  "entries": [
    {"id": "hallidie-plaza", "kind": "street_stair", "level": -1,
     "outdoor_anchor_enu_m": [2201.4, 3255.0, -8.3], "outdoor_floor_m": -8.3, "inside_enu_m": [2206.0, 3262.1, -14.0],
     "facing_degrees_enu": 57.0, "clear_width_m": 3.6, "clear_height_m": 2.4,
     "opening": "cuts.geojson#hallidie-plaza", "source": "OSM railway=subway_entrance node/...; steps way/..."}
  ],
  "lights": [
    {"id": "concourse-strip-3", "kind": "ceiling_line", "space": "concourse-hall",
     "from_enu_m": [2190.0, 3270.0, -9.6], "to_enu_m": [2260.0, 3300.0, -9.6], "direction": [0, 0, -1],
     "intensity": "medium", "colour_temperature_k": 4000}
  ],
  "materials": {
    "concourse_floor": {"kind": "terrazzo", "base_color_linear": [0.42, 0.40, 0.37], "roughness": 0.55},
    "platform_wall": {"kind": "tile", "base_color_linear": [0.55, 0.54, 0.50], "roughness": 0.35}
  },
  "rules": {"wall_m": 0.30, "partition_m": 0.12, "door_clear_width_m": 0.91, "door_clear_height_m": 2.13,
            "stair_riser_m": 0.170, "stair_tread_m": 0.300, "handrail_m": 0.90, "guard_m": 1.07,
            "escalator_incline_degrees": 30, "platform_edge_strip_m": 0.61},
  "validation": {"cat": {"radius_m": 0.105, "half_height_m": 0.23, "step_m": 0.22, "walkable_degrees": 44, "clearance_m": 0.46},
                 "reachable_spaces": "34/34", "stairs_ok": true, "closed": true, "outside_host": 0},
  "lod": {"lod0_within_m": 60, "lod1_within_m": 150},
  "instances": {"file": "instances.json.gz", "count": 1393,
                "street": {"count": 11, "assets": ["bench", "tree_ficus_medium"], "library": "street library catalogue ids"},
                "package": {"count": 1382, "assets": 35, "triangles_if_all_lod0": 1071792, "triangles_if_all_lod1": 159964}},
  "assets": [{"id": "plant-fern-0", "kind": "fern", "instances": 111, "height_m": 1.47, "radius_m": 2.05, "trunk_radius_m": 0.0,
              "draw_distance_m": 60, "lod1_beyond_m": 12, "materials": ["frond", "leaf_light"], "note": "ground fern",
              "files": {"lod0": {"file": "assets/plant-fern-0.glb.gz", "triangles": 900, "sha256": "..."},
                        "lod1": {"file": "assets/plant-fern-0-lod1.glb.gz", "triangles": 108, "sha256": "..."}}}],
  "sources": [{"what": "indoor mapping", "url": "https://www.openstreetmap.org/", "licence": "ODbL 1.0"}],
  "files": {"lod0.glb.gz": {"triangles": 0, "sha256": "..."}}
}
```

The numbers above are placeholders that show the shape, not measurements.

### Entries

An entry is where the interior meets the outside: a street stair, a door, a lift.

- It carries the outdoor anchor (on the ground or the host's threshold) and the first point inside.
- It carries the facing: the direction walked going in.
- It carries the clear opening's width and height. The game uses these to place a portal (an enter and exit volume
  and a light transition) and, with a landmark host, to open the host's door.
- It carries the outdoor floor height at the anchor (`outdoor_floor_m`). The game checks that going in is a step of at
  most 0.22 m or a stair.
- Its opening polygon is in `cuts.geojson`.
  - A `ground_opening` is a stair well or lift shaft through the ground surface.
  - A `host_opening` is an opening to cut in a landmark shell; `host_part` says where.
    - `glass_line`, `door` (a door of the shell's own) or another wall: a door. It adds `sill_m` and `top_m` (over the
      datum) and `wall_thickness_m` at the opening.
    - `roof`: a roof light. It adds `roof_m` (the lowest and highest height of the shell's roof over the polygon),
      `frame_m` (the interior's curb, straddling the cut's edge by half that either way), `curb_m` (its foot and top)
      and `ridge_m` (the glazing's ridge). The shell's roof is cut inside the polygon, and the interior's lantern
      stands in the hole.
    So the game can cut the shell's mesh. The Ferry Building and the Conservatory's
    meshes need these holes.

### Levels and spaces

Levels come from OSM `level` and `repeat_on`. Floor heights come from:
- the measured or mapped storeys of the host, above ground
- published figures for stations where they exist, else a rule (about 6 m per level), below ground

Spaces are OSM rooms, corridors and areas per level. Without them, spaces are rule-made: a nave and aisles on a
church's bays, galleries in a glasshouse's wings, a hall behind a storefront.

Each space is a volume in `plan.geojson`: a polygon with `floor_m`, `ceiling_m`, a `kind` and its source. The kinds
are `platform`, `concourse`, `corridor`, `hall`, `shop`, `room`, `nave`, `aisle`, `gallery` and `stair`. A game can
turn them into reverb and ambience zones, and into the light transition at the entries.

### Walls and openings

- The union of the spaces on a level is its floor, and that union's outline is the perimeter wall.
- Edges two spaces share become partitions.
- Mapped door nodes become openings.
- Where the map gives none, each room gets one door on an edge shared with a corridor or hall: the most open one
  (public, then with leave such as `access=permit`, which may stand open to the rest, then closed), then the longest.
- A reachability check from the entries adds openings until every space connects.

### Connectors

Stairs, escalators, lifts and ramps join levels. Each has a centre line, a width and the levels it joins.

| Connector | Rise | Run | Collision |
|---|---|---|---|
| Public stairs | 0.170 m | 0.300 m | steps |
| Domestic stairs (a Victorian hall) | 0.170 m (really 0.18 to 0.19 m) | 0.250 m | steps |
| Escalators | 30 degrees | | an inclined walkable surface; visible steps with 0.20 m risers, no collision |
| Lifts | | | a shaft with a car at the lower level; a door per level; the game moves the car |

The domestic riser is kept inside the game's stair check (riser at most 0.175 m, tread at least 0.20 m), and the
receipt says so. Lifts are walkable at each landing.

### Light and signs

- **Light anchors** (`lights` in `interior.json`) are where the fixtures are, so a game can light the interior at
  run time. Each has:
  - a `kind`: `ceiling_line`, `strip`, `pendant`, `wall_lamp`, `skylight` or `sign_glow`
  - its position: a point, or from and to for a line
  - a `direction`
  - a rough `intensity`: low, medium or high
  - a `colour_temperature_k`
  - the `space` it lights
- **Signs:** panels with no lettering and no brand; an emissive sign face is blank. Shop names from OpenStreetMap
  never enter a package. A shop is a room of its category with generic fittings.

### Materials and props

- **Materials:** as in landmark packages, `interior.json` holds a palette. Each material has a `kind` (`tile`,
  `terrazzo`, `concrete`, `glass`, `steel`, `wood`, `plaster`, `stone`, `rubber`, `light`, `foliage`, `water` or
  `soil`), a `base_color_linear` and a `roughness`, so a game can map it onto its own materials.
  - A `light` material (a luminaire's diffuser) also has a `glow`: it gives off its colour times the glow, and the glTF
    carries it as `emissiveFactor`.
  - `foliage` is leaves, fronds, stems and flowers: single-sided blades with smooth normals, their front face the
    leaf's upper side, meant for a two-sided, lightly translucent material. A foliage material also has an
    `underside_color_linear` (the leaf's underside: paler and greyer, its colour mixed 30% towards its grey and made 30%
    lighter) for the back face, and a `translucency` (0.25: the share of light let through).
  - `water` is a pond's surface (its liner below is `concrete`); `soil` is a bed's.

  No texture comes from a photograph.
- **Texture coordinates:** `TEXCOORD_0` is a box projection in metres. Each triangle is projected onto the plane it
  faces most: walls run along the wall and down, floors and ceilings east and south. A game's tile, terrazzo or
  concrete then tiles by its real size.
- **Props:** a prop the street library already has is referenced by its catalogue id in `instances.json.gz`, so a game
  that imported the library has it. A thing the package places many times (a glasshouse's plants) is a package asset
  (below). Every other prop is a mesh in `props.glb.gz`, in the package's frame, so nothing is missing at import.

### Package assets and instances

A package can carry its own assets: meshes it places many times, written once each. A game instances them (one mesh,
many transforms), so a glasshouse of fourteen hundred plants is 35 meshes, not fourteen hundred.

- **Files:** `assets/<id>.glb.gz` (lod0) and `assets/<id>-lod1.glb.gz` (lod1, a simpler mesh of the same thing: here
  six leaves in ten, each a simpler blade, every leaf where lod0 has it). Each is in its own frame: its base, where it
  meets the ground, at the origin; metres; glTF X east, Y up, Z south. Its materials are the interior's palette, by
  name.
- **interior.json** lists them in `assets`: `id`, `kind`, `instances`, `height_m` and `radius_m` at scale 1,
  `trunk_radius_m` (what a collision capsule needs; 0 when the cat walks through), `draw_distance_m` (beyond it the
  instance is not drawn), `lod1_beyond_m` (beyond it the lod1 is drawn), `materials`, a `note` and the `files` with
  triangles and SHA-256. Its `instances` block counts the rows of each library and the package instances' triangles
  if every one were drawn at lod0, and at lod1.
- **Rows** of `instances.json.gz`:
  - `library`: `street` (a street-library catalogue id) or `package` (an asset of this package). A row without
    `library` is `street` (packages written before assets).
  - `asset`, `position_enu_m` (where the asset's base stands, over the datum), `yaw_degrees_enu` (turned about the
    vertical, counter-clockwise from east) and `scale` (`[s, s, s]`; package assets scale uniformly).
  - `tint` (optional): `[r, g, b]`, a multiplier of the base colour of every material of the instance, so that no two
    plants of an asset look the same: brighter or darker (0.85 to 1.1), and for plants also from yellow-green to
    blue-green (red up to 1.35 times and blue down to 0.4 times, or red down to 0.65 and blue up to 1.96, mostly near
    1; a mid green then runs from about 80 to 140 degrees of hue). A game can pass it as per-instance data.
  - `draw_distance_m` (optional) overrides the asset's.
- **Checks:** each package instance is placed in the package's frame and checked over every vertex, like the meshes:
  inside the host's reservation, and in a glasshouse under the glass, inside the walls and off the walks to 2.2 m
  (`validation`: `package_instances`, `instance_vertices_over_glass`, `instance_vertices_through_walls`,
  `instance_vertices_over_walks_below_2_2_m`). A second build is byte-identical, assets included.

## Validation

Each package records its results, and a package that fails is not installed.

- **Reachability for the cat:** a capsule of radius 0.105 m and half-height 0.23 m (0.46 m tall, and it cannot
  crouch), steps up to 0.22 m, and slopes up to 44 degrees. Clear height is 0.46 m. It must reach every space from every
  entry over the walkable surfaces. Unreachable spaces are listed.
- **Closed spaces:** some spaces the map closes to the public. These are listed apart under `closed`, with why, and
  they don't count in `reachable_spaces`:
  - spaces with a restricted `access` (`no`, `private`, `permit`, `staff` and the like), such as a staff corridor
    behind a mapped wall or a passage fenced off a platform;
  - spaces with no way in but through such spaces.
- **Entries:** the step from `outdoor_floor_m` to the first floor inside is at most 0.22 m, or a stair.
- **Stairs** within the game's check; escalator inclines at most 30 degrees.
- **Closure:** no gap wider than the capsule into a wall cavity or the space between floors.
- **Placement:**
  - nothing outside the host's reservation
  - with host `none`, nothing above the ground surface except the entries
- **Openings:** doors at least 0.81 m clear and 2.0 m high.
- **Budgets:** triangles per level of detail, reported. Proposed limits: `lod0` 300,000, `lod1` 60,000,
  `collision` 40,000.
- **No lettering and no brands.**

## Commands

```bash
citybuild -w sf interior --osm way/160331904                                  # built: an interior with no shell (a station)
citybuild -w sf interior --osm way/558731934 --host landmark:ferry-building --id ferry-building-interior   # built: fitted to a landmark's shell
citybuild -w sf interior --osm way/28825642 --host landmark:japan-center-west-osm --id japan-center-west-interior   # built: mapped levels in an OpenBuild shell
citybuild -w sf interior --osm way/775660875 --osm-extract norcal-latest.osm.pbf  # OpenStreetMap from a local extract
citybuild -w sf interior --survey                                             # planned: indoor mapping per building
```

`engine/interiors/` reads the building's outline and the indoor mapping within 120 m of it, and writes
`<workspace>/interiors/<id>/`. A second run gives byte-identical files.

An interior with host `none` builds the levels below the street (a station). A building with no space to build on any
level has no package:
- **Its folder** holds only `skipped.json`:
  - why (`reason`);
  - what the map has (`indoor_mapping`): areas below ground, at level 0 or above, or without a level; rooms mapped as
    points; and other buildings' areas in the query's box;
  - the landmark shells the workspace has for the same OSM building (`shells`).
- **The command** prints `INTERIOR SKIPPED` and ends without an error, so a pipeline doesn't try it again.
- **The reasons:**
  - its mapped spaces are all at level 0 or above: such a building needs its shell as host (`--host landmark:<id>`,
    one of `shells`), which fits its mapped levels (below);
  - its rooms are mapped as points;
  - it maps no space at all (a rule-made interior would be needed: planned).

**Where OpenStreetMap comes from.** The public Overpass servers refuse or time out when a pipeline asks for one
building after another, so an interior reads OpenStreetMap from local extracts where it can:
- **From extracts** (Geofabrik `.osm.pbf`, ODbL): `sources.osm.extracts` in the workspace config (the same addresses
  as region mode, downloaded once into `downloads/osm-extract` with receipts), or `--osm-extract FILE` for files at
  hand.
  - The first interior makes one pass with pyosmium (`pip install osmium`; `engine/interiors/osm_local.py`). It
    writes every element the indoor query selects inside the workspace's bounds to
    `downloads/interiors/osm-local/<tile>.json.gz`, per tile of the city's grid, in Overpass's own shape:
    - nodes with their place;
    - ways with their geometry;
    - multipolygon relations with their rings, assembled by pyosmium.

    An index names the extracts and each element's tiles.
  - Each interior then takes its outline and the elements in its box from the tiles, without the network. It keeps
    them as `downloads/interiors/osm/<key>.local.json` with a receipt naming the extracts, and the package's sources
    say `via` which extract.
  - Other extract files write the tiles again. The query's selection (`indoor.RULES`) is written once, for Overpass
    and the extracts alike.
- **From Overpass:** only with `--overpass`, or where a workspace has no extract. Overpass is asked briefly: three
  tries, at most 20 s between them, and 120 s for each request. A pipeline is no longer held ten minutes by a refusal.
  Answers already kept are read again, whichever way they came.

## Powell Street Station: the first package

The pilot builds Powell Street Station (`way/160331904`) with host `none`.

**Heights.** These come from measurement and the mapped stairs, not from a single rule:
- The street (about −8.4 m over the datum) and Hallidie Plaza, which is open to the sky (−14.1 m), are read from the
  elevation grid.
- The concourse is the plaza less the plaza stairs' 8 mapped steps (−15.5 m).
- The Muni platforms are 31 steps lower, read from the stairs' 9.2 m length at 0.30 m treads (−20.7 m).
- The BART platforms are 62 mapped steps below that (−31.3 m), about 23 m under the street.

**From the data:**
- 26 rooms, corridors and platforms
- 9 fare-gate lines and the fences
- 9 walls
- 34 stairs and escalators (10 and 24), and 3 lifts
- the doors and entrances onto Hallidie Plaza
- 12 street escalators: with the 2 lifts from the street, 14 ground openings in all
- tracks on both platform levels
- ticket machines and kiosks

**From rules:**
- **Landings.** Many mapped escalators are shorter than their rise needs at 30°, and several chain through a landing
  the map does not draw. A landing pad stands wherever a stair, escalator or lift ends off its mapped floor. Within
  12 m of the floor, a corridor joins it: 13 such spaces in all.
- **Construction detail** (above):
  - 19 columns: 14 on the BART island, 5 on the Muni island between its stairs and escalators;
  - four trackways, BART's with third rails, Muni's with contact wires, and eight tunnel mouths;
  - escalator and stair wells with guards, shafts and soffits;
  - fare gates, ticket machines, kiosks and boards;
  - 132 light anchors with their fittings;
  - blank signs and panels.
- **OSM's own walls:** three walls drawn round the BART escalator groups, open at the foot, stand full height. They
  enclose the space under the rising escalators.

**Validation:** all 39 spaces and all 22 entries are reachable for the cat. Stairs have 0.17 m risers and 0.30 m
treads. Triangles: `lod0` 172,929, `lod1` 29,672, `collision` 29,300.

**Limits:**
- Where a ceiling seems to stand above the ground over it, the elevation grid's 2 m cells are reading into a stair
  well or the plaza's edge. These are reported, not fixed.
- A cat that drops onto a trackbed cannot climb back; the game blocks the platform edges. The tunnels end 25 m on, in
  black.
- Construction detail is rule-made (below), the same on every level; finishes and colours are restrained choices, not
  Powell's own scheme (no operator's colours or signs).

### Construction detail

The map gives spaces, walls, connectors and tracks. A blockout is not enough, so `engine/interiors/fitout.py` builds
their construction by rule, as OpenBuild's facades dress a measured mass. Proportions follow published standards
(guards, handrails, gauges, escalators) and what photographs of the stations show. The photographs were read for
construction only; no pixel enters a package. All of it is in `lod0`; `lod1` and `collision` take what a far view or
the cat needs. The numbers are in `rules.fitout` of `interior.json`.

- **Walls:** a dark base 0.15 m high and 2 cm proud; tile to 2.7 m; a band 0.10 m high and 3 cm proud; plaster above.
- **Track walls** (beside a trackbed): dark to 0.6 m above the platform; then a light field with two stripes
  (2.55-2.70 and 2.80-2.95 m); then plaster. Framed blank panels, 1.3 by 1.9 m, are set every 7 m.
- **Ceilings:** beams 0.35 m wide and 0.45 m deep cross every space but rooms, every 3 m from its centre. A
  platform's beams run on over its trackways.
- **Light fittings:** linear luminaires hang on rods 0.30 m under the beams, with glowing diffusers. Each light
  anchor sits at its diffuser. Rooms have a pendant, and a strip runs under each escalator soffit.
- **Columns:** round, 0.30 m radius, with a base ring and a capital. They stand every 9 m along platforms 6 m wide or
  more, 1.5 m clear of stairs, escalators and lifts: one row, or two from 11 m wide. OSM often maps an island
  platform as one half per track, so halves that meet are one island with one grid of beams, columns and signs.
- **Platform edges:**
  - the 0.61 m tactile strip, its nose 3 cm over the trackway;
  - a rubbing strip on the dark platform face, 0.10-0.30 m below the edge.
- **Trackways:**
  - the top of rail 1.0 m below the platform;
  - rails (0.157 m profile) on fastenings every 0.75 m, on continuous plinths 0.40 by 0.15 m, with a drain between;
  - heavy metro (`railway=subway`): a third rail 0.75 m beyond the far running rail, with a cover board 0.22 m above
    rail on brackets every 3 m;
  - light rail: a contact wire 4.3 m above rail, on hangers every 6 m.
- **Tunnels:** each trackbed runs 3 m past its platform's ends to a tunnel mouth, its lintel 4.9 m above rail. The
  tunnel is lined for 25 m, with the rails running on, and ends in black.
- **Stairs and escalators:**
  - **The well.** The upper floor opens only as long as the headroom and the slab need (2.6 + 0.4 m). Guards (1.07 m:
    posts every 1.2 m, rails, glass infill) stand on its three sides that no one steps off.
  - **The shaft.** Between the lower ceiling and the upper floor, side walls and a soffit at headroom enclose the
    connector. Below the shaft, the connector is open in the room.
  - **Escalators:** stainless balustrades 0.95 m above the step line; rubber handrails turning round the newels;
    comb plates; yellow step noses; a clad truss 1.0 m deep.
  - **Stairs:** dark nosings; solid side walls with a stone coping at 1.07 m above the nosings; handrails at 0.86 m on
    brackets, and a centre rail from 2.4 m wide.
  - **At the street:** stone parapets; the ground opens only over the open run.
- **Landing holes:** OSM leaves the foot or head of a stair or escalator out of the platform or hall around it. Such
  an inner ring is floor, not a room to wall round.
- **Equipment:**
  - fare-gate cabinets 1.5 by 0.24 by 1.0 m, with sloped reader tops and glass paddles from 0.45 to 0.95 m;
  - ticket machines with a plinth, a canopy, a dark screen and a ledge; glazed kiosks; free-standing map boards;
  - blank double-sided signs (1.8 by 0.36 m) hung on rods with their foot at 2.5 m: every 27 m on platforms, every
    24 m in corridors and over each fare-gate line;
  - framed blank panels every 7 m on corridor walls.

**Photographs read for construction** (Wikimedia Commons; reference only):

| Photograph | By | Licence |
|---|---|---|
| BART platform at Powell Street station, November 2015 | Adam Moss | CC BY-SA 2.0 |
| Muni Metro platform at Powell station, December 2018 | Marcin Wichary | CC BY 2.0 |
| Corridor at Powell Street station, June 2019 | Pi.1415926535 | CC BY-SA 3.0 |
| Muni escalator at Powell station, June 2018 | Pi.1415926535 | CC BY-SA 3.0 |

## The Ferry Building: a hall in a landmark's shell

The second pilot fits an interior to a shell the game already has: `--host landmark:ferry-building` reads the landmark
package in the workspace's `landmarks` folder (read only). The game's landmark package is an exterior
shell with nothing inside. It has a facade 0.55 m thick to the 13.5 m eave, an open arcade on every side, and glazed
shopfronts 3.3 m inside the facade, 5.7 m tall. `engine/interiors/hall.py` builds the hall inside it.

**From the shell's package** (its `landmark.json` and `source-evidence.json`, with their SHA-256 in `host`):
- the footprint and base height;
- the arcade's depth and bays and the eave, from `authored_dimensions`;
- the reservation, which nothing may leave (`outside_host_vertices` in the validation).

**From OpenStreetMap** (`way/558731934`): the ground floor's spaces (the Grand Nave as one corridor, 48 shops, 7
halls), its walls and its doors. The upper floors are hardly mapped and stay closed for now.

**From rules** (`rules.hall` in `interior.json`), with construction read from photographs of the nave (below):
- **The interior zone** is the footprint less the arcade. Mapped spaces are cut to it; the unmapped rest becomes halls.
- **The floor** is flush with the shell's arcade pavement.
- **The glass line.** The shell's shopfront glass line becomes the interior's own glazing, bay for bay as the shell places
  its panes, so the game can drop the shell's panes for these. Each footprint edge takes round(L / 5.4) panes, 0.2 m
  apart and 0.1 to 5.8 m up, with bronze frames (three mullions, two transoms), stone piers between and a fascia to the
  shops' ceiling.
- **Doors.** OSM's doors within 4.5 m of the glass line (those on the facade too) move onto it. Where a mapped hall or
  corridor meets the glass line with no door within 6 m, a rule door opens. Each door has a `host_opening`
  (`host_part` `glass_line`) 1.8 by 2.8 m, 0.1 m thick (glass and frame).
- **The spine.** A line fitted through the middles of the nave's corridor (sections 2 to 10 m across, refitted
  without those more than 1.5 m off it), with stations every bay (5.4 m) from its middle. Arches, windows, trusses and
  the floor's strips keep this one rhythm wherever a wall runs with the spine.
- **The arcade.** Round arches along the nave's edge: piers 1 m wide on the stations, arches 4.4 m wide springing at
  3.9 m from stone imposts, in a wall 0.5 m thick on a dark plinth up to the gallery's slab at 6.6 m. In each arch,
  what the space behind it calls for,
  under a glazed fanlight (a transom, five spokes and an inner ring of bronze bars):
  - **stalls** (shops without a café or restaurant tag): an open front with a warm wood counter 0.9 m high and 0.65 m
    deep on a dark plinth, open crates on it heaped with single pieces of produce, steel posts at its ends and a timber
    header with a blank painted board;
  - **glazed fronts** (cafés, restaurants, ice cream): a dark base, glass between bronze mullions, a 1.8 m door;
  - **closed fronts** (toilets): plaster with a door;
  - halls and corridors: an open arch.

  Each shop's way in is a 1.0 m gap in its counter, or its door, in its widest arch on the nave. A shop on a hall or a
  corridor has the same front to 3.0 m under a fascia with a blank board. Between shops are plaster partitions.
- **The gallery** is 3 m deep over the shops on both sides at 7 m. Along the nave: a cornice on the slab's edge and an
  iron balustrade 1.07 m high (square posts every 1.35 m, balusters every 0.15 m, a timber cap). Behind it: a plaster
  wall to 13.2 m with tall round-headed windows between piers 2 m wide on the stations (sills 0.45 m up, springing
  3.4 m up, 3.4 m wide): bronze frames, a mullion and glazing bars, a fanlight and a stone sill, and a dark room 0.8 m
  behind (the upper floors stay closed). A cornice runs under the ceiling.
- **The ceiling** is flat from the walls' top (13.2 m) and slopes up from the tall zone's narrowest half-width to the
  lantern's curb, 0.9 m under the roof's top. It stays at least 0.35 m under the shell's roof (its hips at the ends).
  Steel purlins run along it every 0.9 m.
- **Trusses** stand at each station where the nave and its galleries are at most 16 m across (not at the crossing):
  - a top chord under the ceiling;
  - an arched bottom chord, springing 1.4 m under the walls' top on brackets and 1.0 m under the top chord in the
    middle;
  - posts and diagonals between.

  Globe pendants 0.44 m across under a bronze fitter hang 8.5 m up from every other truss.
- **The lantern** is a skylight down the spine, 5 m wide, wherever the shell's roof over it is no more than 0.7 m under
  its top (kept 0.2 m clear of that line). The shell's roof is a low hip, rising 0.16 from its eave to
  `main_roof_top_m` (from `source-evidence.json`).
  - It stands in a `host_opening` with `host_part` `roof`; the game cuts the shell's roof there.
  - A steel curb 0.3 m wide straddles the cut's edge, from the ceiling's top to 0.25 m over the roof's highest point
    there.
  - Glass is pitched at 25 degrees to a ridge with hipped ends: real glass (`skylight_glass`), so daylight comes down
    the nave.
  - Glazing bars every 0.75 m, hips, a ridge and a purlin each side.
  - A `skylight` light anchor runs down it for night.
- **The floor** of the nave is a mosaic:
  - a light terrazzo field with a dark border band 0.3 m wide, 0.55 m in from its edge, and a brass strip across it at
    every station;
  - at the crossing (the middle of the longest run of the spine where the nave is 4 m or more wider than its median),
    a medallion up to 3.4 m in radius: dark and brass rings, a sixteen-point star in terracotta and dark, a dark centre
    with a brass disc. It is an original pattern: no seal or emblem.
- **Shops seen through the glass line** (from the shell's arcade outside) and from the nave:
  - shelving units (1.25 m wide, 2.1 m high, goods on three of five boards) along their longest partition, and their
    second longest above 40 m2;
  - cafés and restaurants: a counter 1.3 m off the back and café tables with two chairs on a 2.2 m grid;
  - stalls of 12 m2 or more: a market table with crates 2.6 m behind the counter;
  - a pendant each.

  Halls left over get market tables on a grid and pendants every 7.2 m (six at most).

**Validation:**
- all 63 spaces (48 shops, 14 halls, the nave) and all 11 entries reachable for the cat;
- no vertex outside the shell's reservation;
- one lantern 177.7 m long through one roof `host_opening`;
- triangles: `lod0` 183,499, `lod1` 35,496, `collision` 22,966, props 73,960; 82 light anchors;
- the produce in 373 crates: 6,425 package instances of 18 assets (each kind twice: round fruit and heads icospheres of
  80 triangles, carrots, zucchini and eggplant 64; lod1 20 and 16; drawn to 25 m), every piece its own size, turn and
  shade (a tint, a third of them deeper); 486,320 triangles if every piece were drawn at lod0, 121,580 at lod1.

**For the game:**
- The shell's collision fills its interior zone with a solid block, which its generator makes. It must go where this
  interior stands.
- The shell's shopfront panes give way to the interior's, and the `host_opening`s cut its glass line and its roof.

**Photographs read for construction** (Wikimedia Commons; reference only):

| Photograph | By | Licence |
|---|---|---|
| Restored interior of the San Francisco Ferry Building, 2003 | Centpacrr | CC BY-SA 3.0 |
| SF Ferry Building Interior | PeterMa1234 | CC BY-SA 4.0 |

## The Conservatory of Flowers: a glasshouse in a landmark's shell

The third pilot fits an interior to a glasshouse: `--host landmark:conservatory-of-flowers` on OSM's
`building=conservatory` (way/30675038). OpenStreetMap maps no indoor spaces there, only the building and its doors.
`engine/interiors/glasshouse.py` builds the interior and `engine/interiors/plants.py` its plants, which are package
assets (`engine/interiors/instancing.py`).

**From the shell's package** (read only; `landmark.json`, `source-evidence.json` and `lod0.glb.gz`, with their SHA-256
in `host`):
- its frame (the long axis) and its reservation;
- from its lod0 mesh, on a 0.5 m grid inside the outline:
  - the floor under the glass (the lowest upward surface);
  - the glass's height over the floor (the lowest surface 1.2 m or more above it);
  - the columns standing on the floor a metre or more inside the walls;
  - its screens: upright glazing standing on the floor inside the zone, from within 0.9 m of it to 1 m or more over
    it (vestibules, partitions; not a roof coming down to a low eave, nor frames and arch ribs).

The shell's own planting, soil and beds (materials named for leaves, soil, shrubs, hedges, beds, plants, flowers and
urns) are left out of this, and the game drops them, with the shell's floor, where this interior stands.

**From rules**, with construction read from photographs of the place (below):
- **The interior zone** is the shell's floor inside the outline, 0.45 m clear of the glazing.
- **Galleries:**
  - the rotunda, where the glass stands 7 m or more over the floor;
  - the wings on either side, the end pavilions (their last 11.5 m), the porch south of the rotunda and the apse north
    of it.

  Galleries within 0.12 m of the rotunda's floor share it; a walk ramps (10 degrees at most) into one that differs. Each
  gallery has a theme: lowland tropics in the rotunda and apse, highland tropics in the west wing, potted plants in the
  west pavilion, aquatic plants in the east wing and pavilion. Which gallery is where is a rule, not a fact.
- **Walks:**
  - along the axis through the wings and pavilions (2.0 m);
  - round the rotunda's central bed outside its columns (1.9 m), with spurs to the door and the apse;
  - down each pavilion where it reaches past the wing (the L).

  The axis runs down the wings' ridge (where the glass over them is highest). Each walk has a light stone border, a
  tiled field, and a dark centre band with light inlays every 0.9 m.
- **Beds** fill the rest, with soil 0.18 m over the floor, and timber kerbs where they meet a walk or another gallery.
  Beds and walks are walkable.
- **Ponds** (the aquatic galleries): two ellipses of 34 and 17 m2 (about the 9,000 and 4,500 gallons the aquatic gallery
  holds, 1 m deep), as round as their gallery allows (up to four times as long as wide: a lily canal). They sit in the middle of a gallery, clear of its columns and
  screens; the walks give way to them and a walk 1.6 m wide goes round each.
  - The water is 8 cm under the floor, inside a stone coping 0.32 m wide and 0.26 m high.
  - An iron rail runs along the half of the coping that faces the door.
  - Lily pads float on the water, with a few flowers.
- **Plants** are twelve kinds, each built two to four times from different seeds as package assets (35 in all):
  palms, bananas, tree ferns, cycads, elephant ears, leafy shrubs, ferns, rosettes (bromeliads with flower spikes),
  orchids, papyrus, pitcher plants and groundcover.
  - Leaves are blades along curved midribs, 4 to 8 segments long and five points across, cupped and folded at the
    midrib, with smooth normals and a gentle droop. Bananas' margins are torn through to near the midrib in a few
    places, each strip past a tear hanging a little lower. Bromeliads' leaves are toothed, and so are some shrubs' and
    some groundcovers'. Fronds carry leaflets that are small curved blades; trunks and stems are tapered tubes. No
    spheres and no billboards.
  - Groundcover is a clump of 20 to 30 leaves of 5 to 12 cm, each on its stalk 5 to 22 cm over the soil.
- **Planting** by gallery, canopy first (palms, bananas, tree ferns, cycads), then the understorey, which grows
  under them, clear of their trunks. The lowland beds (the rotunda's and the apse's) are the densest: groundcover 0.45
  plants per m2, ferns 0.2, elephant ears 0.18, shrubs 0.16, rosettes 0.14.
  - Each plant is an instance of one of its kind's assets, turned at random, scaled to a height drawn from its kind's
    range and 0.5 m under the glass over it, and tinted: lighter or darker, and from yellow-green to blue-green.
  - Placed in the package's frame, it is checked over every vertex: where any would reach within 0.2 m of the glass
    above it, out through a wall, or over a walk lower than 2.2 m (more than 0.3 m in from the walk's edge: visitors
    walk upright under the planting), it is made smaller (up to four times), else left out.
  - Plants are drawn at random in the beds, kept apart by their size, with trunks 0.25 m inside the kerbs.
  - Climbers grow up the rotunda's columns (meshes of the interior).
  - The street library's palms and a fig stand under the dome (scaled to the glass), with its benches by the
    walks.
- **The potted-plants gallery** has two-tier timber staging along its glass walls, with terracotta pots holding
  ferns, rosettes and orchids (instances, made smaller where they would reach through the glass). Urns with cycads
  flank the door, and up to eight benches of the street library stand by the walks.
- **Lamps** hang from the shell; none stands on the floor. Four are on the rotunda's columns (those nearest the four
  quarters), each on a bracket out over the ring walk. The others are on the glazing bars beside the walks, every 9 m
  on alternate sides. Each is an iron arm with a stay and a lantern hanging from its end, 3.2 m over the floor or 0.6 m
  under the glass, whichever is lower (`lamp` light anchors, 12 at most).
- **Doors:** OSM's main entrance, on the zone's edge, with a `host_opening` (`host_part: door`) for the game to open
  the shell's door. Where a walk passes one of the shell's screens, another `host_opening` (`host_part: door`, the
  walk's width) opens it. Elsewhere the screens stand in the cat's way, and the reach check counts them. OSM's other
  doors stay closed.

**Seen from afar:** the glasshouse is seen through glass from every distance, so its plants keep their own lod1 and
draw distances: palms 250 m (lod1 beyond 40 m), bananas and tree ferns 200 m (30 m), shrubs, elephant ears and cycads
120 m (20 m), papyrus 80 m, ferns 60 m, rosettes 40 m, orchids, pitcher plants and groundcover 30 m. The interior's own
lod1 keeps the walks, beds, ponds, staging, urns and climbers.

**Validation:**
- 7 of 7 galleries and the door reachable for the cat;
- no vertex outside the shell's reservation;
- triangles: `lod0` 42,053, `lod1` 18,351, `collision` 18,847; 9 light anchors;
- 1,382 plants (package instances of 35 assets) and 4 trees and 7 benches of the street library; no plant vertex over
  the glass, through a wall or over a walk lower than 2.2 m;
- the plants' triangles if every one were drawn at lod0: 1,071,792; at lod1: 159,964;
- a second build is byte-identical.

**Photographs read for construction** (Wikimedia Commons; reference only):

| Photograph | By | Licence |
|---|---|---|
| Interior of Conservatory of Flowers (1) and (2) | Phoebe | CC BY-SA 4.0 |
| Interior view - Conservatory of Flowers - San Francisco, CA - DSC03070, DSC03079, DSC03089 | Daderot | CC0 |
| San Francisco Conservatory of Flowers Walking Path | Chuck Reynolds | CC BY-SA 2.0 |

## Japan Center West: mapped levels in a landmark's shell

The fourth pilot fits the levels OpenStreetMap maps above the street into a shell the game has from OpenBuild:
`--host landmark:japan-center-west-osm`. The shell has walls with punched windows, a plinth run down the slope and a
flat roof, and nothing inside. `engine/interiors/mapped.py` builds the interior, and the same code builds Japan Center
East and 4th & King. A landmark host gets this fit unless it is a conservatory (the glasshouse) or its package has an
authored arcade (the Ferry Building's hall); `--fit` chooses otherwise.

**From the shell's package** (read only; `landmark.json` and `lod0.glb.gz`, with their SHA-256 in `host`):
- the facade's base, where its walls rise above the plinth: per 2 m round the outline, the lowest wall; their median;
- the roof's lowest point over the floor;
- how deep its glass stands behind the walls (0.2 m), and its window rows.

**From OpenStreetMap** (tags only, never names):
- the levels with rooms in the shell, and the rooms;
- closed areas (`indoor=yes` with a restricted `access`);
- the indoor ways (`highway=footway` or `corridor` with a level);
- the doors, lifts and stairs, and the mapped fountain.

**From rules** (`rules.mall` in `interior.json`):
- **Heights.** A level's floor is the street outside one of its doors (USGS 3DEP, 1.2 m outside), in this order:
  - its step-free door (`wheelchair=yes`, an automatic door);
  - else its main entrance;
  - else most of its doors, where they agree within 0.35 m.

  A level without doors follows the mapped stairs; else it stands a storey from its neighbour (the shell's window
  rows apart, else 4.0 m). Each level is one flat floor: a stair within a level is left out, and said so.
- **The zone.** The floor stands 0.35 m inside the shell's walls (its reveals are 0.3 m deep), then comes the
  interior's own 0.3 m wall.
- **Spaces.** Rooms are as mapped (an overlap goes to the first by OSM key). What a room is comes from its tags and the
  building's:
  - toilets; closed (a restricted `access`); vacant (`shop=vacant`, `disused:*`); food (cafes, restaurants); an
    arcade; a shop;
  - a hall, open to the concourse: `room=corridor`, `lobby`, `waiting` and the like, or, in a station, an unmarked
    room of 100 m² or more;
  - an unmarked unit: a shop in a mall, a plain room elsewhere.

  The floor between the rooms, where the indoor ways run and the open doors are, is the concourse. Slivers thinner
  than 1.2 m or under 6 m² join the room beside them. A piece nothing reaches (a vestibule behind closed doors) stays
  closed behind the walls.
- **Doors.** The shell's doors are entrances within 2.5 m of the outline.
  - A door opens where the street outside is within 0.35 m of the floor. A `host_opening` (`host_part: door`, 1.8 m
    wide and 2.7 m high) cuts the shell's wall and plinth there, and the interior's wall has a bronze door frame.
  - The others stay closed, listed with why in `host.fit.doors_closed`: the street too far off the floor, a
    restricted access, an overhead (roll-up) door. Where the street is within 1 m of the floor, the door stands shut
    in the interior's wall (glass leaves; steel for a roll-up door). Where it is further off, the door belongs to a
    level not built, and the wall runs on.
  - Where an indoor way runs on through the outline into a neighbouring building: a shut pair of dark steel doors.
- **Fronts.**
  - A shop on the concourse: glass between bronze mullions on a 0.45 m dark base, up to 3.0 m. One 1.8 m glazed
    door, at the entrance the map puts on its front, else in the middle of its longest front piece. A fascia up to
    the concourse's ceiling, with a framed blank board (no names).
  - Toilets and plain rooms: a plaster front with a 1.0 m doorway. A closed room's door is shut.
  - Plaster partitions between rooms.
- **Inside.**
  - A shop: shelving along its longest wall (and its second, above 40 m²), and a counter by its door.
  - Cafes and restaurants: a counter at the back and tables on a 2.2 m grid.
  - Arcades: machines along two walls.
  - Toilets, closed, vacant and plain rooms: nothing.
- **Ceilings and light.** The concourse's ceiling is 4.5 m up and the rooms' 3.6 m: under the next level's slab, and
  never within 0.9 m of the shell's roof. Linear luminaires run along the mapped indoor ways (3.6 m runs, 1.2 m
  apart). The rooms have pendants.
- **Fittings:**
  - the mapped fountain: a stone basin, water 0.35 m up;
  - lifts: a car between built levels; a lift that serves one built level is its shaft with shut doors;
  - benches (street library): on the mapped ways every 14 m where the concourse is 5.2 m wide, and in rows in a
    station's hall.

**Japan Center West** (way/28825642, shell `japan-center-west-osm`):
- **Level 1** stands at 27.13 m: the street outside the step-free sliding door on Webster Street. The shell's facade
  rises from 27.16 m.
- **36 spaces:** 22 shops, 7 cafes and restaurants, 2 arcades, 2 vacant units, toilets, an area closed to the public,
  and the concourse.
- **Doors:**
  - the Webster Street door opens;
  - the two Post Street doors stay closed: the street there is 1.90 and 2.14 m below the floor, and the map gives no
    stair. The 44 m² vestibule behind them stays closed;
  - the way into the next building ends at a closed door.
- **Left out:** levels −1 and 0, mapped as points only (7 places); a 3-step stair within level 1.

**Validation:**
- 35 of 35 public spaces reachable for the cat; the closed area is listed apart;
- no vertex outside the shell's reservation;
- triangles: `lod0` 30,421, `lod1` 4,493, `collision` 8,489, props 43,582; 143 light anchors;
- a second build is byte-identical.

**The same code:**
- **Japan Center East** (way/399196198): level 2 stands at 31.73 m, the street at its step-free door on the higher
  ground to the east. Its Webster Street door is 4.62 m lower and stays closed. That door opens onto level 1, where
  the map has only a corridor, so level 1 is not built. 10 spaces, 10 of 10 reachable.
- **4th & King** (way/28295229): level 0 stands at −16.35 m, at its main entrance. 14 doors open; an overhead door
  stays closed. The 1,040 m² waiting hall (an unmarked room in a station) and the mapped corridor are halls, with
  benches. 4 of 4 reachable.

## Pilot

The pilot is five interiors, judged by the owner before anything scales.

| Interior | From data | From rules |
|---|---|---|
| Powell Street Station (host none) | rooms, corridors and platforms on levels -3 to -1, 37 steps, escalators and lifts, entrances | depths, ceilings, columns, fare-gate lines, platform edges, tracks from the railway ways |
| Ferry Building (host landmark) | 57 rooms (stalls) and 28 walls and doors on levels 0 and 1 | the nave, its arcade, gallery and lantern, stalls and shops, fitted to the landmark shell (built, above) |
| Conservatory of Flowers (host landmark) | one entrance | the dome gallery and wings, beds, paths and the ponds, fitted to the shell; seen through glass, so `lod1` matters from outside (built, above) |
| Japan Center West (host landmark, an OpenBuild shell) | 37 rooms on level 1, indoor ways, doors, lifts, a fountain | floor heights from the step-free door, the concourse between the rooms, shop fronts with blank boards, shop fittings (built, above) |
| A church (host landmark) | none | nave, aisles, crossing, apse, pews, altar and choir loft on the shell's bays |
| Ghirardelli Square (hosts tile buildings or landmarks) | 1 to 4 level-tagged shops per building | plaza-level shop and restaurant rooms behind the plaza doors |

After the pilot comes tier (a): the roughly fifteen buildings with five or more mapped rooms or corridors. Then tier
(b), the rule-made ground floors in generated tiles.
