# Knowledge schemas

Pydantic models that AI extraction output must validate against before it can
become a review candidate (Milestone 4).

One package per domain, mirroring the database model groups:

| Directory | Validates |
|---|---|
| `species/` | scientific name, accepted name, synonyms, vernacular names, rank, external authority identifiers |
| `crops/` | varieties, growth stages, sowing, spacing, irrigation, harvest, yield |
| `soil/` | classification, pH, salinity, organic matter, texture, suitability |
| `nutrients/` | macro/secondary/micro nutrients, deficiency symptoms, toxicity, interactions |
| `diseases/` | pathogen, symptoms, affected crops, growth stages, management |
| `pests/` | life cycle, damage, economic thresholds, biological control, IPM |
| `livestock/` | species, breed, nutrition, reproduction, housing, health |
| `fisheries/` | species, culture systems, water quality, feed, production |
| `forestry/` | tree species, propagation, management, uses |

Rules every schema in here must enforce:

- **No invented values.** Optional fields stay `None` rather than being filled
  with a plausible default.
- **Original units are mandatory** wherever a numeric value is captured; the
  normalised value is derived and stored separately.
- **Provenance is required**: source URL, document id, page number and section
  reference must accompany every claim.
- **Dosage and veterinary fields** are accepted only with an explicit source
  reference and are marked high-risk, routing the record to a qualified
  subject-matter reviewer.
- **Traditional and evidence-backed claims** are separate fields and must never
  be merged.
