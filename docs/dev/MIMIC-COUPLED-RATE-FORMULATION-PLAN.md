# Mimic Coupled Rate Formulation Plan

**Purpose:** Hold what is known and decided about putting real models on the rate mode: for the forks of `sage16` and, if wanted, `sage26` in [Result 3](MIMIC-PAPER-RESULTS-PLAN.md#result-3-recalibration-when-the-numerics-change).

**Status:** Active, revised 2026-12-27. The rate mode is built and released (v1.7), and since then a transfer can take from the FoF central and the mode's memory is limited. No model package uses it yet. The formulation in full is in the archived brief, `archive/dev-plans/MIMIC-COUPLED-RATE-FORMULATION-PLAN-2026-11-23-stage-1-brief.md`.

---

## Why

Mimic evolves galaxies by walking a configured list of modules, each reading the galaxy's state and writing its effect back before the next runs. The scientific result therefore depends on the order of execution. For a prescription that is a rate, that dependence is a splitting artefact, and it shrinks with the time step. Two facts make it concrete:

- **The shipped `sage16` is not converged.** At its ten fixed substeps, total z = 0 stellar mass on mini-Millennium was 66% above its value at 1,000 fixed substeps; the mass function differed by 0.08 dex RMS below the knee and by 0.4 to 0.8 dex above it; the fixed and dynamic schemes converged to one answer, roughly first order in the step (measured 2026-11-10 with no commit or machine recorded, so Result 3's second milestone measures it again).
- **Calibrated parameters absorb the residual.** `sage16`'s parameters were tuned against that pipeline, so some part of every calibrated value compensates for numerics. Order dependence itself has not been measured for a shipped model.

The question the forks answer, and the Mimic paper reports (owner, 2026-11-23): when the same physics is integrated as one coupled system, with its accuracy set and measured and its result independent of module order, how far must the parameters move for the model to fit the same observations?

---

## What Exists: the Rate Mode

The mode as built is specified by the Doxygen of `src/core/rate_integrator.h`, `src/core/rate_assembly.h` and `src/core/module_registry.h`, explained in the Developer Guide's [Rate Callback Contract](../DEVELOPER-GUIDE.md#rate-callback-contract), stated as principle in [`docs/VISION.md`](../VISION.md), and exercised by `make tests-rate`. In short:

- **Modules declare transfers, not updates.** A `process_rates` module declares conservative transfers between reservoirs in `module_info.yaml` and returns their rate coefficients from a pure callback; the core assembles every rate module of the phase into one system and integrates it across each substep with error control.
- **A transfer out of a reservoir is a specific rate,** a non-negative coefficient times the donor's content, so a reservoir cannot go negative and nothing is clamped. A constant drain, `min(demand, available / dt)` and any law that empties a reservoir in finite time cannot be declared.
- **A law is a function of the state, the forcing, the parameters and the time,** with no side effects and no view of the solver's step or a substep index.
- **One rate phase at most; discrete phases keep their modes and their order.** Jumps (mergers, disruption, instabilities) run at segment boundaries. A substep is a segment, so `SubSteps` now sets the cadence of jumps.
- **The integration domain is decided from declared metadata:** each galaxy alone, or the whole FoF group as soon as a transfer goes to or takes from the central or a law reads it. A transfer never runs from the central to a satellite, and one out of the central runs over the central's time interval. A group that needs more than 4 GiB of scratch is refused, never split.
- **Two schemes:** an explicit positivity-preserving scheme, the default, and a linearly implicit one, first order and experimental.
- **A conservation ledger** closes every conserved total over each rate segment, where a failure names its cause and commits nothing, and checks over the discrete phases that a total changes only where a module declares it.
- **What is proven:** on a model-neutral fixture only. Permuting the rate modules gives bit-identical output on one binary, across both drivers, MPI task counts and chunk counts. No model package uses the mode, and no production cost is measured.

---

## What Is Decided

1. **The published packages are not converted.** `sage16` and `sage26` stay as published; a published model's numerics are part of what was published. Each fork is a new package beside its parent (`sage16rate` first), and the parent is its reference.
2. **The forks are not released as new published models.** They develop the tools and the workflow, and the Mimic paper reports what they show (owner, 2026-11-23, amending the decision of 2026-11-12). `sage16` and `sage26` are equal for results: the work is developed on `sage16`, the final results are run for both models, and what the paper includes is decided from them. `sage26rate` is optional and never holds up the paper (owner, 2026-12-26). A fork lives on a tagged branch, not on `main`.
3. **Each fork is calibrated with the calibration instrument, against the same observations as its parent,** and the two are compared calibration against calibration (owner, 2026-11-23). The fork's baseline is the `sage16` calibration at the shipped ten substeps, `bench/calibrations/sage16-millennium-ss10-r2.yaml`. Each fork is also compared with its parent's own published population results, the target of 2026-11-12, with equal weight: the owner wants to see both, and the published results may prove the cleaner benchmark (2026-11-23). Galaxy-by-galaxy parity is not a goal.
4. **A refusal is a legitimate outcome.** Whether a converged, order-independent `sage16` can fit the same observations, and how far its parameters must move, is not known. "It cannot, for these statistics" is a result.
5. **The rate mode is refined where a fork needs it** (owner, 2026-11-23), before v1.8 as far as can be foreseen (owner, 2026-12-26): a transfer out of the central's reservoirs and a bound on a whole-group component's memory, both done. A need found later becomes v1.8.1. The other candidates are in the backlog's [Rate mode](MIMIC-BACKLOG.md#rate-mode) section.
6. **Modularity is protected.** The calculate, apply and enrich stages of today's splitting recipe disappear under the rate mode, and that must never mean a model-specific monolith: independently selectable physical processes stay separate runtime modules.
7. **The fork's build is not done in advance.** Writing `sage16`'s rate laws, or fixing what the fork will meet, ahead of its campaign removes what the campaign is there to find. This document records what is known, not solutions. The one exception is the Phase 1 trial (owner, 2026-12-26), which exists to find gaps in the core: it is thrown away, and its laws are not given to the campaign.
8. **Standing decisions on the formulation,** taken with the core work and not reopened without new evidence: it is implemented in C in the existing framework (a differentiable backend was assessed and rejected for this purpose, and the side-effect-free law contract forecloses nothing); the core gains no forward-sensitivity service and no runtime-control service; the existing module ABI is frozen and the rate contract is additive; bit-identity is claimed for one binary, never across compilers or platforms; a shared budget that must be allocated, such as infall across a group, stays explicit and model-declared, and the framework gains no arbiter; every existing package and identity gate stays green with the mode unused.

---

## What a Fork Will Meet

From [`SAGE16-PRESCRIPTION-CLASSIFICATION.md`](SAGE16-PRESCRIPTION-CLASSIFICATION.md) and [`SAGE26-PRESCRIPTION-CLASSIFICATION.md`](SAGE26-PRESCRIPTION-CLASSIFICATION.md), and from building the mode. Each is a question for the campaign's build.

- **The split is natural for `sage16`.** Of its eighteen prescriptions ten are rates, four are jumps, three are algebraic and one is forcing; the jumps are few, fire from located guards and are not entangled with a rate. A cascade of jumps ends by construction, with one pass of the discrete phases per boundary, and the question is real: `sage16`'s disk instability does not by itself restore its own guard, and `sage26` has a cascade two jumps deep.
- **The transport scratch properties become declared transfers.** Eight `sage16` properties are fluxes in transit between split operators, with their producer and consumer already recorded in metadata; under the rate mode they stop being galaxy state.
- **Every cap is a finite-step artefact that must become a law satisfying the contract.** The classifications list the load-bearing ones (the joint star-formation and feedback cap, the cooling, ejection, stripping and reincorporation caps, the negative-state repairs in infall), not every one: `sage_apply_infall.c` alone holds several, and the build must find them all. This is the largest single item and it is physics work, a re-derivation and not a port.
- **Two rates are not functions of the state alone:** the radio-mode heating radius accumulates, and supernova feedback consumes the star-formation budget of an earlier module. Both must become state functions or declared couplings before order-independence can hold.
- **Satellites couple to their central** (stripping, reheated gas, metals, and feedback that ejects the central's `HotGas`, which `from_record: central` allows), so for `sage16` the integration domain is the whole FoF group in the common case, and the cost follows.
- **Beyond what the mode supports today:** observer state that depends on the substep count, a redshift held from a row's previous snapshot, rates whose time constant is the snapshot interval, stored relations re-clamped after each debit, a ratcheting heating radius with an order dependence inside one module, and a jump fired by a label inside a budget module.
- **Discrete modules beside a rate phase leave rounding residues below zero** (`sage16` does, in `MetalsHotGas`), which the mode refuses at segment start. The fork's discrete modules clamp their own (owner, 2026-12-26).
- **`sage26` adds** the two-regime CGM with its keyed random draw, FIRE feedback, feedback-free bursts, molecular hydrogen, concentration, intracluster stars and star-formation histories. Its classification was written against the first import (SAGE26 `11b1ae8`); the package now follows v1.1.2, so re-read each class against it before relying on it.

---

## Costs and Risks

None of these is measured on a real model; the fork measures them.

- **Run time rises.** The module pipeline is about 83% of a default `sage16` run on mini-Millennium. The explicit scheme costs four evaluations of the rate laws per step and first tries each segment as one step, so with ten segments each costs at least four evaluations where the split pipeline makes one pass: if an evaluation costs what a module pass costs today, about three and a half times the whole run at the least, and more wherever a segment is cut back through rejections or needs several steps. Against operator splitting of equal accuracy, which the 66% defect puts at hundreds of substeps, the coupled scheme should be several times cheaper.
- **Calibration multiplies that cost.** A calibration is hundreds to thousands of runs, so a fork is likely to be calibrated on a part of a box and confirmed on the whole, at the costs given under [Result 3](MIMIC-PAPER-RESULTS-PLAN.md#data-figures-and-practical-notes).
- **A group steps at the pace of its stiffest member.** With the whole FoF group as one component, a cluster's thousands of satellites share one step sequence. Its memory grows in proportion to its rows: on the fixture 3,000 rows need under 17 MB, and a real model needs more per row.
- **Precision is the persistent memory term.** A reservoir in the rate mode must be a `double`, which widens every galaxy in the pool: the cut Shin-Uchuu's largest forest peaks at 70.96 GB for `sage16`, of which the galaxy pool is 22.9 GB.
- **Jump cadence caps the accuracy.** Inside a segment the error is set by the tolerance; across segments the timing of jumps is first order in the segment count, and no tolerance removes that; locating events inside a segment would, and is a later increment to the core that no list yet schedules. So the time-step study has a different meaning for a fork: `SubSteps` is the number of segments, the curve is expected to be much flatter than the published model's, and any stated convergence says which of the two it measures.
- **A stiff fork may need the implicit scheme,** which is first order today; a second-order scheme on the same solve is the known remedy (backlog, *Rate mode*).
- **A fork's parameters will move.** That movement is the result, not a defect.

---

## To Settle in the Result 3 Brief

The fork is part of the Result 3 campaign, so its brief settles these, or reserves them to the owner by name:

1. **The standard of a fit.** Which observations, held back and fitted, and to what tolerance. The Campaign Manager defines it, records it before the runs it governs and never loosens it. The owner writes no standard in advance and judges the Campaign Manager's when the results are in, and how well it handles a task with no exact answer (owner, 2026-12-17; an eye-based acceptance tool built with an independent agent is optional and holds nothing up).
2. **The comparison with the published model's own results,** kept beside the calibration against observations: its constraint table (the parent's captured statistics, pinned by digest) and its tolerance (on the same trees there is no sample variance, so the floor is the roughness of counting galaxies in bins).
3. **How the parent's parameters correspond to the fork's.** Re-derived laws add, remove and redefine parameters, since a cap becomes a law with its own constant, so "how far the parameters must move" needs a stated correspondence, and the shifts are to be attributed to the changes that caused them. What a comparison of two calibrations reports (the regions the observations allow as well as the best points) is settled here too, from what the instrument provides.
4. **How the core is refined inside the campaign:** which rate-mode changes it may make itself under the identity gates, and which come to the owner. The backlog's open items are its starting list.
5. **What "converged" and "order-independent" are shown by:** the tolerance and segment-count scans, and the permutations of the rate modules, on which data. Module-order dependence of the published, split pipeline is not part of the time-step study; if it is measured it is an independent measurement (owner, 2026-11-23).
6. **Cost gates:** what a calibration of the fork may spend, on which part of which box, before the owner is asked.
7. **The hold-out discipline:** what the campaign may not read (this directory among it), so that its build and its judgement are its own. **What it may read:** unlike the four lab campaigns, it has literature access through ai-agent-science's `literature`, `frame` and `readers` skills, for example to re-derive the fork's laws (the owner, 2026-12-10). The brief says so and the sandbox allows ADS/SciX and its token. The targets phase G froze stay out of its reach.

---

## Inputs

- [`SAGE16-PRESCRIPTION-CLASSIFICATION.md`](SAGE16-PRESCRIPTION-CLASSIFICATION.md) and [`SAGE26-PRESCRIPTION-CLASSIFICATION.md`](SAGE26-PRESCRIPTION-CLASSIFICATION.md): every prescription of both models classified, with the caps, the impure rates and the cross-galaxy couplings cited by file and line.
- [`MIMIC-BACKLOG.md`](MIMIC-BACKLOG.md#rate-mode): the rate mode's open follow-ups, each with what would accept it.
- The archived brief named under *Status*: the formulation, the state kinds, the ledger, the integrator, the tolerance and step policy, the proving fixture and the prior art.
