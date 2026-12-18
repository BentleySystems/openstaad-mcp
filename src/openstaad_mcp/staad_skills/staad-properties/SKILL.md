---
name: staad-properties
description: "Use when assigning section profiles, plate thickness, or materials; creating prismatic, tapered, composite, or user-table sections; or defining member/element specs (releases, truss, tension, compression, offsets), beta angles, attributes, or rigid links. Notes which calls raise vs return a status. Requires staad-core."
---

# STAAD.Pro Properties & Materials

## Instructions

- Define the shorthand once per script: `prop = staad.Property`

### Error Behaviour — Read Before Writing a Script

`staad.Property` functions fall into **three** groups. Getting this wrong is the most
common reason a generated script reports success while nothing changed.

| Group | Behaviour on failure | How to write the call |
| ----- | -------------------- | --------------------- |
| **Raises** (most `Create*`, all `Get*`, `AssignPlateThickness`, `AssignMaterialToMember/Plate/Solid`, `AssignElementSpecToPlate`, `AssignBetaAngle`, `DeleteMaterial`, `DeleteProperty`) | raises an `OsErrorBase` subclass, message formatted `[code] message` | call directly — `execute_code` surfaces the error |
| **Silent bool** (`AssignBeamProperty`, `AssignMemberSpecToBeam`, `RemovePropertyFromBeam`, `RemoveMaterialFromBeam`, `RemoveMember*SpecFromBeam`, `RemoveElement*SpecFromPlate`, `AddControlDependentRelation`, most `AddUPTProperty*`) | returns `False`, **never raises** | check the return value **and** verify with a getter |
| **Silent int/void** (`CreateMemberOffsetSpec`, `GetMemberSpecCode`, `Get*Count`, `SetMaterialName`, `SetPropertyUniqueID`, `IsStandardDatabaseSection`, `GetStandardSection*`) | returns the raw value / nothing | inspect the value yourself |

The raising group uses an internal code→exception lookup that **only covers known
codes**. An unrecognised negative code is swallowed and the function returns
normally with unpopulated values. Practical consequences:

- `GetMaterialProperty(name)` **never raises** — on failure it returns `(0.0, 0.0, 0.0, 0.0, 0.0)`. Use `GetMaterialPropertyEx(name)`, which does raise, or reject an all-zero `E`.
- `GetShapeCode(country, name)` raises for a recognised "profile not found" code but returns the raw negative integer for anything else — guard with **both** a `try/except Exception` and a `< 0` check.

See staad-errors → [ERROR_CODES.md](../staad-errors/assets/ERROR_CODES.md) for the
full code→class table. In the sandbox catch generic `Exception` — the typed
exception classes cannot be imported.

### Beam Sections from Database

```python
prop_id = prop.CreateBeamPropertyFromTable(countryCode, sectionName, typeSpec, v1, v2)   # raises if the section can't be created

if not prop.AssignBeamProperty(beam_ids, prop_id):   # returns False on failure — it does NOT raise
    print('AssignBeamProperty reported failure')
prop.AssignMaterialToMember("STEEL", beam_ids)  # re-assign material — AssignBeamProperty silently drops it, see Gotchas
```

**Country codes** (full table in the Reference section — PROPERTY_CODES.md):

| Code | Country    | Code | Country       |
| ---- | ---------- | ---- | ------------- |
| 1    | American   | 9    | German        |
| 2    | Australian | 10   | Indian        |
| 3    | British    | 11   | Japanese      |
| 4    | Canadian   | 12   | Russian       |
| 5    | Chinese    | 13   | South African |
| 7    | European   | 16   | Korean        |

**Type spec:**

| Code | Spec | Description             |
| ---- | ---- | ----------------------- |
| 0    | ST   | Standard single section |
| 2    | D    | Double                  |
| 5    | T    | Tee                     |
| 6    | CM   | Composite               |
| 7    | TC   | Top cover plate         |
| 8    | BC   | Bottom cover plate      |
| 9    | TB   | Top+bottom cover plates |

**Specialized shape creation:**

| Function                                                            | Shape                |
| ------------------------------------------------------------------- | -------------------- |
| `CreateAnglePropertyFromTable(country, name, spec, addSpec)`        | Angle (L)            |
| `CreateChannelPropertyFromTable(country, name, spec, addSpec)`      | Channel (C)          |
| `CreateTubePropertyFromTable(country, name, spec, v1, v2, v3)`      | Hollow rectangular   |
| `CreatePipePropertyFromTable(country, name, spec, v1, v2)`          | Hollow circular      |
| `CreateTeePropertyFromTable(country, name, spec)`                   | Tee (WT)             |
| `CreateWideFlangePropertyFromTable(country, name, spec, specsList)` | Wide flange extended |
| `CreateBeamPropertyFromTableEx(country, name, solidShapeType)`      | Solid/cable/plate-strip shapes (1=Plate Strip, 2=Solid Rect, 3=Solid Round, 4=Round, 5=Cable) — distinct from `CreateBeamPropertyFromTable`, not a newer replacement for it |

**Name helpers — CRITICAL validation workflow:**
Before calling `CreateBeamPropertyFromTable`, validate the section name exists in the database.
`GetShapeCode` **raises** for a recognised "profile not found" code and **returns a raw
negative integer** for any other failure, so handle both:

```python
try:
    code = prop.GetShapeCode(countryCode, sectionName)
except Exception as exc:
    code = -1
    print(f"GetShapeCode failed: {exc}")

if code < 0:
    print(f"Section '{sectionName}' not found in country {countryCode}")
else:
    staad_name = prop.GetSTAADProfileName(sectionName, countryCode)   # raises if there is no equivalent
    print(f"Valid section: {staad_name} (shape code {code})")
```

- `GetShapeCode(country, name)` → shape code integer (raises, or negative = not found)
- `GetPublishedProfileName(name, country)` → catalog name — **raises** when no equivalent exists
- `GetSTAADProfileName(name, country)` → STAAD internal name — **raises** when no equivalent exists
- `GetRecordForSection(country, name)` → record number within that country's section database table

### Prismatic Sections (User-Defined)

```python
prop_id = prop.CreatePrismaticRectangleProperty(depthY, depthZ)
prop_id = prop.CreatePrismaticCircleProperty(diameter)
prop_id = prop.CreatePrismaticTeeProperty(depth, flangeW, stemD, stemW)
prop_id = prop.CreatePrismaticTrapezoidalProperty(depth, topW, bottomW)
prop_id = prop.CreatePrismaticGeneralProperty([AX,AY,AZ,IX,IY,IZ,YD,ZD,YB,ZB])
```

### Tapered Sections

```python
prop_id = prop.CreateTaperedIProperty([depth_start, web_t, depth_end, top_w, top_t, btm_w, btm_t])
prop_id = prop.CreateTaperedTubeProperty(type, start_d, end_d, thickness)
# type: 0=Round, 1=Hex16, 2=Dodecag, 3=Oct, 4=Hex, 5=Square
```

### Plate Thickness

```python
# t: CURRENT SetInputUnits, converted to base for storage at creation time
# (verified: t=0.25 while input=Meter is stored as 9.8425 in). GetPlateThickness
# returns a FIXED base-unit value afterward, unaffected by later SetInputUnits calls.
thick_id = prop.CreatePlateThicknessProperty([t, t, t, t])  # list of 4 floats, one per node
prop.AssignPlateThickness(plate_ids, thick_id)
```

### Materials

**Units** (see staad-core → Units & Axis for the general rule): E/G/Fy/Fu and density are stress/unit-weight compound units, not MPa/GPa — live-verified example: entering steel `E=200000` unconverted under Meter+kN input units stores 200 MPa, not 200,000 MPa (1000× too soft, though internally self-consistent — G/E ratio still correct).

```python
# Create
prop.CreateIsotropicMaterialPropertiesEx(name, E, poisson, G, density, alpha, damping, fy, fu, ry, rt, fcu)  # preferred — adds yield/ultimate strength; CreateIsotropicMaterialProperties(name, E, poisson, G, density, alpha, damping) also available without strength values

# Convenience
prop.CreateIsotropicMaterialSteel(name, E, poisson, G, density, alpha, damping, fu, fy, rt, ry, is_physical)
prop.CreateIsotropicMaterialConcrete(name, E, poisson, G, density, alpha, damping, fc, physical)
prop.CreateIsotropicMaterialAluminum(name, E, poisson, G, density, alpha, damping, physical_flag)
prop.CreateIsotropicMaterialTimber(name, E, poisson, G, density, alpha, damping, physical_flag)

# Assign
prop.AssignMaterialToMember("STEEL", member_ids)
prop.AssignMaterialToPlate("CONCRETE", plate_ids)
prop.AssignMaterialToSolid("CONCRETE", solid_ids)

# Query (by material name) — all of these raise if the name/ID has no material
E, nu, density, alpha, damp, fy, fu, ry, rt, fcu = prop.GetMaterialPropertyEx("STEEL")  # 10 values, no shear modulus
E, nu, density, alpha, damp = prop.GetMaterialProperty("STEEL")  # base 5-tuple — returns all zeros instead of raising when the material is missing
name = prop.GetBeamMaterialName(beam_id)
name = prop.GetPlateMaterialName(plate_id)
name = prop.GetSolidMaterialName(solid_id)

# Remove / delete
prop.RemoveMaterialFromBeam(beam_id)
prop.RemoveMaterialFromPlate(plate_ids)      # int or list
prop.RemoveMaterialFromSolid(solid_ids)      # list
prop.DeleteMaterial("Q235")
```

**Isotropic material catalog (indexed by material number, not name)** — use `GetMaterialPropertyCount()`
to get the count for the enumeration loop below. It returns the size of the **FULL material list** (every
type combined: isotropic + 2D orthotropic + 3D orthotropic), zero-based, and it is the ONLY count that
matches the index space accepted by `GetIsotropicMaterialProperties`, `GetIsotropicMaterialPropertiesEx`,
`GetIsotropicMaterialPropertiesAssigned`, `GetOrthotropic2DMaterialProperties` and
`GetOrthotropic3DMaterialProperties`. `GetIsotropicMaterialCount()` / `GetOrthotropic2DMaterialCount()` /
`GetOrthotropic3DMaterialCount()` only count materials of THAT one type — useful to know how many of a
type exist, but do NOT bound this index; looping `range(GetIsotropicMaterialCount())` silently reads the
wrong (or a different-type) catalog entry once the model has more than one material type. This index is
also a **catalog/table position**, **not a beam/member ID** — calling
`GetIsotropicMaterialProperties(beam_id)` does not raise or error, it just silently returns the unrelated
catalog entry at that index. Use `GetBeamMaterialName(beam_id)` to query a member's actual material:
```python
material_count = prop.GetMaterialPropertyCount()   # zero-based, FULL material list (all types)
for i in range(material_count):
    try:
        # preferred — adds strength values; GetIsotropicMaterialProperties(i) also available for just the base 7-tuple
        name, E, poisson, G, density, alpha, damp, fy, fu, ry, rt, fcu = prop.GetIsotropicMaterialPropertiesEx(i)
    except Exception:
        continue  # material i is not isotropic (could be 2D/3D orthotropic instead)
    # ...Assigned variant also leads with the name and ends with a bool
    name, E, poisson, G, density, alpha, damp, is_assigned = prop.GetIsotropicMaterialPropertiesAssigned(i)

beam_count = prop.GetIsotropicMaterialAssignedBeamCount(name)
beam_ids   = prop.GetIsotropicMaterialAssignedBeamList(name)
plate_count = prop.GetIsotropicMaterialAssignedPlateCount(name)
plate_ids  = prop.GetIsotropicMaterialAssignedPlateList(name)
solid_count = prop.GetIsotropicMaterialAssignedSolidCount(name)
solid_ids  = prop.GetIsotropicMaterialAssignedSolidList(name)

# Material type is keyed by NAME, not by catalog index
mat_type = prop.GetTypeForIsotropicMaterial("STEEL")     # e.g. steel/concrete/aluminum/timber type code
prop.SetTypeToIsotropicMaterial("STEEL", mat_type)
```

**Orthotropic materials** (2D for plates, 3D for solids) — same 6-value tuple shape as isotropic, no
material name. `material_no` is zero-based over the same FULL material list as above (see
`GetMaterialPropertyCount()`) — NOT bounded by `GetOrthotropic2DMaterialCount()` /
`GetOrthotropic3DMaterialCount()`, which only count materials of that one orthotropic type:
```python
material_count = prop.GetMaterialPropertyCount()
for material_no in range(material_count):
    try:
        E, poisson, G, density, alpha, damp = prop.GetOrthotropic2DMaterialProperties(material_no)
    except Exception:
        continue  # material_no is not 2D orthotropic

    try:
        E, poisson, G, density, alpha, damp = prop.GetOrthotropic3DMaterialProperties(material_no)
    except Exception:
        continue  # material_no is not 3D orthotropic
```

### Beta Angle (Local Axis Rotation)

```python
prop.AssignBetaAngle(beam_ids, angle_degrees)
angle = prop.GetBetaAngle(beam_id)
```

### Member Specs

Call `AssignMemberSpecToBeam` directly after `CreateMember*Spec()` — no `UpdateStructure()` or
other setup step is needed between them (verified live: adding one only costs 8-36s of extra
latency, vs <0.1s normally, and has correlated with the STAAD.Pro instance becoming unreachable).

Verify the result with `prop.GetMemberSpecCode(beam_id)` (see the table under Section/Database
Introspection) — this is the source of truth for whether the assignment took effect;
`AssignMemberSpecToBeam`'s own boolean return has been observed to say `False` on calls that
actually succeeded.

```python
# Releases
rel_id = prop.CreateMemberReleaseSpec(end, dofValues, springConstants)
# end: 0=start, 1=end; dofValues: [FX,FY,FZ,MX,MY,MZ] → 0=fixed, 1=released
prop.AssignMemberSpecToBeam(beam_ids, rel_id)

# Special member types
truss_id = prop.CreateMemberTrussSpec()
tens_id  = prop.CreateMemberTensionSpec()
comp_id  = prop.CreateMemberCompressionSpec()
cable_id = prop.CreateMemberCableSpecEx(tension_or_length, value, tension_end_node_indicator=0, self_weight_factor_x=1.0, self_weight_factor_y=1.0, self_weight_factor_z=1.0)  # preferred — CreateMemberCableSpec(tension_or_length, value) also available without the advanced-analysis params
inact_id = prop.CreateMemberInactiveSpec()
prop.AssignMemberSpecToBeam(beam_ids, comp_id)
prop.GetMemberSpecCode(beam_ids[0])  # source of truth for whether the assignment took effect

# Offset (start=0/end=1 location, wrt Global=0/Local=1 axis)
off_id = prop.CreateMemberOffsetSpec(location, wrtAxis, dx, dy, dz)   # returns the raw code, never raises — treat <= 0 as failure
prop.AssignMemberSpecToBeam(beam_ids, off_id)
```

A member can only hold one of truss/tension/compression/cable at a time. To switch a member from
one to another (e.g. compression → tension), remove the existing spec first
(`RemoveMemberCompressionSpecFromBeam`), then assign the new one — assigning tension while
compression is still active on the same member is silently rejected.

Removing a spec from a beam (each returns `bool`, symmetric to the `Create*` above). Confirm the
result with `GetMemberSpecCode(beam_id)` (expect `-1`) — same as assignment, this is the
reliable check; the return value here has been observed to say `False` even when the spec was
actually removed:
```python
prop.RemoveMemberOffsetSpecFromBeam(beam_id, location)      # location: 0=start, 1=end
prop.RemoveMemberTrussSpecFromBeam(beam_id)
prop.RemoveMemberTensionSpecFromBeam(beam_id)
prop.RemoveMemberCompressionSpecFromBeam(beam_id)
prop.RemoveMemberCableSpecFromBeam(beam_id, tension_or_length)
prop.RemoveMemberInactiveSpecFromBeam(beam_id)
```

Partial release (fractional stiffness instead of a full release) and querying an existing release:
```python
partial_id = prop.CreateMemberPartialReleaseSpec(location, dofRelease, factor)  # dofRelease: [FX,FY,FZ] 0/1; factor: 0.0-1.0 per DOF
prop.AssignMemberSpecToBeam(beam_ids, partial_id)
dofs, springs = prop.GetMemberReleaseSpecEx(beam_id, location)  # location: 0=start, 1=end
releases, springs = prop.GetMemberReleaseSpec(beam_id, location)  # older non-Ex form, same location convention
```

### Element (Plate) Specs
Verified live against a real model — `AssignElementSpecToPlate` accepts a single plate ID or a list:
```python
spec_id = prop.CreateElementPlaneStressSpec()          # spec_id can be 0 — don't treat 0 as failure
prop.AssignElementSpecToPlate(plate_ids, spec_id)      # plate_ids: int or list

spec_id = prop.CreateElementIgnoreInplaneRotnSpec()
prop.AssignElementSpecToPlate(plate_ids, spec_id)

node_rel_id = prop.CreateElementNodeReleaseSpec(node_id, dofRelease)  # dofRelease: [FX,FY,FZ,MX,MY,MZ] 0/1
prop.AssignElementSpecToPlate(plate_ids, node_rel_id)

# Removal
prop.RemoveElementPlaneStressSpecFromPlate(plate_id)
prop.RemoveElementNodeReleaseSpecFromPlate(plate_id, node_id)
```

### Element Offset Specs
```python
off_id = prop.CreateElementOffsetSpec(direction, nodeIndex, dx, dy, dz)  # direction: 0=Local, 1=Global; nodeIndex: 1-4
prop.AssignElementSpecToPlate(plate_ids, off_id)

z_off_id = prop.CreateElementLocalZOffsetSpec(node1Z, node2Z, node3Z, node4Z)  # one Z-offset value per plate node

count = prop.GetElementOffsetSpecCount()
direction, dx, dy, dz = prop.GetElementOffSetSpec(plate_id, nodeIndex)
dx, dy, dz = prop.GetElementLocalOffset(plate_id, nodeIndex)
```

### User Provided Tables (UPT)
For custom (non-database) section catalogs:
```python
table_id = prop.CreateUPTTable(table_type)   # 1=WideFlange, 2=Channel, 3=Angle, 4=DoubleAngle,
                                              # 5=Tee, 6=Pipe, 7=Tube, 8=General, 9=Isection, 10=Prismatic
prop.AddUPTPropertyWIDEFLANGE(table_id, name, area, depth, webThk, flangeW, flangeThk, torsConst, Iy, Iz, shearAy, shearAz)
# AddUPTProperty<SHAPE> exists per table_type (CHANNEL, ANGLE, TEE, PIPE, TUBE, GENERAL, ISECTION, PRISMATIC, ...)

sec_id = prop.CreatePropertyFromUserTable(sectionName, table_id)   # raises if the section isn't in that table
if not prop.AssignBeamProperty(beam_ids, sec_id):
    print('AssignBeamProperty reported failure')

count  = prop.GetUserProvidedTableCount()
ids    = prop.GetUserProvidedTableList()
prop.RemoveUPTTable(table_id)
```

### Member/Element Attributes (Named Metadata)
Arbitrary string tags on members/elements, independent of any physical property:
```python
prop.CreateMemberAttribute(attributeName, value)
prop.AssignMemberAttribute(attributeName, value, member_ids)  # int or list
prop.DeleteMemberAttribute(attributeName, value)
```

Querying attributes — two independent approaches. There is no member/element-scoped
`Create*Attribute`/`Assign*Attribute`/`Delete*Attribute` family for plates/solids — only the
member variants above exist; elements only get a read-only lookup:
```python
# By name+value pair (find everything tagged with a specific attribute/value)
count     = prop.GetMemberCountByAttribute("MEMBTYPE", "BRACE")
member_ids = prop.GetMemberListByAttribute("MEMBTYPE", "BRACE")
element_ids = prop.GetElementListByAttribute("MEMBTYPE", "BRACE")   # no GetElementCountByAttribute counterpart exists — len() the returned list instead
prop.RemoveAttribute("MEMBTYPE", "BRACE", member_ids)  # int or list

# By member/beam ID (find every attribute tagged on one member)
attr_count = prop.GetAssignedAttributeCount(beam_id)
attribute_name, str_value = prop.GetAssignedAttributeByIndex(attr_count - 1)  # 0-based index

# Whole-model listing (member attributes only — no element equivalent)
count = prop.GetMemberAttributeCount()
names, values, count = prop.GetMemberAttributeList()
```
Also available, index-based rather than name-based: `GetMemberCountByAttributeIndex(index)` / `GetMemberListByAttributeIndex(index)`.

### Member Fire Proofing
```python
spec_id = prop.CreateMemberFireProofingSpec(fire_proof_type, thickness_value, density)  # type: 1=BFP Block, 2=CFP Contour
prop.AssignMemberSpecToBeam(beam_ids, spec_id)
prop.RemoveMemberFireProofingSpecFromBeam(beam_id)

count = prop.GetFireProofedBeamCount()
beam_ids = prop.GetFireProofedBeamList()
fire_proof_type, thickness, density = prop.GetFireProofDataForBeam(beam_id)

spec_count = prop.GetFireProofingSpecCount()
fire_proof_type, thickness, density, assigned_count = prop.GetFireProofingSpecDetails(index)  # 1-based index
assigned_count = prop.GetFireProofingSpecAssignedBeamCount(index)
assigned_beams = prop.GetFireProofingSpecAssignedBeamList(index)
```

### UPT — Additional Shape Types & Section Queries
Each shape family has its own `AddUPTProperty<SHAPE>` with shape-specific parameters (cross-section area, depth, flange/web thickness, etc. — see the function's own signature for the exact list):
```python
prop.AddUPTPropertyWIDEFLANGE(table_id, name, area, depth, webThk, flangeW, flangeThk, torsConst, Iy, Iz, shearAy, shearAz)
prop.AddUPTPropertyCHANNEL(table_id, name, area, depth, webThk, flangeW, flangeThk, torsConst, Iy, Iz, cz, shearAy, shearAz)
prop.AddUPTPropertyANGLE(table_id, name, depth, width, flangeThk, radiusOfGyration, shearAy, shearAz)
prop.AddUPTPropertyDOUBLEANGLE(table_id, name, depth, width, flangeThk, spacing, torsConst, Iy, Iz, cz, shearAy, shearAz)
prop.AddUPTPropertyTEE(table_id, name, area, depth, flangeW, flangeThk, webThk, torsConst, Iy, Iz, cz, shearAy, shearAz)
prop.AddUPTPropertyPIPE(table_id, name, outerDiameter, innerDiameter, shearAy, shearAz)
prop.AddUPTPropertyTUBE(table_id, name, area, depth, flangeW, flangeThk, torsConst, Iy, Iz, shearAy, shearAz)
prop.AddUPTPropertyISECTION(table_id, name, dww, tww, dww1, bff, tff, bff1, tff1, ayf, azf, xif)  # tapered I-shape, distinct start/end flanges
prop.AddUPTPropertyPRISMATIC(table_id, name, area, torsConst, Iy, Iz, shearAy, shearAz, depthY, depthZ)
# AddUPTPropertyGENERAL and AddUPTPropertyWIDEFLANGECOMPOSITE/WIDEFLANGEUNEQUAL follow the same per-shape parameter pattern
prop.AddUPTPropertyWIDEFLANGEUNEQUAL(table_id, name, profile_spec_list)  # asymmetric wide-flange, all dimensions in one list

prop.RemovePropertyFromUPTTable(table_id, section_name)
```

CFST composite properties can also be built from UPT Tube/Pipe sections via
`CreateTubePropertyFromUPTTableComposite` / `CreatePipePropertyFromUPTTableComposite` — see the CFST block
under Niche/advanced creation functions below (signature and arg-order trap noted there).

Querying sections within a UPT table:
```python
count = prop.GetUserProvidedTableSectionCount(table_id)
names = prop.GetUserProvidedTableSectionList(table_id)
section_type, prop_values = prop.GetUserProvidedTableSectionProperties(table_id, section_name)  # section_type code + float list, meaning depends on shape (WideFlange/Channel/Angle/etc.)
prop_count = prop.GetUserProvidedTableSectionPropertyCount(table_id, section_name)
section_type = prop.GetUserProvidedTableSectionType(table_id, section_name)
table_no = prop.GetUserProvidedTableNo(beam_id)   # UPT table number a beam's section belongs to
```

### Section/Database Introspection
```python
country_code = prop.GetCountryTableNo(beam_id)
table_no     = prop.GetSectionTableNo(beam_id)
prop_type_no = prop.GetBeamSectionPropertyTypeNo(beam_id)   # e.g. 610=BEAM ST, 630=CHANNEL ST, 640=ANGLE ST — see PROPERTY_CODES.md "Section Property Type Numbers" for the full table
alpha_rad    = prop.GetAlphaAngleForSection(section_property_id)   # angle between principal and geometric axis
cy, cz       = prop.GetCentroidLocationForSection(section_property_id)
section_type, prop_values = prop.GetBeamSectionPropertyValuesEx(beam_id)  # float list, meaning keyed by prop_type_no — per-type parameter order: PROPERTY_CODES.md "Section Property Type Numbers"

is_standard  = prop.IsStandardDatabaseSection(section_property_id)  # False for UPT/prismatic/tapered sections
db_name      = prop.GetStandardSectionDatabaseName(section_property_id)   # empty string if not a standard-database section
table_name   = prop.GetStandardSectionTableName(section_property_id)
section_name = prop.GetStandardSectionName(section_property_id)
folder       = prop.GetStandardProfileDBFolder()          # currently configured profile DB folder
default_folder = prop.GetDefaultStandardProfileDBFolder() # factory-default profile DB folder
```
`prop.SetStandardProfileDBFolder(...)` is **blocked in the sandbox** — it repoints STAAD.Pro at a different profile database, which configures the application rather than the model. Change it in the STAAD.Pro UI instead.
```python
ref_no       = prop.GetBeamSectionPropertyRefNo(beam_id)      # section property reference number for a beam
country      = prop.GetSectionPropertyCountry(sec_ref_no)
width, depth, ax, ay, az, ix, iy, iz, tf, tw = prop.GetSectionPropertyValues(section_property_id)
prop_type, values = prop.GetSectionPropertyValuesEx(section_property_id)                     # general section, float list keyed by prop_type — per-type parameter order: PROPERTY_CODES.md "Section Property Type Numbers"
value_count = prop.GetCountofSectionPropertyValuesEx()   # takes NO args — returns buffer capacity, not the per-section value count
member_spec_code = prop.GetMemberSpecCode(member_id)   # 0=Truss,1=Tension-only,2=Compression-only,3=Cable-only,4=Joist,-1=Other
```
`GetCountryTableNo`/`GetSectionTableNo` return `0` for sections not sourced from a country database (prismatic, tapered, UPT) — this is expected, not an error.

### Misc
```python
prop.DeleteProperty(property_id)
prop.DeleteMemberSpec(spec_id)
prop.DeleteMemberReleaseSpec(beam_id, release_location)  # 0=start, 1=end
prop.RemoveMemberReleaseSpecFromBeam(beam_id, release_location)  # bool variant of the above
prop.RemovePropertyFromBeam(beam_id)
prop.RemovePropertyFromPlate(plate_id)
prop.RemoveAllElementNodeReleaseSpec()
prop.RemoveAllElementOffsetSpec()
prop.RemoveElementIgnoreInplaneRotnSpecFromPlate(plate_id)

prop.SetMaterialName(material_name)   # sets the DEFAULT material for the next section-property creation call (e.g. CreateBeamPropertyFromTable*) — does NOT assign to an already-selected/existing beam/plate/solid; use AssignMaterialToMember/Plate/Solid for that
prop.GetPropertyUniqueID(property_number)
prop.SetPropertyUniqueID(property_number, unique_id_str)

count = prop.GetInactiveMemberCount()
beam_ids = prop.GetInactiveMemberList()

spec_id = prop.CreateMemberIgnoreStiffSpec()
prop.RemoveMemberIgnoreStiffSpecFromBeam(beam_id)

# Member/element global vs local offsets (query-only; complements CreateMemberOffsetSpec/CreateElementOffsetSpec above)
dx, dy, dz = prop.GetMemberGlobalOffSet(beam_id, position)  # position: 0=start, 1=end
dx, dy, dz = prop.GetMemberLocalOffSet(beam_id, position)
dx, dy, dz = prop.GetElementGlobalOffSet(plate_id, node_index)
name = prop.GetElementMaterialName(element_id)  # for plate/solid element IDs — raises for an ID with no material (use GetBeamMaterialName for beams)

prop.UpdatePropertiesToDesignSection()   # commits SELECT MEMBER design results as new fixed section properties

# Niche/advanced creation functions (each mirrors CreateBeamPropertyFromTable's country/name/spec pattern)
prop.CreateAssignProfileProperty(profile_type)   # 0=Angle,1=DoubleAngle,2=Beam,3=Column,4=Channel — "assign profile" (no fixed properties, evaluated per-country at analysis time)
prop.CreateBeamPropertyFromTableComposite(country_code, section_name, spec_type, additional_spec_list)          # composite deck sections (spec_type -1 to 12, e.g. 6=CM)
prop.CreateBeamPropertyFromTableWithCoverPlates(country_code, section_name, spec_type, additional_spec_list)    # cover-plated sections (spec_type 7=TC, 8=BC, 9=TB)

# CFST (Concrete Filled Steel Tube/Pipe) composite sections — THREE section sources, NOT interchangeable; what the user names decides the variant
# (full decision rule, error signatures and validation workflow: see the CFST Gotcha):
#   "<Country> Legacy" (e.g. "American Legacy")  → LEGACY country tables → integer country_code (American Legacy=1, Indian Legacy=10, … PROPERTY_CODES.md)
#   any catalog label with a parenthesised suffix (e.g. "US (AISC 2023)", "India (IS 2023)", "Tata Structura (2024)", "Australia Cold Formed (OneSteel)") → STANDARD .DB3 catalog → string database_name = label + ".DB3"
#   a section added to the model's own UPT table (AddUPTPropertyTUBE/AddUPTPropertyPIPE) → UPT variant → integer table_id of that UPT table
# core_material_name = existing infill material, e.g. "CONCRETE". Legacy/Standard pack the composite spec as additional_spec_list = [MR modular ratio, method 1=CS (compressive strength)/2=EQ (elastic modulus), include_MR 0/1]; the UPT variant takes the SAME three values as flat args in a DIFFERENT order: (spec_method, include_MR, MR)
prop.CreateTubePropertyFromTableComposite(country_code, section_name, spec_type, additional_spec_list, core_material_name, th, wt, dt)  # rectangular HSS/Tube; spec_type 6=CM table, -1=user-defined (then th/wt/dt, else pass 0.0) — e.g. American Legacy HSS: (1, "HSST22X22X0.875", 6, [10.0, 2, 1], "CONCRETE", 0.0, 0.0, 0.0)
prop.CreatePipePropertyFromTableComposite(country_code, section_name, spec_type, additional_spec_list, core_material_name, od, idia)    # round HSS/Pipe (CHS); spec_type 6 or -1 (then outside/inside dia, else pass 0.0) — e.g. Indian Legacy: (10, "PIP213L", 6, [9.2, 2, 1], "CONCRETE", 0.0, 0.0)
prop.CreateTubePropertyFromStandardTableComposite(database_name, table_name, section_name, 6, additional_spec_list, core_material_name)  # spec_type must be 6, no user-defined mode — e.g. ("US (AISC 2023).DB3", "HSS Rectangle", "HSS24X12X.750", 6, [9.2, 1, 0], "CONCRETE") or ("India (IS 2023).DB3", "RHS", "RHS 50x25x2.9", 6, [10.0, 2, 1], "CONCRETE")
prop.CreatePipePropertyFromStandardTableComposite(database_name, table_name, section_name, 6, additional_spec_list, core_material_name)  # as above — e.g. (..., "HSS ROUND", "HSS20X.500", ...)
prop.CreateTubePropertyFromUPTTableComposite(table_id, section_name, core_material_name, spec_method, include_MR, MR)  # UPT Tube section; include_MR/MR only used when spec_method=2 (EQ) — e.g. (2, "UPT_TUBE_CM_1", "CONCRETE", 2, 1, 9.2)
prop.CreatePipePropertyFromUPTTableComposite(table_id, section_name, core_material_name, spec_method, include_MR, MR)  # UPT Pipe section — e.g. (2, "UPT_PIPE_CM_1", "CONCRETE", 2, 1, 9.2)
prop.CreateParametricSurfaceThicknessProperty(node_thickness_list)  # per-node thickness for parametric (non-planar) surfaces
table_id = prop.CreateUPTTableEx(table_ref_id, table_type)   # explicit table number ID instead of auto-assigned (table_type: 1=WideFlange, 2=Channel, 3=Angle, ... see CreateUPTTable)
sec_id = prop.CreatePropertyFromUPTTable(table_reference_id, section_name)  # alt UPT-scoped variant of CreatePropertyFromUserTable
prop.AddControlDependentRelation(control_node, dependent_nodes, dofRelease)  # control/dependent joint (rigid link) specification
prop.DeleteAllControlDependentRelations()
boundary_z, boundary_y = prop.GetUptGeneralProfileBoundaryPoints(table_reference_id, section_name)
point_count = prop.GetUptGeneralProfilePointsCount(table_reference_id, section_name)
stress_z, stress_y = prop.GetUptGeneralStressLocationPoints(table_reference_id, section_name)
```

### Querying

| Function                                  | Returns                          |
| ----------------------------------------- | --------------------------------- |
| `GetSectionPropertyCount()`               | total section properties         |
| `GetSectionPropertyList()`                | list of property IDs             |
| `GetSectionPropertyName(sid)`             | section name string              |
| `GetSectionPropertyType(sid)`             | section type code                |
| `GetSectionPropertyAssignedBeamList(sid)` | beams using that section         |
| `GetSectionPropertyAssignedBeamCount(sid)`| count of beams using that section|
| `GetBeamSectionName(bid)`                 | section name for beam            |
| `GetBeamSectionDisplayName(bid)`          | display-formatted section name   |
| `GetBeamProperty(bid)`                    | `(w, d, AX, AY, AZ, IZ, IY, IX)` |
| `GetBeamPropertyAll(bid)`                 | adds `tf, tw` to above           |
| `GetBeamConstants(bid)`                   | `(E, poisson, density, alpha, damp)` |
| `GetPlateThickness(pid)`                  | list of 4 floats                 |
| `GetThicknessPropertyCount()`             | total thickness properties       |
| `GetThicknessPropertyList()`              | list of thickness property IDs   |
| `GetThicknessPropertyValues(tid)`         | list of 4 floats for that ID     |
| `GetPlateSectionPropertyRefNo(pid)`       | assigned thickness/property ID for a plate |
| `GetThicknessPropertyAssignedPlateCount(tid)` | count of plates using that thickness ID |
| `GetThicknessPropertyAssignedPlateList(tid)`  | plate IDs using that thickness ID |

## Examples

- [assign-beam-sections.py](./references/assign-beam-sections.py) — create and assign a W-section
- [assign-plate-thickness.py](./references/assign-plate-thickness.py) — assign plate thickness
- [create-floor-plates.py](./references/create-floor-plates.py) — create plates and assign thickness
- [assign-element-specs.py](./references/assign-element-specs.py) — create and assign element plane-stress and offset specs

## Gotchas

- `CreatePlateThicknessProperty` takes a **list of 4 floats**, one value per corner — not a single scalar
- `AssignBeamProperty` returns a plain `bool` and **never raises** — a failed assignment looks identical to a no-op unless you check the return value and confirm with `GetBeamSectionName(bid)`. The same applies to `AssignMemberSpecToBeam`, `RemovePropertyFromBeam`, `RemoveMaterialFromBeam`, the `RemoveMember*SpecFromBeam`/`RemoveElement*SpecFromPlate` family, `AddControlDependentRelation`, and most `AddUPTProperty*` functions
- Always retrieve actual IDs via `GetBeamList()` / `GetPlateList()` before assigning — never assume IDs start at 1
- **CFST composite: the legacy (`...FromTableComposite`), standard (`...FromStandardTableComposite`) and UPT (`...FromUPTTableComposite`) variants read three DIFFERENT section sources** — a section name usually exists in only one of them, and what the user names decides the variant. Never mix identifiers across the three systems:
  - **Decision rule**: label contains "Legacy" (e.g. "American Legacy", "Indian Legacy" — STAAD.Pro's UI labels for the legacy country tables) → legacy variant with the matching integer `country_code` (American Legacy=1, British Legacy=3, Indian Legacy=10, … see PROPERTY_CODES.md). Label has a parenthesised suffix (standard body/year or manufacturer edition — e.g. "US (AISC 2023)", "India (IS 2023)", "Tata Structura (2024)", "Jindal (2025)", "SAIL (2024)", "Australia Cold Formed (OneSteel)"; verified against the installed profile folder) or ends in ".DB3" → standard variant with `database_name` = the exact label + `".DB3"`. Do NOT map a catalog's country word to a legacy `country_code` — "India (IS 2023)" is not country 10. The user references their own/user-defined/UPT section (one added via `AddUPTPropertyTUBE`/`AddUPTPropertyPIPE`, not a database section) → UPT variant with that table's integer `table_id`. If the user gave no database at all: check the model's existing sections (`IsStandardDatabaseSection(sid)`; when `True`, `GetStandardSectionDatabaseName(sid)`/`GetStandardSectionTableName(sid)` return the exact strings to pass) → standard variant; otherwise validate the section name with `GetShapeCode` against the likely country → legacy variant.
  - **Legacy variant** (`CreateTubePropertyFromTableComposite` / `CreatePipePropertyFromTableComposite`): integer `country_code` plus the legacy section names used by every other `Create*PropertyFromTable` function (e.g. American `"HSST22X22X0.875"`, Indian `"TUB25252.6"`/`"PIP213L"`). Validate the name with `GetShapeCode(country_code, name)` before creating. This is the ONLY variant with a user-defined mode (`spec_type=-1` + explicit TH/WT/DT or OD/ID). Confirmed live (2026-12-04): `GetShapeCode(1, "HSST22X22X0.875")` resolves the American Legacy section and the code-block example creates successfully.
  - **Standard variant** (`CreateTubePropertyFromStandardTableComposite` / `CreatePipePropertyFromStandardTableComposite`): `.DB3` catalogs under `GetStandardProfileDBFolder()` — all-string identifiers, and `table_name`/`section_name` must match the section browser exactly, spaces included (e.g. `"HSS Rectangle"`/`"HSS ROUND"`, `"RHS"`, `"RHS 50x25x2.9"`). `spec_type` must be `6`; no user-defined mode. There is **no API to enumerate** standard-database names, tables or sections. Both code-block examples confirmed live (2026-12-04).
  - **`GetShapeCode`/`GetSTAADProfileName`/`GetPublishedProfileName` know ONLY the legacy country tables.** Calling them with a standard-catalog section name raises `[-1] General error` — confirmed live (2026-12-04): `GetShapeCode(10, "RHS 50x25x2.9")` and `GetShapeCode(1, "HSS24X12X.750")` both raise it while those sections create fine through the Standard variant. The error means "not a legacy section", NOT "section doesn't exist". Never use them to validate a standard-database request, and never conclude from their failure that the section is invalid.
  - **`OsProfileDataNotFound: [-6005] Profile data not found` from the Standard variant means wrong identifiers, not a missing section.** With a "… Legacy" label or a legacy-style section name you picked the wrong system — retry with the legacy variant (confirmed live 2026-12-04: passing "American Legacy" as `database_name` with a valid section name raises exactly this). With a genuine standard-catalog label, the strings are misspelled — ask the user for the exact spelling from STAAD.Pro's section database browser instead of retrying guesses.
  - **UPT variant** (`CreateTubePropertyFromUPTTableComposite` / `CreatePipePropertyFromUPTTableComposite`): sources the steel shell from a section added to the model's own UPT Tube/Pipe table (`AddUPTPropertyTUBE`/`AddUPTPropertyPIPE`) — integer `table_id` plus the exact `section_name` it was added under. Validate the name with `GetUserProvidedTableSectionList(table_id)` before creating. Takes the composite spec as **flat args in a DIFFERENT order** than the other variants' `additional_spec_list` — the list variants pack `[MR, method, include_MR]`, the UPT variants take `(spec_method, include_MR, MR)` as separate trailing parameters. Like `CreatePropertyFromUPTTable`, they raise on failure (including on a `0` return) and never return `0` as a sentinel. Confirmed live (2026-12-08): both code-block examples create successfully (int property IDs; `GetSectionPropertyType` returns 705 tube / 704 pipe), `spec_method=1` (CS) also creates, and a nonexistent `section_name` raises `OsErrorBase: [-1] Unable to create tube property from User Provided Table (UPT) composite.` instead of returning `0`.
- `GetMemberDesignSectionName(bid)` (on `staad.Output`, not `staad.Property`) raises an error when results are unavailable — use `prop.GetSectionPropertyName` for pre-analysis lookup
- Built-in material names: `"STEEL"`, `"CONCRETE"`, `"ALUMINUM"` — case-sensitive
- `CreateElementPlaneStressSpec()`/`CreateElementIgnoreInplaneRotnSpec()` can return spec ID `0` on success — don't treat `0` as a failure code for these (unlike most other `Create*` functions where `0` means failure)
- After `CreateElementOffsetSpec` + `AssignElementSpecToPlate`, `GetElementOffsetSpecCount()` correctly reflects the new spec, but `GetElementLocalOffset()`/`GetElementOffSetSpec()` were observed still returning `(0.0, 0.0, 0.0)` in testing — verify offset specs via `GetElementOffsetSpecCount()` rather than assuming the per-node getters immediately reflect an assignment
- `GetBeamProperty(bid)`/`GetBeamPropertyAll(bid)` **raise** `OsError [-1] General error` for a beam with no section property assigned. Two ways to find beams missing a property: (1) per-beam, wrap the call in `try/except Exception`; (2) bulk, diff `GetBeamList()` against the union of `GetSectionPropertyAssignedBeamList(sid)` over all `GetSectionPropertyList()` IDs — avoids one exception per beam
- `GetBeamSectionName(bid)`, `GetBeamSectionDisplayName(bid)`, `GetBeamMaterialName(bid)`, `GetPlateMaterialName(pid)`, `GetSolidMaterialName(sid)` and `GetElementMaterialName(eid)` all **raise** when the underlying call yields an empty string — none of them return `""`. Wrap them in `try/except Exception` when scanning a model that may contain unassigned entities
- `GetMaterialProperty(name)` is the one getter that **fails silently**: an unknown material yields `(0.0, 0.0, 0.0, 0.0, 0.0)` rather than an exception. Prefer `GetMaterialPropertyEx(name)`, which raises
- `GetMaterialPropertyEx(name)` returns **10** values `(E, poisson, density, alpha, damping, fy, fu, ry, rt, fcu)` — there is **no shear modulus** in this tuple, unlike `GetIsotropicMaterialPropertiesEx(i)` which returns 12 values starting with the material name and including `G`
- `GetTypeForIsotropicMaterial`/`SetTypeToIsotropicMaterial` take the material **name**, not the catalog index used by `GetIsotropicMaterialProperties*`. Type codes: `1=steel, 2=concrete, 3=aluminum, 4=timber`
- `SetMaterialName(material_name)` does **not** assign a material to a beam/plate/solid selected via `SelectBeam`/etc. — it only sets a default consumed by the NEXT `CreateBeamPropertyFromTable`-family call. Use `AssignMaterialToMember`/`AssignMaterialToPlate`/`AssignMaterialToSolid` to assign a material to existing elements
- `GetIsotropicMaterialPropertiesAssigned(i)` returns **8** values leading with the material name and ending with a `bool` — `(name, E, poisson, G, density, alpha, damping, is_assigned)`
- **`AssignBeamProperty` (via `CreateBeamPropertyFromTable`/etc.) silently drops the beam's existing material assignment** — it does not raise or warn. The member is left with no material, which only surfaces later as an analysis error (`ELASTIC MODULUS (E) NOT ENTERED FOR MEMBER/ELEMENT/SOLID NO. n`). Always call `prop.AssignMaterialToMember("STEEL", beam_ids)` again immediately after reassigning a section
- `GetIsotropicMaterialProperties(i)`/`GetIsotropicMaterialPropertiesEx(i)` take a **material catalog index**, not a beam/member ID — passing a member ID silently returns a plausible-looking but unrelated material entry instead of erroring. Use `GetBeamMaterialName(beam_id)` to look up a member's material by ID
- `CreateBeamPropertyFromTable`, `CreateAnglePropertyFromTable`, `CreatePropertyFromUserTable`, `CreatePropertyFromUPTTable`, `CreateTubePropertyFromUPTTableComposite`, `CreatePipePropertyFromUPTTableComposite` and the `CreatePrismatic*`/`CreateTapered*` family **raise** when creation fails — they never return `0` as a failure sentinel, so do not write `if prop_id == 0:` guards around them
- The internal error-code lookup only raises for **known** codes; an unrecognised negative code is swallowed and the call returns with unpopulated output values. Sanity-check suspicious results (all-zero properties, empty lists) rather than trusting "no exception" as proof of success
