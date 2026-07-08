# Data Download Tracker — Wealth Composite & Decay Fitting

**Last updated:** 2 July 2026
**Purpose:** Track raw data downloads required for Phase 3 wealth composite and decay-curve fitting per `DECAY_FITTING_BRIEF.md`.

---

## Status overview

| # | Component | Geography | Status |
|---|---|---|---|
| 1 | ONSPD Nov 2025 | UK postcodes | ✅ Downloaded |
| 2 | ONS MSOA income (FYE 2023) | E+W MSOA | ✅ Downloaded |
| 3 | VOA Council Tax Band H 2024 | E+W LSOA | ✅ Downloaded |
| 4 | UK HPI (LA + full file) | UK LA | ✅ Downloaded (×2) |
| 5 | Land Registry Price Paid (5GB complete file) | E+W transactions | ✅ Downloaded |
| 6 | NRS Scotland Dwelling Estimates by Data Zone | Scotland DZ | ✅ Downloaded |
| 7 | NRS Scotland Household Estimates by Data Zone | Scotland DZ | ✅ Downloaded |
| 8 | SIMD income indicators | Scotland DZ | ✅ Downloaded (`SIMD Income Indicators - Scotland Data Zones.csv`) |
| 9 | NIMDM 2017 SOA-level results | NI SOA | ✅ Downloaded (`NIMDM17_SOAresults - NORTHERN IRELAND INCOME.xls`) |
| 10 | NI Capital Value Bands by SOA | NI SOA | ✅ Downloaded (`NI Capital Value Bands by SOA - April 2016.csv`) |
| 11 | NI Annual House Prices by Electoral Ward | NI Ward | ✅ Downloaded (`NI Annual House Prices by Electoral Ward/`, 11 all-sales CSVs) |
| 12 | McLaren UK total registrations 2014–current | UK monthly | ✅ Supplied (`McLaren Only monthly registrations file.csv`) |

**Progress: 11 of 11 external downloads complete (100%). Internal McLaren monthly extract supplied.**

**Outstanding status (verified on disk 2 Jul 2026):** Nothing for the analytical fit. All public/open wealth data is present, and the McLaren monthly file has been supplied and processed into `_cache/mclaren_cycle_index.csv`.

---

## Outstanding downloads

No public/open-data or internal monthly-registration downloads remain outstanding for the analytical fit.

### 8. SIMD income indicators — Scotland income proxy ✅ DONE

**Status:** Downloaded — on disk as `data/SIMD Income Indicators - Scotland Data Zones.csv`.

**What:** Scottish Index of Multiple Deprivation income indicators — contains income deprivation count/ratio at Data Zone level. Closest equivalent to ONS MSOA income for Scotland.

**Page:** https://www.gov.scot/publications/scottish-index-of-multiple-deprivation-2020v2-indicator-data/

**Source used:** `statistics.gov.scot` dataset "Scottish Index of Multiple Deprivation - Income Indicators".

**Size:** ~1.1 MB CSV

**Validation:** 15,702 long-form rows; 6,974 data-zone ratio rows (`FeatureType = 2011 Data Zone`, `Measurement = Ratio`) plus count rows. Two zero-population data zones do not have ratio values, matching the published caveat.

**Caveat:** This is a *deprivation* score (proportion of people on income-related benefits), not a household income £ figure. Methodology differs from ONS — we'll need to invert/normalise to make directionally compatible. Document as a known methodology divergence.

---

### 9. NIMDM 2017 — Northern Ireland income proxy ✅ DONE

**Status:** Downloaded — on disk as `data/NIMDM17_SOAresults - NORTHERN IRELAND INCOME.xls`.

**What:** Northern Ireland Multiple Deprivation Measure 2017. Contains the income domain at SOA level — equivalent to SIMD for Scotland.

**Caveat:** Deprivation measure, not income £. Both NIMDM and SIMD use Noble methodology so they're mutually consistent.

---

### 10. NI Capital Value Bands by SOA — Council Tax Band H equivalent

**Status:** Downloaded — on disk as `data/NI Capital Value Bands by SOA - April 2016.csv`.

**What:** Number of domestic properties at April 2016 in each NI SOA, broken down by capital value band. **LPS confirms the eight Capital Value bands are equivalent to Council Tax Bands A-H** — so this integrates cleanly with VOA (E+W) and NRS (Scotland) data without methodology divergence.

**Page:** https://admin.opendatani.gov.uk/dataset/northern-ireland-capital-value-bands-april-2016

**Direct CSV download used:**
https://admin.opendatani.gov.uk/dataset/3ce743c4-345e-4720-89c6-8dd97ebe24de/resource/5ee621bf-dd42-4b80-9b11-f152188e1879/download/soa-by-council-tax-band-april-2016.csv

**Size:** <1 MB CSV

**Validation:** 7,120 rows = 890 NI SOAs × 8 capital-value bands. Columns: `SOA2001`, `SOANAME`, `Capital Value`, `Number_of_Properties`.

**Caveat:** April 2016 data — no newer SOA-level capital value file published. NI capital values are based on 1 January 2005 valuations anyway, so the relative distribution is stable. Document the dating limitation.

---

### 11. NI Annual House Prices by Electoral Ward

**Status:** Downloaded — on disk as `data/NI Annual House Prices by Electoral Ward/` (11 `*_all-sales.csv` files, one per Local Government District).

**What:** Annual descriptive house price statistics (min, lower quartile, median, mean, upper quartile, max) for each calendar year 2005–2024 across 462 NI electoral wards. Better resolution than UK HPI for NI (UK HPI gives only LA level).

**Page:** https://admin.opendatani.gov.uk/dataset/northern-ireland-annual-descriptive-house-price-statistics-electoral-ward-level

**Department of Finance alternative:**
https://www.finance-ni.gov.uk/publications/annual-ward-district-electoral-area-and-local-government-districts-statistics

**Action completed:** Downloaded the 11 **All Sales** CSVs (one per Local Government District).

**Size:** <5 MB total across all files

**Validation:** 11 files, 9,240 rows, 462 district+ward pairs, years 2005–2024. Columns include `District`, `Ward`, `SaleYr`, `Ward_VerifiedSales`, `Reporting_MinPrice`, `Reporting_LQPrice`, `Reporting_MedianPrice`, `Reporting_MeanPrice`, `Reporting_UQPrice`, `Reporting_MaxPrice`.

---

### 12. McLaren UK total registrations 2014–current (internal)

**Status:** Supplied — on disk as `data/McLaren Only monthly registrations file.csv`; processed into `_cache/mclaren_cycle_index.csv` using 2017 onward.

**What:** UK-wide McLaren registrations by month, by segment, 2014 to current. Used to construct the cycle index per Issue 5 Decision N.

**Source:** Internal McLaren CRM / sales system

**Format:** Monthly granularity, by segment, full UK total (not by sector)

**Action:** Complete.

---

## Files completed (for reference)

### ✅ Component 1 — ONSPD November 2025
File: `ONSPD_NOV_2025_UK`
Size: 1.34 GB
Geographic foundation — joins postcode → sector → LSOA → MSOA → LA → ITL2 → lat/long.

### ✅ Component 2 — ONS MSOA Income FYE 2023
File: `MSOA INCOME`
Size: 1.77 MB
Net household income at MSOA level for England + Wales. Released 10 December 2025.

### ✅ Component 3 — VOA Council Tax Band H 2024
File: `Number of properties by Council Tax band, local authority and lower and middle super output area`
Size: 3.97 MB
LSOA-level Band H counts for England + Wales as at 31 March 2024.

### ✅ Component 4 — UK HPI (Local Authority level)
Files: `UK-HPI-full-file-2026-02 - LA LEVEL` and `UK-HPI-full-file-2026-02_from Jan 1995`
Size: 32.8 MB each
Monthly average prices per LA, full UK coverage. **Note:** Both files appear to be ~32.8 MB — likely same data with different filenames. Only need one for processing.

### ✅ Component 5 — Land Registry Price Paid (complete file)
File: `pp-complete (1) - PRICE PAID`
Size: ~5 GB
Every E+W property transaction since 1995. Will filter to last 10 years during processing per brief Issue 2 Decision G. No headers — column structure documented in brief.

### ✅ Component 6 — NRS Scotland Dwelling Estimates by Data Zone
File: `dwelling-est-by-2011-dz-05-24`
Size: 16.44 MB
Number of dwellings in each Council Tax band (A through H) for every Data Zone in Scotland, 2005–2024. Scotland uses same A-H system as E+W.

### ✅ Component 7 — NRS Scotland Household Estimates by Data Zone
File: `household-estimates-by-2011-data...`
Size: 7.09 MB
Household counts per Data Zone — used as weights when aggregating Band H proportions to postcode sectors.

---

## Notes on link reliability

If any remaining link fails:
- gov.uk pages sometimes rename — fall back to parent collection page
- OpenDataNI: use `admin.opendatani.gov.uk` subdomain (not `www.`)
- NRS direct media URLs are stable but verify file dates match (currently 2024 release)

If a link breaks, message me with the broken URL and I'll find a working replacement.

---

## Once everything is collected

All public/open-data inputs are now collected. The only remaining data item is the internal McLaren UK-total monthly registrations extract (#12).

Drop me a message with confirmation of your folder contents and we'll begin processing — starting with ONSPD as the geographic foundation, then layering in components per the brief's Phase 3 sequence.

The analytical build has now been executed. See `START_HERE.md`, `DECAY_FIT_REPORT.md`, and `DECAY_OUTPUT_STRESS_TEST.md` for current outputs and next steps.

---

## Optional cleanup

You have two HPI files of identical size (32.8 MB each). They're likely the same data with different names. You can probably delete one to clean up — but no rush, it's not blocking anything.
