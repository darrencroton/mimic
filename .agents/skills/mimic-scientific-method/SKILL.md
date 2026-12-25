---
name: mimic-scientific-method
description: The discipline that turns a hunch into an accepted scientific result in Mimic - evidence design, not test mechanics. Load when a task involves claiming parity, correctness, or improvement of any physics output; comparing Mimic runs against each other, against original SAGE, or across formats/simulations; deciding whether an output difference is a bug, chaos, or acceptable noise; designing a tolerance; regenerating a baseline; float vs double / ULP-level reasoning about numerical differences; conservation checks; investigating "the numbers changed"; or proposing/retiring a physics experiment. Also load before writing any commit message or report that makes a scientific claim.
---

# Mimic Scientific Method

The project's one confirmed non-negotiable evidence bar (project owner, 2026-07-03): **numbers before claims**. No parity, correctness, or improvement claim rests on eyeballed plots — every claim is backed by a measured comparison with stated tolerances. This skill is how to produce those numbers: comparison recipes, tolerance design, precision reasoning, and the discipline for accepting or retiring an idea. The methods here are distilled from Mimic's own completed investigations (full stories: `mimic-failure-archaeology`).

## When to use / when NOT to use

Use for: designing the evidence for any scientific claim, interpreting numerical differences, tolerance and baseline decisions, planning discriminating experiments, adversarial review of your own conclusion.

Do NOT use for:
- Running the test suites or writing tests mechanically — see the `mimic-validation-and-qa` skill.
- The measurement tools themselves (comparators, inspectors, fuzzer) — see the `mimic-diagnostics-and-tooling` skill.
- What the physics means — see the `mimic-sam-reference` skill.
- Whether/how a change is gated — see the `mimic-change-control` skill.
- Calibrating a model against observations with the bench (which parameter values fit, what a fit implies, what it costs) — see the `mimic-calibration` skill; this skill's bar still applies to what it reports.

## First actions

1. Write down the claim you intend to make, as a sentence with a number in it, BEFORE running anything ("X is within 1e-6 relative for ≥90% of galaxies per property", "conservation holds to 0.1%", "runtime improves ≥20% on the default run").
2. Predict the numbers. If you cannot state what you expect to measure and why, you are not ready to run.
3. Identify the comparison population and the matching key (section 1) — a comparison without stable identity is a plot, not evidence.
4. Decide the tolerance and its justification (section 3) before seeing the result, not after.

## 1. The comparison recipe (Mimic's proven pattern)

The sage16-against-SAGE comparison is the house method (its record is in `mimic-failure-archaeology`); reuse its structure for any two-run comparison:

1. **Fix the configuration.** Audit that both runs use identical parameters, cosmology, snapshot lists, and input trees before comparing outputs. Configuration diffs masquerade as physics diffs.
2. **Match objects by stable identity, never by array order.** Within one Mimic lineage, use `UniqueGalaxyID` per snapshot (the cross-run identity; independent of MPI layout). Across different codes without shared IDs, match by invariant physical tuples — the sage16 comparison matches on (Pos, Len, Type) per snapshot, which was unique in both outputs with a 100% match rate. Report the match rate; unmatched objects are findings, not discards.
3. **Compare per-property, per-object; aggregate second.** The strongest statistic is the fraction of matched objects bit-identical per property, then percentile relative differences (median, p99). Distribution-level agreement (mass functions) is the WEAKEST evidence — populations can agree while every galaxy is wrong.
4. **Iterate fix-and-measure.** One change, full rerun, re-compare against the unchanged reference. Never batch fixes into one measurement — you lose attribution.
5. **Explain the residuals or you are not done.** The sage16 comparison's endpoint is not "100%": at z=0, 90–100% of galaxies were within 1e-6 per reservoir and size property (46–86% bit-identical), with residuals *identified* as (a) float-ULP noise (~1e-7 relative, p99 1e-6 to 1e-5) at known float storage boundaries and (b) ~0.1% of galaxies flipping discrete threshold decisions (merge-vs-disrupt) under 1-ULP perturbation — chaotic amplification, equally "correct" in both codes, including an expected one-galaxy count difference at z=0. A residual you can name is a result; a residual you can't is an open bug. Mimic's architecture takes precedence over bit-exactness with a reference code: when a deliberate framework choice loosens per-galaxy agreement, as the precision widening did for `sage16` (dated in Provenance and maintenance), the claim rests on the scientific outcomes holding (population totals and distributions measured against the reference), and the owner decides whether they are close enough (`mimic-failure-archaeology`, incident 1).

## 2. Conservation, consistency, and sanity checks

Cheap invariants that catch large classes of error; run them before fine-grained comparison:

- **Mass/metal budget**: for a model that evolves baryon reservoirs, for any reservoir change, sum sources and sinks across the affected reservoirs; the pipeline moves mass between ColdGas/HotGas/EjectedGas/Stellar/BH/ICS and creates it only via infall. The reincorporation-precision investigation accepted per-halo diffs of 2–12% only after verifying aggregate mass and energy conservation agreed to 0.01–0.22% — redistribution/timing, not creation or loss.
- **Unit consistency**: the core scientific test verifies `Vvir² ≈ G·Mvir/Rvir` to 1% with G taken from the run's own schema — reuse that pattern for any new derived quantity.
- **Range and finiteness**: NaN/Inf anywhere is a hard fail; declared `range:` bounds with `sentinels` exemptions catch sign errors and unit slips (`tests/generated/property_ranges.json` drives this automatically for output properties).
- **Monotonicity and causality**: check cumulative quantities against their documented loss channels. `sham`'s `ShamMpeak` is cumulative; its independently matched `StellarMass` can decrease between output snapshots.

## 3. Tolerance design

A tolerance is a claim about the noise floor; derive it, don't pick it to pass.

| Comparison class | Justified tolerance | Basis |
|---|---|---|
| Same code, same machine, deterministic path | bit-identical (rtol 0) | Nothing legitimate varies |
| Committed baseline, same platform | rtol 1e-6, atol 1e-10 | Float storage ULP accumulation (framework defaults) |
| Same baseline across platforms (macOS↔Linux) | rtol 1e-3 | Measured on Linux (Ubuntu 26.04, x86-64, gcc): at most 3.3e-4 on every sage26 baseline property but four ill-conditioned ones (`tcool`, `CoolingRate`, `CGMgas`, `MetalsCGMgas`: up to 1.43e-3, in one or two galaxies at snapshot 63) that its baseline test holds to 1e-2 — this is why CI sets `MIMIC_BASELINE_RTOL=1e-3`; it was measured, not chosen |
| Exact conservation laws | ~1e-10 | Arithmetic roundoff only |
| Approximate physical relations | ~1e-2 | Model discreteness (substeps, thresholds) |
| Literature/observation comparison | ~0.5 (dex-scale) | Systematic uncertainty dominates |

Rules: state the tolerance's basis in the test/report; use a warn band (`warn_rtol`) rather than silently widening a gate; a measurement that fails a strict local gate but passes a relaxed CI gate is a finding to investigate, never a reason to relax locally.

## 4. Precision reasoning (scientific C for this codebase)

The float/double discipline that Mimic's history proves matters:

- **A float stores ~7 significant figures.** Comparisons of nearly-equal physical quantities (`a > b` branch decisions) at float precision can flip on rounding — an orphan Rvir/Vvir freezing bug in core inheritance is the worked example, which float storage hides and double storage exposes (record in Provenance and maintenance).
- **Storage precision ≠ arithmetic precision.** SAGE computes in double locals and stores float; matching it bit-for-bit required Mimic's transport properties to be double so `float += double` arithmetic matched. When mirroring another code, audit the precision of every *intermediate*, not just stored fields.
- **Widening a field is a campaign, not an edit.** Every local copy in every module re-narrows silently (`float vvir = halo->Vvir;`). After widening: grep modules for local copies, then run the FULL suite — a silent re-narrowing is caught only there.
- **Never widen beyond the source data.** Catalog fields carry the precision the catalog wrote (~7 sig figs for ctrees ASCII); a double container adds zero information. Verified once, settled — cite the precedent (`mimic-failure-archaeology`, don't-widen decision) instead of re-running it.
- **ULP-level residuals are a signature, not noise to wave at.** ~1e-7 relative differences localized at known float boundaries = expected; the same magnitude appearing where everything should be double = a re-narrowing bug. Location tells you which.
- **Discrete thresholds amplify chaos.** Any `x > threshold` branch converts 1-ULP input differences into O(1) output differences for individual objects. Quantify how many objects sit on flipped branches; a handful in tens of thousands is expected behavior near thresholds, a systematic drift is not.

## 5. Adversarial refutation and negative results

Before accepting your own conclusion:

1. **One mechanism must explain ALL observations — including the negatives.** In the sage16 comparison the dominant cause (the truncated `1.414`) was accepted because it predicted the observed 3e-4 systematic offset in *every* disk radius AND its downstream fingerprint in the SF threshold; causes that explained only part of the pattern kept hunting.
2. **Ask what your hypothesis forbids.** If your fix is right, which properties must be UNCHANGED? Verify those too. The reincorporation fix was validated both by the ~90 halos that changed *and* by conservation holding on the aggregate.
3. **Write up negative results as decisions.** A negative result such as the ctrees-precision investigation's (no code change; "no real gain, don't widen") is the citation that stops anyone re-spending that effort. A retired idea gets: what was tried, what was measured, why it lost, and where the evidence lives (commit message, archived report, or `mimic-failure-archaeology`).
4. **Stress the machinery separately from the science.** `scripts/fuzz_pipeline.py` exists to refute "the framework handles any pipeline" claims mechanically (random and dependency-closed module subsets, seeded replay). Use it after core dispatch/validation changes so scientific comparisons aren't polluted by framework bugs.

## 6. The idea lifecycle (as this project actually runs it)

1. **Hypothesis with predicted numbers** (section: First actions).
2. **Cheapest discriminating experiment first** — mini-Millennium or a micro-Uchuu package, one variable at a time; the micro-Uchuu format triplet discriminates reader effects from physics effects.
3. **Evidence at the bar** — sections 1–5; measured, residuals explained, negatives checked.
4. **Adoption through change control** — gates, tests, and (if outputs changed) justified baseline regeneration in the same commit (`mimic-change-control`, `mimic-validation-and-qa`). Structural work is planned under the owner's development pathway in `docs/dev/`; plans are ephemeral and never a source of facts.
5. **Or documented retirement** — a written negative result (point 3 above). Silence is the only unacceptable outcome: it guarantees the idea gets re-fought.

Claims about Mimic made externally (papers, READMEs) follow the same bar: state what was measured (e.g. "83–99.9% of galaxies within 1e-6 per property and mass functions within 1%, against Croton et al. 2016 SAGE on mini-Millennium at z=0"), and never report a within-tolerance fraction as bit-identical, and label anything unmeasured as open/candidate — see `mimic-docs-and-writing`.

## 7. What the `hod` and `sham` packages claim, and what they do not

Both are framework demonstrations with published inputs, and the evidence they carry is self-consistency, not observational agreement. Cite exactly this much and no more.

- **`hod` claims:** the realised occupation, number density and satellite fraction reproduce the Zheng, Coil & Zehavi (2007) `Mr < -20` law with the Duffy et al. (2008) NFW placement, within the Poisson and binomial scatter the host counts imply (the audit line, which only `hod` runs configured with the `post_snapshot` callback produce, and on the real micro-Uchuu box every `<Ncen>`, `<Nsat>` and `<Ntot>` bin with at least 50 hosts within 3 standard errors of the law); the draws are bitwise repeatable and independent of traversal order. **It does not claim:** an SDSS-calibrated mock, clustering or satellite-profile agreement with observations, any effect of halo mass definition (the fit uses 200x mean density, the catalogue's `Mvir` is its own virial mass) or cosmology, or any secondary-property occupation. The measured horizontal real-box `hod` run is single process and fully resident.
- **`sham` claims:** the ranked population recovers the configured Baldry et al. (2012) target over the range of mass that the ranked candidates populate, converted to the simulation's `h`, with zero scatter and no orphans (measured 2026-12-25 on the real micro-Uchuu box at snapshot 49: the per-0.25-dex counts agree with the target's expectation within one galaxy in every bin wholly inside the assigned range, `10^8.27` to `10^11.65 Msun`, with no candidate left without a mass; nothing is recovered below that range, though the target's floor is `10^8 Msun`, because the candidates run out). Recovering a target on the population that was ranked against it is true by construction, within the four limits under *Scientific Status* of `models/sham/README.md`, so it is a check of the machinery (ranking, inversion, units, `h` conversion), **not** evidence of physical correctness. **It does not claim:** that clustering, satellite fractions or the stellar-to-halo relation match observations, any result of the black hole masses on a real box, orphan-inclusive completeness, or any redshift outside `ShamTargetRedshiftMax`.
- **Rules that follow:** state the epoch, the box and the sample flag (`HODGhost == 0`, `ShamGhost == 0`; `BlackHoleMassStatus == 1` for black hole masses) with any number quoted from these packages; label clustering from the packages' figures as real-space `xi(r)` from the shared helper (the figures have no projected `wp(rp)` and no observational overlay; the `sham` README sets projected `wp(rp)`, measured outside the figures, beside published data as description); and do not extend either package's claim to another simulation without running its audit there.

## Provenance and maintenance

Method distilled 2026-07-04 from the project's completed investigations: the sage16 parity campaign and report (archived; chronicle in `mimic-failure-archaeology`), the precision-policy commits (`bf0993fa`, `6cbeafe4`, `4a97d3d0`), and the shipped test-framework tolerances. Re-verify the volatile anchors:

Dated records moved out of the method: the sage16 parity campaign began 2026-06-11; the deliberate precision widening for `sage16` was made 2026-07-01 and the owner accepted the result as scientifically close on 2026-10-23; the core inheritance bug (orphan Rvir/Vvir freezing) was invisible until the fields were widened to double; the reincorporation re-narrowing (commit `6cbeafe4`) was caught only by the FULL suite; the ctrees-precision investigation produced no code change, and its "no real gain, don't widen" record is the citation for that decision.

```bash
grep -n "BASELINE_RTOL_DEFAULT\|BASELINE_ATOL_DEFAULT" tests/framework/harness.py
grep -n "MIMIC_BASELINE_RTOL" .github/workflows/ci.yml          # measured cross-platform floor
grep -n "warn_rtol" tests/framework/comparison.py | head -3
grep -n "1%" tests/scientific/test_scientific.py | head -3       # virial-relation check tolerance
# precision-policy anchors resolvable
git log --oneline -n1 bf0993fa 6cbeafe4 4a97d3d0
python3 scripts/fuzz_pipeline.py --help | head -15
```

The doctrine itself (numbers before claims; residuals explained; negatives written up) is owner-confirmed and durable; only the specific tolerance values and tool flags drift.
