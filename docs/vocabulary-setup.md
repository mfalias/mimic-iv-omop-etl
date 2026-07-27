# OHDSI vocabulary setup

Concept mapping needs the OHDSI standardised vocabularies. **Start this early** — two steps have lead times outside your control, and neither is compressible.

Vocabulary files are **gitignored and never committed** (redistribution terms). Each user fetches their own copy; the version used is recorded in the README so results stay reproducible.

## 1. UMLS licence — up to 3 business days

Needed only for CPT-4, but CPT-4 is in the default vocabulary set.

1. Go to **https://uts.nlm.nih.gov/uts/license**
2. Authenticate with one of the offered identity providers.
3. Read and accept the UMLS Metathesaurus License terms.
4. Submit the web form.

NLM reviews within **3 business days**. Free. **Licences are issued to individuals, never to organisations** — request it in your own name.

Once approved, sign in to UTS and take the **API key** from your profile page. The same key works for UMLS, RxNorm and VSAC.

## 2. Athena account and download

1. Register at **https://athena.ohdsi.org** — a work email is preferred, since it is used when requesting licensed vocabularies.
2. Click **Download**.
3. Select vocabularies. For MIMIC-IV, at minimum:
   `ICD9CM`, `ICD10CM`, `ICD9Proc`, `ICD10PCS`, `LOINC`, `RxNorm`, `NDC`, `SNOMED`, `ATC`,
   plus the CDM-required `Domain`, `Concept Class` and `Relationship` sets.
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
