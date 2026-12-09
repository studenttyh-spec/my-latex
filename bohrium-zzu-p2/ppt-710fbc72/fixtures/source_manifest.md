# SAFE SYNTHETIC source manifest (not a real deck)

This describes the synthetic starting material used to exercise template
adaptation. The actual `.pptx` is generated at runtime (no binaries shipped).

| item | value that must survive adaptation |
|-|-|
| theme major font | whatever the source template declares (read, do not overwrite) |
| theme minor font | whatever the source template declares (read, do not overwrite) |
| slide size | assigned target canvas size; preserve the source dimensions when the task requires it |
| media assets | every `ppt/media/*` present in the source stays present |
| key value 1 | 7-day germination, dark control = 70.0% |
| key value 2 | 7-day germination, blue pulse = 90.0% (p = 0.011) |
| key value 3 | red pulse vs dark = 73.3% vs 70.0% (p = 0.840) |
| figure reference | Table 1 (7-day endpoint), with source in endpoint_source.md |
| unit | percent (%), per group n = 60 |

Adaptation must place this content on the assigned template's layouts without
setting explicit fonts/colours, without stretching the figure, and without
altering any of the key values above.
