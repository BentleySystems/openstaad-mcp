# STAAD.Pro Property Codes Reference

## Country Codes (CreateBeamPropertyFromTable)

These integer codes identify the **legacy country section tables** — the databases STAAD.Pro's UI lists
with a "Legacy" suffix (e.g. code 1 = "American Legacy", code 10 = "Indian Legacy"; confirmed live
2026-12-04: `GetShapeCode(1, "HSST22X22X0.875")` resolves an American Legacy section). When a user names a
"… Legacy" database, use the matching code below with the legacy `Create*PropertyFromTable*` functions —
never pass the label as a standard-database (`.DB3`) name string.

| Code | Country       |
| ---- | ------------- |
| 1    | American      |
| 2    | Australian    |
| 3    | British       |
| 4    | Canadian      |
| 5    | Chinese       |
| 6    | Dutch         |
| 7    | European      |
| 8    | French        |
| 9    | German        |
| 10   | Indian        |
| 11   | Japanese      |
| 12   | Russian       |
| 13   | South African |
| 14   | Spanish       |
| 15   | Venezuelan    |
| 16   | Korean        |

## Spec Type Codes (CreateBeamPropertyFromTable)

| Value | Spec | Description                 |
| ----- | ---- | --------------------------- |
| 0     | ST   | Single standard section     |
| 2     | D    | Double profile              |
| 5     | T    | Tee cut from I-section      |
| 6     | CM   | Composite                   |
| 7     | TC   | Top cover plate             |
| 8     | BC   | Bottom cover plate          |
| 9     | TB   | Top and bottom cover plates |

## Angle Specification Type Codes (CreateAnglePropertyFromTable)

| Value | Spec Type | Description                                |
| ----- | --------- | ------------------------------------------ |
| 0     | ST        | Single standard section                    |
| 1     | RA        | Reversed Y-Z axes                          |
| 3     | LD        | Long legs back-to-back                     |
| 4     | SD        | Short legs back-to-back                    |
| 12    | SA        | Star arrangement, heel to heel (aluminium) |

## UPT Table Type Codes (CreateUPTTable)

| No. | Table Type   |
| --- | ------------ |
| 1   | Wide Flange  |
| 2   | Channel      |
| 3   | Angle        |
| 4   | Double Angle |
| 5   | Tee          |
| 6   | Pipe         |
| 7   | Tube         |
| 8   | General      |
| 9   | I-Section    |
| 10  | Prismatic    |

## Tapered Tube Type Codes (CreateTaperedTubeProperty)

| Value | Tube Type     |
| ----- | ------------- |
| 0     | Round         |
| 1     | Hexadecagonal |
| 2     | Dodecagonal   |
| 3     | Octagonal     |
| 4     | Hexagonal     |
| 5     | Square        |

## Assign Profile Type Codes (CreateAssignProfileProperty)

| Value | Profile      |
| ----- | ------------ |
| 0     | Angle        |
| 1     | Double Angle |
| 2     | Beam         |
| 3     | Column       |
| 4     | Channel      |

## Offset location and axis codes (CreateMemberOffsetSpec)

| offset_location | Meaning         |
| --------------- | --------------- |
| 0               | Start of member |
| 1               | End of member   |

| offset_with_respect_to | Meaning     |
| ---------------------- | ----------- |
| 0                      | Global axis |
| 1                      | Local axis  |

## Member Release DOF Array (CreateMemberReleaseSpec)

The `dof_values` and `spring_constant_values` lists have 6 elements:

| Index | DOF |
| ----- | --- |
| 0     | FX  |
| 1     | FY  |
| 2     | FZ  |
| 3     | MX  |
| 4     | MY  |
| 5     | MZ  |

`dof_values` values: `0` = fixed, `1` = released, `-1` = spring.  
`spring_constant_values`: stiffness for spring releases (0.0 for released or fixed DOFs).

## CreatePrismaticGeneralProperty Array Layout

| Index | Parameter | Description                                 |
| ----- | --------- | ------------------------------------------- |
| 0     | AX        | Cross-section area                          |
| 1     | AY        | Shear area, local Y                         |
| 2     | AZ        | Shear area, local Z                         |
| 3     | IX        | Torsional constant                          |
| 4     | IY        | Moment of inertia, local Y                  |
| 5     | IZ        | Moment of inertia, local Z                  |
| 6     | YD        | Depth in local Y direction                  |
| 7     | ZD        | Depth in local Z direction                  |
| 8     | YB        | Stem depth (T) / top fiber width (trap.)    |
| 9     | ZB        | Stem width (T) / bottom fiber width (trap.) |

## Material Type Codes (SetTypeToIsotropicMaterial)

| Value | Material Type |
| ----- | ------------- |
| 0     | None          |
| 1     | Steel         |
| 2     | Concrete      |
| 3     | Aluminum      |
| 4     | Timber        |

## Section Property Type Numbers (GetBeamSectionPropertyTypeNo, GetSectionPropertyType, GetSectionPropertyValuesEx, GetBeamSectionPropertyValuesEx)

| Section Type | Value | Parameters (`*ValuesEx` list order) |
| ------------ | ----- | ----------------------------------- |
| BEAM ST | 610 | Ax D Bf Tf Tw Iz Iy Ix |
| BEAM T | 611 | Ax D Bf Tf Tw Iz Iy Ix |
| BEAM CM | 612 | Ax D Bf Tf Tw Iz Iy Ix CT FC CW CD |
| BEAM TC | 613 | Ax D Bf Tf Tw Iz Iy Ix WP TH |
| BEAM BC | 614 | Ax D Bf Tf Tw Iz Iy Ix WP TH |
| BEAM TB | 615 | Ax D Bf Tf Tw Iz Iy Ix WP TH BW BT |
| BEAM D | 616 | D Bf Tf Tw Iz Iy Ix SP |
| TEE ST | 620 | Ax D Bf Tf Tw Iz Iy Ix |
| CHANNEL ST | 630 | Ax D Bf Tf Tw Iz Iy Ix |
| CHANNEL D | 631 | Ax D Bf Tf Tw Iz Iy Ix SP |
| CHANNEL FR | 633 | Ax D Bf Tf Tw Iz Iy Ix FR |
| CHANNEL COLD ST | 634 | Ax D Bf T R Iz Iy Ix Ay Az |
| CHANNEL COLD ST WITH LIPS | 635 | Ax D Bf T R Iz Iy Ix LIP Ay Az |
| ANGLE ST | 640 | Ax D B T Iz Iy Ix |
| ANGLE RA | 641 | Ax D B T Iz Iy Ix |
| ANGLE LD | 642 | Ax D B T Iz Iy Ix LD |
| ANGLE SD | 643 | Ax D B T Iz Iy Ix SD |
| ANGLE COLD ST | 644 | Ax D B T Iz Iy Ix R Ay Az |
| ANGLE COLD ST WITH LIPS | 645 | Ax D B T Iz Iy Ix R LIP Ay Az |
| ANGLE SA | 646 | Ax D B T Iz Iy Ix |
| TUBE ST | 650 | Ax D B T Iz Iy Ix |
| HSS RECTANGLE | 654 | Ax D B T Iz Iy Ix |
| HSS ROUND | 655 | Ax OD Tw Iz Iy Ix |
| CASTEL ST | 656 | Ax D Bf Tf Tw Iz Iy Ix |
| PIPE ST | 660 | Ax OD Tw Iz Iy Ix |
| ZEE COLD ST | 662 | Ax D B T R Iz Iy Ix Ay Az |
| ZEE COLD ST WITH LIPS | 663 | Ax D B T LIP LIP_Angle R Iz Iy Ix Ay Az |
| HAT COLD ST | 664 | Ax D B T BOT_F R Iz Iy Ix Ay Az |
| PLATE STRIP | 666 | Ax D B Iz Iy Ix |
| SOLID ROUND | 668 | Ax OD Tw Iz Iy Ix Z |
| PRISMATIC CIRCLE | 671 | Ax Iz Iy Ix YD |
| PRISMATIC RECT | 672 | Ax Iz Iy Ix YD ZD |
| PRISMATIC TEE | 673 | Ax Iz Iy Ix YD ZD YB ZB |
| PRISMATIC TRAP | 674 | Ax Iz Iy Ix YD ZD ZB |
| TAPERED TUBE | 675 | Ax Iz Iy Ix D1 D2 TH SECTION_TYPE (1–6 = Round…Square, 1-based unlike CreateTaperedTubeProperty's 0–5) |
| PRISMATIC GENERAL | 676 | Ax Ay Az Ix Iy Iz YD ZD YB ZB |
| TAPER | 680 | F1 F2 F3 F4 F5 F6 F7 |
| UPT WIDE FLANGE | 690 | Ax D Tw Wf Tf Iz Iy Ix Ay Az Wf1 Tf1 |
| UPT CHANNEL | 691 | Ax D Tw Wf Tf Iz Iy Ix Cz Ay Az |
| UPT ANGLE | 692 | Ax D Wf Tf R Ay Az Iz Iy Ix |
| UPT DOUBLE ANGLE | 693 | Ax D Wf Tf SP Iz Iy Ix Cy Ay Az |
| UPT TEE | 694 | Ax D Wf Tf Tw Iz Iy Ix Cy Ay Az |
| UPT PIPE | 695 | Ax OD ID Ay Az Iz Iy Ix |
| UPT TUBE | 696 | Ax D Wf Tf Iz Iy Ix Ay Az |
| UPT GENERAL | 697 | Ax D Td B Tb Iz Iy Ix Sz Sy Ay Az Pz Py Hss Dee |
| UPT ISECTION | 698 | Dww Tww Dww1 Bff Tff Bff1 Tff1 Ayf Azf Xif |
| UPT PRISMATIC | 699 | Ax Iz Iy Ix Ay Az YD ZD |
| UPT PIPE CM | 704 | Ax OD ID Ay Az Iz Iy Ix |
| UPT TUBE CM | 705 | Ax D Wf Tf Iz Iy Ix Ay Az |
| HSS ROUND CM | 719 | Ax OD Tw Iz Iy Ix |
| PIPE CM | 720 | Ax OD Tw Iz Iy Ix |
| PIPE DEFINE CM | 721 | Ax OD Tw Iz Iy Ix |
| HSS RECTANGLE CM | 722 | Ax D B T Iz Iy Ix |
| TUBE CM | 723 | Ax D B T Iz Iy Ix |
| TUBE DEFINE CM | 724 | Ax D B T Iz Iy Ix |
