# Reading the agency review

Select **PDE briefs** for an interpreted set of education cases. Select **PIMS references** for explicit mentions in included texts, including language the bill would delete. Select **All legislation** to reset the view or choose any of eight departments to see its queue. Use the Impact tab to inspect the source of a score and filter the supporting passages. The Overview tab contains the official title and full record link.

## Coverage and limits

Every record receives a metadata screen. A missing score is zero, which means there was no match in the available inputs. Only a matching native print with balanced markup receives passage analysis. Older or missing documents, PDF fallback and ambiguous markup stay in the metadata queue. Snapshot counts for reporting, timing, funding and PIMS therefore refer only to the included native documents. They cannot estimate the prevalence of obligations across a session.

The attached sample uses December 12, 2026 data for 5,290 measures. It includes 35 deliberately selected texts and 11 extracted fiscal notes. Some examples are high-interest education measures and others illustrate other departments. This selection is not a random sample.

## Transparent screening rules

Scores order review work. They do not measure the probability of enactment, the size of a cost, or legal responsibility. The highest matching tier wins. A single clause can mention multiple departments.

| Evidence | Portfolio match | Explicit department or secretary |
| --- | ---: | ---: |
| Committee | 15 | 20 |
| Sponsor memo subject | 20 | 30 |
| Official short title | 35 | 60 |
| Context in native print | 40 | 75 |
| Changed or bracketed line | 55 | 85 |
| Changed line with duty language | 55 | 95 |

An explicit PIMS reference takes priority for PDE at 85 for context or 100 for a change including a deletion. A name and a duty word may belong to different actors in the same line. Always read the evidence. A title can be stale after amendment. The department names and portfolio rules are maintained in pipeline/impact.py. For additional agencies add a profile there, test representative bills and check unrelated measures for false positives.

## Reading changes

- Struck text is excluded. Bracketed text, including multi-paragraph deletions, has a separate record. The remaining text is normalized for readability. The complete marked print remains available under Bill text.
- An underlined run with at least two consecutive letters marks the line as added or revised. Renumbering alone stays in context. Numeric changes, changes expressed only by removal, or unmarked new acts can escape that rule. Read the underlying print.
- Reporting changes require a reporting or collection term plus a duty expression on the changed line. Separate list items can split these cues. Timing includes recurring frequencies and effective dates. Funding matches include dollar amounts and financial language. No financial estimates are computed.
- Extract lines count from one, including blank lines, within the converted text. They are separate from printed page and line numbers. Section references use the most recent recognized heading. Excerpts can omit amendments and normalize spacing. Compare with the linked PDF.
- The 13 review entries in pipeline/reviews.py are written for ten specific texts. They attach only when the session, bill, printer number, extracted text fingerprint and all cited lines match. A new version requires a fresh review before those notes return. These are independent interpretation and data design suggestions.
- [PDE's manual and collection calendar](https://www.pa.gov/agencies/education/data-and-reporting/pennsylvania-information-management-system-pims/manuals-and-calendar) provide implementation context. See the [2026–27 manual](https://www.pa.gov/content/dam/copapwp-pagov/en/education/documents/data-and-reporting/pims/pims-manuals/2026-27%20pims%20manual%20vol%201.pdf) for Student Fact benchmark reporting and Student Calendar Fact. A collection suggestion is not an instruction to change PIMS.

## Run and export

```bash
python run_pipeline.py --session 2025_0 --briefs --notes
python run_pipeline.py --session 2025_0 --agency PDE --min-score 35 --workers 4
```

The first command requests the ten education review measures. The second downloads every title-level PDE candidate and may involve hundreds of requests. A threshold of 60 restricts this to explicit names in titles. Agency selection uses only metadata for a reproducible first pass. Post-download scores can rise. Agency codes are PDE, DHS, DOH, PENNDOT, DOR, DEP, L&I and PDA. Quote 'L&I' in your shell. For other sessions, --briefs selects no new documents until a session-specific list is added. Use --agency, --bill or --all instead.

| Output | Grain |
| --- | --- |
| frontend_data.json | One row per measure with department scores and coverage |
| legislation.json | One object per measure with nested evidence, sponsor, action and document details |
| impact.csv | One row per matched live or removed passage, with signal and domain lists |
| pde_review.csv | One row per reviewed issue, with timing, actor, suggested checks and source |
| Explorer CSV button | Current filtered measure list, including all eight scores |

When loading CSV into a data warehouse, keep session, bill, section and printer number as text. Join the review queue and evidence via session, bill and printer number, then match the delimited extract line references. A line can have separate retained and deleted portions. Do not total repeated grant amounts or treat a count of passages as a count of duties.
