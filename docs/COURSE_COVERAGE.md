# Individual course coverage — official data audit

Audit date: **29 December 2026**

## Current coverage

- Verified individual course mapping: **Haaga-Helia ITBBA only** — 4 official majors, 91 English-taught course units, 144 published implementations from the Peppi study guide.
- Degree-level coverage: **36 institutions and 931 English-taught degree offerings** from the Studyinfo/Opintopolku catalogue snapshot dated 26 December 2026.
- Other institutions do **not** yet have verified individual course mappings. Student Buddy must not imply that they do.

## What the national API provides

The public Konfo API exposes external records for degrees, implementations (`toteutus`), application targets and institutions. Each implementation has a `liitetytOpintojaksot` field, which could link individual study units.

We requested official implementation records for **105 programmes across all 36 institutions** (three per institution, or all available if fewer). Result: `liitetytOpintojaksot` was an empty list in **105 of 105** records. The public external API schema also has no search endpoint for individual courses.

This matches the Haaga-Helia experience: its official ITBBA course data came from the institution's Peppi study guide, not from linked Studyinfo courses. Therefore a complete all-institution course map cannot be produced from the current national feed alone.

## What an all-institution build requires

Each higher-education institution publishes curriculum/course data through its own study-guide system or service. Formats differ: Peppi, Sisu, institution-specific course catalogues, PDFs and APIs may all be involved. A trustworthy national map needs one connector per institution, authorised/used according to its terms.

Recommended phased delivery:

1. **Coverage registry:** explicit per-institution status (`verified`, `in_progress`, `not_covered`), source URL, snapshot date, programme count, course count, implementation count and caveats. Already established for Haaga-Helia ITBBA.
2. **Pilot connector group:** add 3–5 high-demand institutions, beginning with the largest English-taught UAS providers. Each must map official programme → majors/learning paths → courses → published implementations.
3. **University connectors:** research universities often use different systems; handle individually and distinguish degree structure from planned/current implementations.
4. **Validation and refresh:** store source snapshots, checksums, review dates and tests; never label planning data as confirmed timetables.
5. **AI exposure:** retrieve only from connectors marked verified; show coverage and caveats on every course answer. Degree-level catalogue answers remain available for every institution meanwhile.

Do not generate course lists with an LLM or scrape unofficial aggregators: wrong course codes, credits, timing or enrolment status would harm students. This is a data-integration programme, not a retrieval-prompt change.
