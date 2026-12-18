# WG1: The Observation Tables Checked Against Their Papers

**Status:** Findings in; the owner took every recommendation below on 2026-12-15, and added one modern z ≈ 0 stellar mass function (target-sensitivity check and the floor's between-survey term). The corrections are being written as one change.
**Scope:** Step 1 of [`MIMIC-PAPER-RESULTS-PLAN.md`](MIMIC-PAPER-RESULTS-PLAN.md) (phase G's WG1 in [`CALIBRATION-CAMPAIGN-REVIEW.md`](CALIBRATION-CAMPAIGN-REVIEW.md), section 13): each of the five tables in `observations/` checked against its source paper, the conversions the specs declare checked against the sidecars, and the decisions the owner must take before the sidecars, specs and figures are corrected. When the decisions are taken they are written into step 2 of the paper results plan, the corrections land, and this document leaves for `archive/dev-plans/`.

The five checks were made on 2026-12-15 by five independent read-only sessions, each with the paper's full text (arXiv versions; no publisher PDF could be fetched, and ADS lists no erratum for any of them). Their full reports, with every location, quotation and script, are in `archive/wg1-observations-2026-12-15/`, beside the Baldry authors' data file. The Baldry finding was re-verified by the developer session against that file.

---

## What Was Found

| Table | Numbers | Sidecar | Spec conversion | Verdict |
|---|---|---|---|---|
| `baldry2008_smf` (R3's primary target) | Baldry's systematic range, as Mutch, Poole & Croton (2013, section 4.1.1) used it for MCMC fitting: the masses are the authors' bin centres (mean of Kroupa and Chabrier masses, H0 = 70); `phi` and `sigma_phi` are the midpoint and half-width of the authors' band over four mass estimates (its upper edge raised by 1.13 for the local underdensity), divided by 0.7^3. Verified to 3e-5 against the authors' `gsmf-BGD08.txt`. Using the band as the uncertainty was Mutch et al.'s deliberate choice ("the quoted uncertainties include an estimate of the systematic contributions"), so the numbers are not an error; their +0.26 dex shift to Salpeter was applied in their analysis, not stored | `imf` (Salpeter), `table_h` (1, true of `phi` only; the masses are at 0.7), `redshift` (z ~ 0.1; it is 0.0033 < z < 0.05) and `errors` are wrong | **Data placed 0.050 dex too high in mass**: the conversion reads the stored masses as Salpeter at h = 1 (`table_h: 1`, `imf_shift_dex: -0.26`), and the two slips nearly cancel. The same conversion is in the three `stellar_mass_function.py` figures (`sage16`, `sage26`, `sham`; ported from SAGE's plotting script, so SAGE's own figure of this array likely carries it too, unverified) and the mini-store test spec. SAGE26 v1.0.1's plotting does not use this array | Correct the sidecar and the mass conversion; choose the error model (O1) |
| `muzzin2013_smf` | Matches its SAGEswarm source exactly, and the paper's fits to 0.03 to 0.07 dex; the paper tabulates no binned values (they are Fig. 6, from the authors) | Fill: masses `h_power -2`, `log10_phi` `h_power 3`, errors in dex | Both specs use `function: none`. The correct conversion moves masses -0.076 dex (h and Kroupa to Chabrier -0.04) and densities +0.055 dex | Correct; a good held-back check at z 1.0 to 1.5, a weaker one at 2.0 to 2.5 |
| `driver2018_csfrd` | All 152 cells match table 4 | `h_power 1` (the paper's own unit, `h_0.7 Mpc^-3`); IMF Chabrier; the three error columns are Poisson, cosmic variance and AGN; `edd_bias` is already subtracted | Both specs use `none`: the data sit 0.018 dex low at h = 0.73. It is a **fit** target in both shipped fit definitions, not held back | Correct, and hold it back |
| `smd_marchesini2009_compilation` | All 43 rows match Marchesini's Table 7, in its pseudo-Kroupa normalisation; the figure's IMF factors are right | `h_power 1`, units and IMF filled | The spec applies neither the IMF shift (-0.05 dex) nor h (+0.018 dex). It fails for every model because its surveys disagree far beyond their errors (best possible chi-square 3.3 per point against a limit of 1.5); the model is also genuinely 0.2 to 0.4 dex high at z > 1 | Correct; not fit for a check without an allowance for scatter between surveys |
| `bhbm_scott13_davis19_sahu19` | Davis and Sahu rows are the papers' values; **every Scott row is shifted -0.036 dex** (an h^2 conversion with no basis); **38 galaxies appear twice**; Scott's bulge masses are on a different IMF (about 0.09 dex above Chabrier) | `h_power 0` (individual distances), z ~ 0, IMF mixed | Both specs use `none` on both axes; bin medians move 0.3 to 0.5 dex under defensible treatments | Rebuild from the papers, or drop |

**What runs through all five.** Every table's errors are statistical only (Poisson, photometric, at most cosmic variance), so with `sigma_disc: 0` almost no model passes, whatever its parameters. The discrepancy floor of WG2 is therefore what makes any check meaningful. And four of the five spec conversions are wrong or missing: the review's finding that the conversions were copied rather than derived holds for every table.

**Two rules a correction must follow.** A sidecar whose `h_power` becomes non-zero makes the bench refuse a spec that converts that column with `function: none` (`bench/mimic-bench/target_kinds.py`, about lines 347 to 375), so each sidecar lands in the same commit as its spec conversions, the fit definitions and `bench/mimic-bench/tests/test_observations.py`, which pins the current `not stated` values. And every one of these edits changes the identity of every fit that uses the table, which step 3 expects.

---

## Decisions for the Owner

Each with a recommendation. The ones marked **gate** must be decided before the corrections can be written; the rest have a default the corrections will take unless you say otherwise.

### O1. Baldry: the primary target (gate)

| Option | For | Against |
|---|---|---|
| **(a) Baldry et al. 2008 from the authors' file** (`gsmf-BGD08.txt`: central `phi`, Poisson error, the band kept as columns), `table_h 0.7`, no IMF shift | Continuity with SAGE and `sage16`'s published calibration (Croton et al. 2016), which Result 3(a) compares with; SDSS area, so a well-measured massive end; the authors' own numbers | Needs a new `source:` kind in the observations README (an author's data file) |
| (b) Baldry et al. 2012 (GAMA), Table 1 | Tabulated in the paper; Chabrier; deep | Small area, noisy massive end, no cosmic variance in its errors; breaks continuity with SAGE |
| (c) Li & White 2009 | h-units, cosmic-variance errors from Millennium mocks | Only its fit is tabulated, not the binned points |

**Recommendation: (a).** Within it: fit with the Poisson error (column 4) and let the WG2 floor carry the systematics, which is what the floor is for (keeping Mutch et al.'s band as the error, beside a floor from measured sources, would count the mass-estimate systematic twice; keeping the band and no floor is the defensible alternative, and the one SAGE's calibrations used); do **not** apply the 1.13 renormalisation (it was applied only to the band's upper edge, and is a systematic the floor should cover); apply **no** Kroupa-to-Chabrier shift (the masses are a mean of the two, and the residual of about -0.02 dex is inside the systematic range). Correct the three figures' conversion in the same change: under your ruling of 2026-12-10, Mimic mirrors upstream physics quirks, never presentation mistakes, and this is one.

### O2. What "checked" and "stated" mean (default)

Muzzin's and Baldry's binned values are in no table of their papers (they come from the authors), and several h powers follow from a stated H0 and units rather than being written out. **Recommendation:** `checked: "yes: ..."` names exactly what was compared (for example "values against the authors' data file for Fig. 6; conventions from section 3 of the paper"), and an h power derived from the paper's stated H0 and units counts as stated, the sidecar saying so. The observations README's rule is amended by one sentence to match.

### O3. Result 3's held-back checks (gate)

**Recommendation:** the fit is the z ~ 0 stellar mass function alone; the held-back checks are Muzzin's mass functions at z 1.0 to 1.5 and 2.0 to 2.5, and Driver's star formation rate density (moved out of both shipped fit definitions). The stellar mass density is corrected but is **not** one of R3's checks: it needs a model of the scatter between surveys before a failure means anything, and it is close to redundant with the star formation rate density, whose integral reproduces it (Driver et al. 2018). The black-hole–bulge relation is a check only if O5 rebuilds it.

### O4. Muzzin: the cosmology difference (default)

The paper assumes Omega_m = 0.3 against Millennium's 0.25, which leaves about +0.03 to 0.04 dex in mass and -0.06 to -0.08 dex in density at z > 1 (the checking session's calculation, not the paper's). **Recommendation:** convert h and IMF only; record the Omega_m residual in the sidecar and count it among the sources of that statistic's floor rather than writing a new conversion function.

### O5. The black-hole–bulge table (gate)

| Option | |
|---|---|
| **(a) Rebuild from Davis et al. 2019 and Sahu et al. 2019 only** | 82 galaxies, one IMF (Chabrier) and one band (3.6 micron); drop Cygnus A as Davis et al. do; 0.5 dex bins over 10^9.5 to 10^11.5 with `min_count` 10; model side the total `BulgeMass` |
| (b) Keep the shipped file, documented | Mixed IMFs, an unexplained shift and duplicates: not defensible as a check |
| (c) Drop it from Result 3 | Simplest; it was never fitted |

**Recommendation: (a)**, as a low-weight check, with the pseudobulge caveat in its sidecar. If you would rather keep phase G small, (c) costs Result 3 nothing.

### O6. Driver: how the error components combine (default)

The paper displays its three errors "added linearly" and gives no combined sigma. **Recommendation:** keep the linear sum the fit definitions already use, and rename the columns to what they are (`err_poisson`, `err_cosmic_variance`, `err_agn`), since the CSV header changes anyway.

### O7. New tables (WG4) (default)

**Recommendation:** none now. A gas fraction, HI mass function or quiescent fraction answers no question Result 3 asks; each enters when a question needs it.

### O8. The decisions of step 2 that follow from these

Your step 2 of the paper results plan stays yours: the amendment of decision 5 (the floor without the substep residual; recommended), WF7 as decided on 2026-12-04 (recommended), the `sage26` numerics axis (one fixed-scheme template per point, as the manual recommends), and the standard of a fit: since 2026-12-17 you write none in advance and step 3 does not wait for one; the Campaign Manager records its own before its runs and never loosens it, and you judge it when the results are in (this replaced the earlier rule that you write one first and keep it outside every repository). The findings above add one input to the floor: every table's errors are statistical only, and Muzzin's leave out the systematics its paper calls dominant.

---

## What Follows the Decisions

One change, reviewed by the external panel before it lands: the corrected and replaced tables and sidecars, the README's rule and source kind, the spec conversions with their witnesses, the three figures' conversions, the test pins, and `make tests-bench`. The calibration specs themselves are re-written at step 3 with the floors, so the spec edits here are only those a sidecar edit forces.
