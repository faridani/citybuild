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
   - `landmark`: a landmark package the game already has, such as the Ferry Building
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
| `cuts.geojson` | `ground_opening` where the interior meets the ground surface (stair wells, lift shafts); `host_opening` where a host shell needs a door opened |
| `instances.json.gz` | props from the street library a game already has, by its catalogue id: benches, planters, bins, lamps |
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
  - A `host_opening` is a door to open in a landmark shell. It adds `sill_m` and `top_m` (over the datum) and
    `wall_thickness_m` at the opening, so the game can cut the shell's mesh. The Ferry Building and the Conservatory's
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
- Where the map gives none, each room gets one door on its longest edge shared with a corridor or hall.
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
  `terrazzo`, `concrete`, `glass`, `steel`, `wood`, `plaster`, `stone`, `rubber` or `light`), a `base_color_linear` and
  a `roughness`, so a game can map it onto its own materials. A `light` material (a luminaire's diffuser) also has a
  `glow`: it gives off its colour times the glow, and the glTF carries it as `emissiveFactor`. No texture comes from a
  photograph.
- **Texture coordinates:** `TEXCOORD_0` is a box projection in metres. Each triangle is projected onto the plane it
  faces most: walls run along the wall and down, floors and ceilings east and south. A game's tile, terrazzo or
  concrete then tiles by its real size.
- **Props:** a prop the street library already has is referenced by its catalogue id in `instances.json.gz`, so a game
  that imported the library has it. Every other prop is a mesh in `props.glb.gz`, in the package's frame, so nothing is
  missing at import.

## Validation

Each package records its results, and a package that fails is not installed.

- **Reachability for the cat:** a capsule of radius 0.105 m and half-height 0.23 m (0.46 m tall, and it cannot
  crouch), steps up to 0.22 m, and slopes up to 44 degrees. Clear height is 0.46 m. It must reach every space from every
  entry over the walkable surfaces. Unreachable spaces are listed.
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
citybuild -w sf interior --survey                                             # planned: indoor mapping per building
```

`engine/interiors/` reads the building's outline and the indoor mapping within 120 m of it from Overpass, two
requests in all, and writes `<workspace>/interiors/<id>/`. A second run gives byte-identical files.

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

**From rules** (`rules.hall` in `interior.json`):
- **The interior zone** is the footprint less the arcade. Mapped spaces are cut to it; the unmapped rest becomes halls.
- **The floor** is flush with the shell's arcade pavement.
- **The glass line.** The shell's shopfront glass line becomes the interior's own glazing, bay for bay as the shell places
  its panes, so the game can drop the shell's panes for these. Each footprint edge takes round(L / 5.4) panes, 0.2 m
  apart and 0.1 to 5.8 m up, with bronze frames (three mullions, two transoms), stone piers between and a fascia to the
  shops' ceiling.
- **Doors.** OSM's doors within 4.5 m of the glass line (those on the facade too) move onto it. Where a mapped hall or
  corridor meets the glass line with no door within 6 m, a rule door opens. Each door has a `host_opening` 1.8 by 2.8 m,
  0.1 m thick (glass and frame).
- **Shops** are one storey under the gallery level at 7.0 m, with ceilings at 6.6 m.
  - On the nave, a hall or a corridor each shop has a storefront: a dark base, glass to 3 m between mullions, a door at
    the middle, a blank board above and a fascia to the ceiling.
  - Between shops are plaster partitions.
  - Inside are a counter along the back and shelving on the side walls (props).
- **The nave** rises to the eave less 0.5 m:
  - a gallery 3 m deep on both sides at 7 m, with its slab edge, glass guards and a back wall with blank panels;
  - iron columns along its edges every 5.4 m;
  - steel trusses across every 5.4 m;
  - a skylight down the middle (a `light` material and `skylight` anchors; the shell's roof over it is opaque, so the
    game decides the daylight);
  - globe pendants every 10.8 m.

**Validation:**
- all 63 spaces (48 shops, 14 halls, the nave) and all 11 entries reachable for the cat, in one connected piece;
- no vertex outside the shell's reservation;
- triangles: `lod0` 82,378, `lod1` 17,032, `collision` 15,808, props 2,728.

**For the game:**
- The shell's collision fills its interior zone with a solid block, which its generator makes. It must
  go where this interior stands.
- The shell's shopfront panes give way to the interior's, and the `host_opening`s cut its glass line.

## Pilot

The pilot is five interiors, judged by the owner before anything scales.

| Interior | From data | From rules |
|---|---|---|
| Powell Street Station (host none) | rooms, corridors and platforms on levels -3 to -1, 37 steps, escalators and lifts, entrances | depths, ceilings, columns, fare-gate lines, platform edges, tracks from the railway ways |
| Ferry Building (host landmark) | 57 rooms (stalls) and 28 walls and doors on levels 0 and 1 | the nave and skylight, the arcade, fitted to the landmark shell (built, above) |
| Conservatory of Flowers (host landmark) | one entrance | the dome gallery and wings, beds, paths and the pond, fitted to the shell; seen through glass, so `lod1` matters from outside |
| A church (host landmark) | none | nave, aisles, crossing, apse, pews, altar and choir loft on the shell's bays |
| Ghirardelli Square (hosts tile buildings or landmarks) | 1 to 4 level-tagged shops per building | plaza-level shop and restaurant rooms behind the plaza doors |

After the pilot comes tier (a): the roughly fifteen buildings with five or more mapped rooms or corridors. Then tier
(b), the rule-made ground floors in generated tiles.
