# OHDSI vocabulary setup

Concept mapping needs the OHDSI standardised vocabularies. **Start this early** — two steps have lead times outside your control, and neither is compressible.

Vocabulary files are **gitignored and never committed** (redistribution terms). Each user fetches their own copy; the version used is recorded in the README so results stay reproducible.

## 1. UMLS licence — up to 3 business days — **not needed for the v1 domains**

Needed only for CPT-4, but CPT-4 is in the default vocabulary set.

1. Go to **https://uts.nlm.nih.gov/uts/license**
2. Authenticate with one of the offered identity providers.
3. Read and accept the UMLS Metathesaurus License terms.
4. Submit the web form.

NLM reviews within **3 business days**. Free. **Licences are issued to individuals, never to organisations** — request it in your own name.

Once approved, sign in and take the **API key** from **https://uts.nlm.nih.gov/uts/profile** (sign-in at `https://uts.nlm.nih.gov/uts/login`). The profile page shows both the API key and the licence code; to rotate it, *Edit Profile* → tick *Generate new API Key* → *Save Profile*. The same key works for UMLS, RxNorm and VSAC. Verified against [NLM support KA-05452](https://support.nlm.nih.gov/knowledgebase/article/KA-05452/en-us) on 2026-07-30.

> **The v1 domains do not need this key — deselect CPT-4 and skip §3 entirely.**
> Added 2026-07-30, derived from the demo data rather than assumed. CPT-4 and
> HCPCS reach the CDM only through the **`hosp/hcpcsevents`** table, which holds
> **61 rows** in the demo and is **not a v1 source**.
>
> **Updated 2026-08-04 — the conclusion is unchanged, the reason is narrower.**
> This note originally read *"CPT-4 and HCPCS reach the CDM only through
> `procedure_occurrence`, and that domain is not in the v1 set"*. That reason no
> longer holds: routing by target `domain_id` put `procedure_occurrence` and
> `measurement` into v1, so the set is ~~**eight domains**~~ **ten tables**
> (corrected 2026-08-06 — the list below omitted `observation`, which the same
> routing rule sends 248 codes / 812 rows into, and `device_exposure` was
> settled separately the same day) — `person`, `observation_period`,
> `visit_occurrence`, `condition_occurrence`, `drug_exposure`, `death`,
> `procedure_occurrence`, `measurement`, **`observation`**,
> **`device_exposure`**. **You still
> do not need the key**, because the `procedure_occurrence` rows v1 writes come
> from ICD *diagnosis* codes by domain routing, not from CPT-4 or HCPCS. Lab
> mapping remains deferred and `measurement`'s rows likewise arrive from
> diagnosis codes; see §2.
>
> This matters because §3 is the single longest step in this document — multiple
> hours, restart-prone — and it buys nothing for v1. Keep the licence (it is
> approved, free, and `procedure_occurrence` is a `Next` item), but do not let it
> sit on the critical path.

## 2. Athena account and download

1. Register at **https://athena.ohdsi.org** — a work email is preferred, since it is used when requesting licensed vocabularies.
2. Click **Download**.
3. Select vocabularies — **exact pick list for the v1 domains below**, derived from
   the demo data on 2026-07-30 rather than copied from a generic MIMIC guide.

   | Vocabulary | Why — evidence from the demo | v1? |
   |---|---|:--:|
   | `SNOMED` | Standard target for conditions. Required. | ✅ |
   | `ICD9CM` | `diagnoses_icd`: **2,193 rows** at `icd_version=9` | ✅ |
   | `ICD10CM` | `diagnoses_icd`: **2,313 rows** at `icd_version=10` | ✅ |
   | `RxNorm` | Standard target for drugs. Required. | ✅ |
   | `RxNorm Extension` | Non-US / unmapped drug products the base RxNorm misses | ✅ |
   | `NDC` | `prescriptions.ndc` populated on **15,456/18,087 rows (85.5%)**, 1,250 distinct | ✅ |
   | `LOINC` | Standard target for labs. **Unused by v1** — `measurement` deferred 2026-07-30 — but keep it selected so the domain can be picked up without a second round trip | ⏸ |
   | `Domain`, `Concept Class`, `Relationship`, `Vocabulary` | CDM-required metadata sets | ✅ |
   | `Gender`, `Race`, `Ethnicity` | `person` demographics | ✅ |
   | `Visit`, `Visit Type` | `visit_occurrence` | ✅ |
   | ~~`ICD9Proc`, `ICD10PCS`~~ | `procedure_occurrence` only — **not a v1 domain** (722 rows) | ❌ |
   | ~~`CPT4`~~ | `hcpcsevents`, **61 rows**; procedures only. Deselect — see §1 and §3 | ❌ |
   | ~~`ATC`~~ | Drug *classification*, not needed for a `"Maps to"` path | ❌ |

   Deselecting `CPT4`, `ICD9Proc`, `ICD10PCS` and `ATC` shrinks the download and
   removes the licensed-vocabulary step **and** the multi-hour §3 reconstitution
   from the critical path. Add them back when `procedure_occurrence` is built.

   > **✅ RESOLVED 2026-07-30 — `measurement` deferred to `Next`; v1 closes on six
   > domains.** Decided by MF; the reasoning is kept because it is the useful part.
   > Neither of the two alternatives was taken: not the reference's curated
   > crosswalk (it satisfies the letter of the no-string-matching criterion while
   > defeating its purpose, and imports 1,401 uninspected mapping decisions), and
   > not shipping labs at ~0% coverage (technically honest, practically
   > misleading — a domain in scope at 0% reads as an oversight, where a domain
   > deliberately out of scope reads as a decision).
   >
   > **The finding.** Found 2026-07-30 by reading the data.
   > MIMIC-IV v2.2's `hosp/d_labitems` has exactly four columns —
   > `itemid, label, fluid, category` — and **no `loinc_code`**. Confirmed against
   > the committed spec `config/schema/mimic-2.2.yaml`, not just the raw file.
   > There is therefore no source vocabulary for labs to join through
   > `concept_relationship "Maps to"`; the only signal is free text.
   >
   > **How the reference solves it** (checked against `OHDSI/MIMIC@main` on
   > 2026-07-30): a hand-curated crosswalk, `custom_mapping_csv/gcpt_meas_lab_loinc_mod.csv`,
   > **1,401 rows** in a custom source vocabulary `mimiciv_meas_lab_loinc` with
   > custom concept ids from `2000051001` up, each carrying
   > `relationship_id = "Maps to"` to a standard LOINC concept.
   > `etl/etl/lk_meas_labevents.sql` documents the join as
   > `source label for custom mapping: label|fluid|category` and
   > `source code to join vocabulary tables: coalesce(LOINC, itemid)`.
   >
   > Note what that does and does not do. It **satisfies the letter of Now #3's
   > criterion** — the runtime path is a `concept_relationship` join and no
   > string-similarity function executes; the label matching was done once, by a
   > human, offline. But it is exactly the custom-concept minting that
   > `docs/reference-etl.md` §4 records this project as declining, and that
   > document already flags adopting it as *"a Now #3 question"* requiring
   > coverage to be restated.
   >
   > **The README must say why labs are absent** — same treatment this project
   > already gives its missing serving surface, so it reads as a decision rather
   > than an omission.
4. For licensed vocabularies, click the **key symbol** and supply proof of an active licence.
5. Submit. The download link arrives **by email within hours**. The zip is roughly **30–250 MB** depending on selection.

## 3. CPT-4 reconstitution — hours, and expect retries

Athena ships CPT-4 *codes* without *descriptions*: OHDSI has no distribution licence for them. This is the only reason the UMLS key is needed.

```bash
unzip vocabulary_download_*.zip -d vocab/
cd vocab/
java -Dumls-apikey=YOUR_KEY -jar cpt4.jar 5
```

**Two documented behaviours that look like failures and are not:**

- The script *"may take multiple hours to run due to the way the UMLS API handles calls."* Run it detached.
- It **can fail partway and need restarting**. Multiple attempts are normal, not a sign of a broken setup.

## Recording what was used

Once complete, record in the README:

- Athena vocabulary release date / version
- which vocabularies were selected
- whether CPT-4 was reconstituted, or deliberately skipped

A reader without a UMLS licence must be able to tell what they can and cannot reproduce.
