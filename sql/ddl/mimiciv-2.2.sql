-- MIMIC-IV v2.2 source-schema DDL — GENERATED, do not hand-edit.
--
-- Rendered from config/schema/mimic-2.2.yaml by
--   make load
--
-- Types and NOT NULL are inferred from that release and may not hold at full
-- scale. That is deliberate: a load that fails naming a column is how the
-- next release's differences get discovered. Widen the spec by regenerating
-- it from a real download, never by editing this file.

CREATE SCHEMA IF NOT EXISTS "mimiciv";

-- hosp

DROP TABLE IF EXISTS "mimiciv"."admissions";
CREATE TABLE "mimiciv"."admissions" (
    "subject_id"           BIGINT NOT NULL,
    "hadm_id"              BIGINT NOT NULL,
    "admittime"            TIMESTAMP NOT NULL,
    "dischtime"            TIMESTAMP NOT NULL,
    "deathtime"            TIMESTAMP,
    "admission_type"       TEXT NOT NULL,
    "admit_provider_id"    TEXT NOT NULL,
    "admission_location"   TEXT NOT NULL,
    "discharge_location"   TEXT,
    "insurance"            TEXT NOT NULL,
    "language"             TEXT NOT NULL,
    "marital_status"       TEXT,
    "race"                 TEXT NOT NULL,
    "edregtime"            TIMESTAMP,
    "edouttime"            TIMESTAMP,
    "hospital_expire_flag" BIGINT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."d_hcpcs";
CREATE TABLE "mimiciv"."d_hcpcs" (
    "code"              TEXT NOT NULL,
    "category"          BIGINT,
    "long_description"  TEXT,
    "short_description" TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."d_icd_diagnoses";
CREATE TABLE "mimiciv"."d_icd_diagnoses" (
    "icd_code"    TEXT NOT NULL,
    "icd_version" BIGINT NOT NULL,
    "long_title"  TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."d_icd_procedures";
CREATE TABLE "mimiciv"."d_icd_procedures" (
    "icd_code"    TEXT NOT NULL,
    "icd_version" BIGINT NOT NULL,
    "long_title"  TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."d_labitems";
CREATE TABLE "mimiciv"."d_labitems" (
    "itemid"   BIGINT NOT NULL,
    "label"    TEXT,
    "fluid"    TEXT NOT NULL,
    "category" TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."diagnoses_icd";
CREATE TABLE "mimiciv"."diagnoses_icd" (
    "subject_id"  BIGINT NOT NULL,
    "hadm_id"     BIGINT NOT NULL,
    "seq_num"     BIGINT NOT NULL,
    "icd_code"    TEXT NOT NULL,
    "icd_version" BIGINT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."drgcodes";
CREATE TABLE "mimiciv"."drgcodes" (
    "subject_id"    BIGINT NOT NULL,
    "hadm_id"       BIGINT NOT NULL,
    "drg_type"      TEXT NOT NULL,
    "drg_code"      BIGINT NOT NULL,
    "description"   TEXT NOT NULL,
    "drg_severity"  BIGINT,
    "drg_mortality" BIGINT
);

DROP TABLE IF EXISTS "mimiciv"."emar";
CREATE TABLE "mimiciv"."emar" (
    "subject_id"        BIGINT NOT NULL,
    "hadm_id"           BIGINT,
    "emar_id"           TEXT NOT NULL,
    "emar_seq"          BIGINT NOT NULL,
    "poe_id"            TEXT NOT NULL,
    "pharmacy_id"       BIGINT,
    "enter_provider_id" TEXT,
    "charttime"         TIMESTAMP NOT NULL,
    "medication"        TEXT,
    "event_txt"         TEXT,
    "scheduletime"      TIMESTAMP,
    "storetime"         TIMESTAMP NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."emar_detail";
CREATE TABLE "mimiciv"."emar_detail" (
    "subject_id"                           BIGINT NOT NULL,
    "emar_id"                              TEXT NOT NULL,
    "emar_seq"                             BIGINT NOT NULL,
    "parent_field_ordinal"                 DOUBLE PRECISION,
    "administration_type"                  TEXT,
    "pharmacy_id"                          BIGINT,
    "barcode_type"                         TEXT,
    "reason_for_no_barcode"                TEXT,
    "complete_dose_not_given"              TEXT,
    "dose_due"                             TEXT,
    "dose_due_unit"                        TEXT,
    "dose_given"                           TEXT,
    "dose_given_unit"                      TEXT,
    "will_remainder_of_dose_be_given"      TEXT,
    "product_amount_given"                 DOUBLE PRECISION,
    "product_unit"                         TEXT,
    "product_code"                         TEXT,
    "product_description"                  TEXT,
    "product_description_other"            TEXT,
    "prior_infusion_rate"                  DOUBLE PRECISION,
    "infusion_rate"                        DOUBLE PRECISION,
    "infusion_rate_adjustment"             TEXT,
    "infusion_rate_adjustment_amount"      BIGINT,
    "infusion_rate_unit"                   TEXT,
    "route"                                TEXT,
    "infusion_complete"                    TEXT,
    "completion_interval"                  TEXT,
    "new_iv_bag_hung"                      TEXT,
    "continued_infusion_in_other_location" TEXT,
    "restart_interval"                     TEXT,
    "side"                                 TEXT,
    "site"                                 TEXT,
    "non_formulary_visual_verification"    TEXT
);

DROP TABLE IF EXISTS "mimiciv"."hcpcsevents";
CREATE TABLE "mimiciv"."hcpcsevents" (
    "subject_id"        BIGINT NOT NULL,
    "hadm_id"           BIGINT NOT NULL,
    "chartdate"         DATE NOT NULL,
    "hcpcs_cd"          TEXT NOT NULL,
    "seq_num"           BIGINT NOT NULL,
    "short_description" TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."labevents";
CREATE TABLE "mimiciv"."labevents" (
    "labevent_id"       BIGINT NOT NULL,
    "subject_id"        BIGINT NOT NULL,
    "hadm_id"           BIGINT,
    "specimen_id"       BIGINT NOT NULL,
    "itemid"            BIGINT NOT NULL,
    "order_provider_id" TEXT,
    "charttime"         TIMESTAMP NOT NULL,
    "storetime"         TIMESTAMP,
    "value"             TEXT,
    "valuenum"          DOUBLE PRECISION,
    "valueuom"          TEXT,
    "ref_range_lower"   DOUBLE PRECISION,
    "ref_range_upper"   DOUBLE PRECISION,
    "flag"              TEXT,
    "priority"          TEXT,
    "comments"          TEXT
);

DROP TABLE IF EXISTS "mimiciv"."microbiologyevents";
CREATE TABLE "mimiciv"."microbiologyevents" (
    "microevent_id"       BIGINT NOT NULL,
    "subject_id"          BIGINT NOT NULL,
    "hadm_id"             BIGINT,
    "micro_specimen_id"   BIGINT NOT NULL,
    "order_provider_id"   TEXT,
    "chartdate"           TIMESTAMP NOT NULL,
    "charttime"           TIMESTAMP,
    "spec_itemid"         BIGINT NOT NULL,
    "spec_type_desc"      TEXT NOT NULL,
    "test_seq"            BIGINT NOT NULL,
    "storedate"           TIMESTAMP,
    "storetime"           TIMESTAMP,
    "test_itemid"         BIGINT NOT NULL,
    "test_name"           TEXT NOT NULL,
    "org_itemid"          BIGINT,
    "org_name"            TEXT,
    "isolate_num"         BIGINT,
    "quantity"            TEXT,
    "ab_itemid"           BIGINT,
    "ab_name"             TEXT,
    "dilution_text"       TEXT,
    "dilution_comparison" TEXT,
    "dilution_value"      DOUBLE PRECISION,
    "interpretation"      TEXT,
    "comments"            TEXT
);

DROP TABLE IF EXISTS "mimiciv"."omr";
CREATE TABLE "mimiciv"."omr" (
    "subject_id"   BIGINT NOT NULL,
    "chartdate"    DATE NOT NULL,
    "seq_num"      BIGINT NOT NULL,
    "result_name"  TEXT NOT NULL,
    "result_value" TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."patients";
CREATE TABLE "mimiciv"."patients" (
    "subject_id"        BIGINT NOT NULL,
    "gender"            TEXT NOT NULL,
    "anchor_age"        BIGINT NOT NULL,
    "anchor_year"       BIGINT NOT NULL,
    "anchor_year_group" TEXT NOT NULL,
    "dod"               DATE
);

DROP TABLE IF EXISTS "mimiciv"."pharmacy";
CREATE TABLE "mimiciv"."pharmacy" (
    "subject_id"        BIGINT NOT NULL,
    "hadm_id"           BIGINT NOT NULL,
    "pharmacy_id"       BIGINT NOT NULL,
    "poe_id"            TEXT,
    "starttime"         TIMESTAMP NOT NULL,
    "stoptime"          TIMESTAMP,
    "medication"        TEXT,
    "proc_type"         TEXT NOT NULL,
    "status"            TEXT NOT NULL,
    "entertime"         TIMESTAMP NOT NULL,
    "verifiedtime"      TIMESTAMP,
    "route"             TEXT,
    "frequency"         TEXT,
    "disp_sched"        TEXT,
    "infusion_type"     TEXT,
    "sliding_scale"     TEXT,
    "lockout_interval"  BIGINT,
    "basal_rate"        DOUBLE PRECISION,
    "one_hr_max"        DOUBLE PRECISION,
    "doses_per_24_hrs"  BIGINT,
    "duration"          BIGINT,
    "duration_interval" TEXT,
    "expiration_value"  BIGINT,
    "expiration_unit"   TEXT,
    "expirationdate"    TEXT,
    "dispensation"      TEXT,
    "fill_quantity"     TEXT
);

DROP TABLE IF EXISTS "mimiciv"."poe";
CREATE TABLE "mimiciv"."poe" (
    "poe_id"                 TEXT NOT NULL,
    "poe_seq"                BIGINT NOT NULL,
    "subject_id"             BIGINT NOT NULL,
    "hadm_id"                BIGINT NOT NULL,
    "ordertime"              TIMESTAMP NOT NULL,
    "order_type"             TEXT NOT NULL,
    "order_subtype"          TEXT,
    "transaction_type"       TEXT NOT NULL,
    "discontinue_of_poe_id"  TEXT,
    "discontinued_by_poe_id" TEXT,
    "order_provider_id"      TEXT,
    "order_status"           TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."poe_detail";
CREATE TABLE "mimiciv"."poe_detail" (
    "poe_id"      TEXT NOT NULL,
    "poe_seq"     BIGINT NOT NULL,
    "subject_id"  BIGINT NOT NULL,
    "field_name"  TEXT NOT NULL,
    "field_value" TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."prescriptions";
CREATE TABLE "mimiciv"."prescriptions" (
    "subject_id"        BIGINT NOT NULL,
    "hadm_id"           BIGINT NOT NULL,
    "pharmacy_id"       BIGINT NOT NULL,
    "poe_id"            TEXT,
    "poe_seq"           BIGINT,
    "order_provider_id" TEXT,
    "starttime"         TIMESTAMP NOT NULL,
    "stoptime"          TIMESTAMP,
    "drug_type"         TEXT NOT NULL,
    "drug"              TEXT NOT NULL,
    "formulary_drug_cd" TEXT,
    "gsn"               TEXT,
    "ndc"               BIGINT,
    "prod_strength"     TEXT,
    "form_rx"           TEXT,
    "dose_val_rx"       TEXT,
    "dose_unit_rx"      TEXT,
    "form_val_disp"     TEXT,
    "form_unit_disp"    TEXT,
    "doses_per_24_hrs"  BIGINT,
    "route"             TEXT
);

DROP TABLE IF EXISTS "mimiciv"."procedures_icd";
CREATE TABLE "mimiciv"."procedures_icd" (
    "subject_id"  BIGINT NOT NULL,
    "hadm_id"     BIGINT NOT NULL,
    "seq_num"     BIGINT NOT NULL,
    "chartdate"   DATE NOT NULL,
    "icd_code"    TEXT NOT NULL,
    "icd_version" BIGINT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."provider";
CREATE TABLE "mimiciv"."provider" (
    "provider_id" TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."services";
CREATE TABLE "mimiciv"."services" (
    "subject_id"   BIGINT NOT NULL,
    "hadm_id"      BIGINT NOT NULL,
    "transfertime" TIMESTAMP NOT NULL,
    "prev_service" TEXT,
    "curr_service" TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."transfers";
CREATE TABLE "mimiciv"."transfers" (
    "subject_id"  BIGINT NOT NULL,
    "hadm_id"     BIGINT,
    "transfer_id" BIGINT NOT NULL,
    "eventtype"   TEXT NOT NULL,
    "careunit"    TEXT,
    "intime"      TIMESTAMP NOT NULL,
    "outtime"     TIMESTAMP
);

-- icu

DROP TABLE IF EXISTS "mimiciv"."caregiver";
CREATE TABLE "mimiciv"."caregiver" (
    "caregiver_id" BIGINT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."chartevents";
CREATE TABLE "mimiciv"."chartevents" (
    "subject_id"   BIGINT NOT NULL,
    "hadm_id"      BIGINT NOT NULL,
    "stay_id"      BIGINT NOT NULL,
    "caregiver_id" BIGINT,
    "charttime"    TIMESTAMP NOT NULL,
    "storetime"    TIMESTAMP,
    "itemid"       BIGINT NOT NULL,
    "value"        TEXT NOT NULL,
    "valuenum"     DOUBLE PRECISION,
    "valueuom"     TEXT,
    "warning"      BIGINT
);

DROP TABLE IF EXISTS "mimiciv"."d_items";
CREATE TABLE "mimiciv"."d_items" (
    "itemid"          BIGINT NOT NULL,
    "label"           TEXT NOT NULL,
    "abbreviation"    TEXT NOT NULL,
    "linksto"         TEXT NOT NULL,
    "category"        TEXT NOT NULL,
    "unitname"        TEXT,
    "param_type"      TEXT NOT NULL,
    "lownormalvalue"  BIGINT,
    "highnormalvalue" DOUBLE PRECISION
);

DROP TABLE IF EXISTS "mimiciv"."datetimeevents";
CREATE TABLE "mimiciv"."datetimeevents" (
    "subject_id"   BIGINT NOT NULL,
    "hadm_id"      BIGINT NOT NULL,
    "stay_id"      BIGINT NOT NULL,
    "caregiver_id" BIGINT NOT NULL,
    "charttime"    TIMESTAMP NOT NULL,
    "storetime"    TIMESTAMP NOT NULL,
    "itemid"       BIGINT NOT NULL,
    "value"        TIMESTAMP NOT NULL,
    "valueuom"     TEXT NOT NULL,
    "warning"      BIGINT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."icustays";
CREATE TABLE "mimiciv"."icustays" (
    "subject_id"     BIGINT NOT NULL,
    "hadm_id"        BIGINT NOT NULL,
    "stay_id"        BIGINT NOT NULL,
    "first_careunit" TEXT NOT NULL,
    "last_careunit"  TEXT NOT NULL,
    "intime"         TIMESTAMP NOT NULL,
    "outtime"        TIMESTAMP NOT NULL,
    "los"            DOUBLE PRECISION NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."ingredientevents";
CREATE TABLE "mimiciv"."ingredientevents" (
    "subject_id"        BIGINT NOT NULL,
    "hadm_id"           BIGINT NOT NULL,
    "stay_id"           BIGINT NOT NULL,
    "caregiver_id"      BIGINT NOT NULL,
    "starttime"         TIMESTAMP NOT NULL,
    "endtime"           TIMESTAMP NOT NULL,
    "storetime"         TIMESTAMP NOT NULL,
    "itemid"            BIGINT NOT NULL,
    "amount"            DOUBLE PRECISION NOT NULL,
    "amountuom"         TEXT NOT NULL,
    "rate"              DOUBLE PRECISION,
    "rateuom"           TEXT,
    "orderid"           BIGINT NOT NULL,
    "linkorderid"       BIGINT NOT NULL,
    "statusdescription" TEXT NOT NULL,
    "originalamount"    BIGINT NOT NULL,
    "originalrate"      DOUBLE PRECISION NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."inputevents";
CREATE TABLE "mimiciv"."inputevents" (
    "subject_id"                    BIGINT NOT NULL,
    "hadm_id"                       BIGINT NOT NULL,
    "stay_id"                       BIGINT NOT NULL,
    "caregiver_id"                  BIGINT NOT NULL,
    "starttime"                     TIMESTAMP NOT NULL,
    "endtime"                       TIMESTAMP NOT NULL,
    "storetime"                     TIMESTAMP NOT NULL,
    "itemid"                        BIGINT NOT NULL,
    "amount"                        DOUBLE PRECISION NOT NULL,
    "amountuom"                     TEXT NOT NULL,
    "rate"                          DOUBLE PRECISION,
    "rateuom"                       TEXT,
    "orderid"                       BIGINT NOT NULL,
    "linkorderid"                   BIGINT NOT NULL,
    "ordercategoryname"             TEXT NOT NULL,
    "secondaryordercategoryname"    TEXT,
    "ordercomponenttypedescription" TEXT NOT NULL,
    "ordercategorydescription"      TEXT NOT NULL,
    "patientweight"                 DOUBLE PRECISION NOT NULL,
    "totalamount"                   DOUBLE PRECISION,
    "totalamountuom"                TEXT,
    "isopenbag"                     BIGINT NOT NULL,
    "continueinnextdept"            BIGINT NOT NULL,
    "statusdescription"             TEXT NOT NULL,
    "originalamount"                DOUBLE PRECISION NOT NULL,
    "originalrate"                  DOUBLE PRECISION NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."outputevents";
CREATE TABLE "mimiciv"."outputevents" (
    "subject_id"   BIGINT NOT NULL,
    "hadm_id"      BIGINT NOT NULL,
    "stay_id"      BIGINT NOT NULL,
    "caregiver_id" BIGINT NOT NULL,
    "charttime"    TIMESTAMP NOT NULL,
    "storetime"    TIMESTAMP NOT NULL,
    "itemid"       BIGINT NOT NULL,
    "value"        BIGINT NOT NULL,
    "valueuom"     TEXT NOT NULL
);

DROP TABLE IF EXISTS "mimiciv"."procedureevents";
CREATE TABLE "mimiciv"."procedureevents" (
    "subject_id"               BIGINT NOT NULL,
    "hadm_id"                  BIGINT NOT NULL,
    "stay_id"                  BIGINT NOT NULL,
    "caregiver_id"             BIGINT,
    "starttime"                TIMESTAMP NOT NULL,
    "endtime"                  TIMESTAMP NOT NULL,
    "storetime"                TEXT NOT NULL,
    "itemid"                   BIGINT NOT NULL,
    "value"                    DOUBLE PRECISION NOT NULL,
    "valueuom"                 TEXT NOT NULL,
    "location"                 TEXT,
    "locationcategory"         TEXT,
    "orderid"                  BIGINT NOT NULL,
    "linkorderid"              BIGINT NOT NULL,
    "ordercategoryname"        TEXT NOT NULL,
    "ordercategorydescription" TEXT NOT NULL,
    "patientweight"            DOUBLE PRECISION NOT NULL,
    "isopenbag"                BIGINT NOT NULL,
    "continueinnextdept"       BIGINT NOT NULL,
    "statusdescription"        TEXT NOT NULL,
    "ORIGINALAMOUNT"           DOUBLE PRECISION NOT NULL,
    "ORIGINALRATE"             BIGINT NOT NULL
);
