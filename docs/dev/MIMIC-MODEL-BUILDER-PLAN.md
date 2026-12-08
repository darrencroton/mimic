# Mimic Model Builder Plan

**Status:** Long-term planning brief, not an implementation plan. **Proposed for retirement:** the architecture document's open decision 3 ([Decisions](AGENTIC-SCIENCE-ARCHITECTURE.md#decisions), *Retiring the model-builder plan*) recommends retiring this brief at its stage 3, with the eight requirements below carried word for word as the clauses of a build brief; the re-review this brief has been due since 2026-08-12 is folded into that decision. The science-campaigns map (2026-11-10, archived 2026-11-21) proposed reading this brief's orchestration as the *build* class of campaign brief, and `lab-build` (2026-11-19) has since exercised that class.
**Date:** 2026-06-05
**Prototype adopted (2026-10-22):** this brief is pathway step 8. The prototype's design brief (written 2026-10-20, archived 2026-10-24 as `archive/dev-plans/MIMIC-MODEL-BUILDER-PROTOTYPE-2026-10-24-design-brief.md` once campaign mode was built and the campaigns drafted) builds its workflow first as a prototype for the reference-port class, tested on importing SAGE26; it was pathway step 5, done on 2026-11-08. The live contract is ai-agent-coder's `skills/project-manager/references/campaign-mode.md`, and the exercise is the sage26 campaign dossier.
**Prototype exercised (2026-11-08):** campaign sage26 ran to sign-off and the import is merged; the re-review starts from the campaign's retrospective (`/Users/dcroton/Local/git-repos/campaigns/sage26/retrospective.md`) and the post-campaign review's axis 1, after the v1.6 release (the post-campaign work landed on 2026-11-09).

---

## Purpose

This document preserves the essential requirements for a future system that helps build new Mimic model packages from scientific papers. It intentionally avoids tactical tooling choices. Those choices will be made when the work starts, based on the then-current model ecosystem, orchestration tools, hardware, cost constraints, and team workflow.

The model builder should not drive current Mimic architecture except where it reinforces already-valid constraints: stable module interfaces, generated metadata as structural truth, deterministic stochastic physics, strong validation gates, and traceable scientific evidence.

---

## Status And Preconditions

The model builder is not ready to implement. It becomes actionable only after:

- Mimic v1.0 is tagged and the v1.0 baseline is refreshed.
- ~~The dual-driver architecture is implemented and the horizontal driver passes cross-format identity.~~ **Met 2026-08-12.**
- A science-gate prototype exists and has been validated on at least one trusted model or module. **A candidate mechanism is now on record: the emulator brief of 2026-08-20 (`MIMIC-EMULATOR-PLAN.md`, archived on 2026-12-08 once the instrument it led to, `bench/mimic-bench/`, was on `main`).** It was a brief, not a prototype; its own measurement spike has passed (2026-11-11) and its evaluation boundary and first method are in Mimic as `bench/mimic-bench/` (2026-11-12), but the science gate itself still does not exist — so this precondition is still unmet, but it is no longer unaddressed. Since 2026-11-23 the campaign `calibration` builds the calibration instrument from the bench and tests it on a planted truth (the instrument is frozen, then it must recover parameter values drawn afterwards, on a trusted model): that is evidence for the candidate mechanism, not yet the gate, whose relation-by-relation validation is still owed.
- The team has reviewed which orchestration and model-serving tools are appropriate at that time.

Until those conditions hold, this document is a requirements brief and design checklist.

Before promoting this brief to an implementation RFC, refresh it against the tagged v1.0 baseline and any pre-v1.0 chunked-output changes. Do not revise tactical tooling or workflow details now based on work that has not landed.

---

## Essential Idea

The builder should turn a paper plus a goal statement into a traceable, tested Mimic model package through a gate-driven workflow:

1. Extract equations, parameters, units, calibration targets, validation figures, assumptions, and ambiguities from the paper.
2. Produce a model specification and implementation plan for human approval before writing production code.
3. Implement one physical process at a time in isolated workspaces.
4. Run code gates, generated-code gates, metadata validation, tests, and science gates repeatedly until failures are resolved or a real scientific judgement call is reached.
5. Produce a final scientific quality report linking every implemented claim to paper evidence and validation results.

The core principle is that "done" must be defined by evidence and gates, not by an agent or developer claiming the implementation looks plausible.

---

## Non-Negotiable Requirements

### Traceability

Every formula, parameter, unit conversion, redshift dependence, calibration target, and implementation decision must be traceable to a paper location, reference implementation, or explicit user decision. Ambiguities must be preserved rather than silently resolved.

### Stable Mimic Contracts

The builder must work with Mimic's existing model/package boundary, module metadata, generated property system, and module ABI. It must not require changing ordinary module call signatures or hand-editing generated code.

### Isolation

Campaign state, ledgers, intermediate drafts, worker logs, and failed attempts should not pollute the Mimic product repository. The future implementation should use a separate orchestration environment or an equivalently isolated workspace model. Mimic should receive a clean branch or patch series with source, metadata, tests, plots, and reports.

### Human Approval Before Production Code

The first hard gate is a human-approved model specification. The builder may parse, search, draft plans, and identify ambiguities before approval, but it should not make production Mimic changes until the plan is accepted.

### Deterministic Stochastic Physics

Any stochastic module must use stable per-halo or per-FoF seeds. Traversal-order RNG streams are incompatible with dual-driver cross-format identity and must not be introduced.

### Honest Calibration

Calibration is a scientific workflow, not a purely mechanical pass/fail test. The builder may search within paper-stated priors and report best-effort fits, but target weighting and unresolved trade-offs are scientific decisions that must be escalated.

### Gate Trustworthiness

A science gate may auto-clear a relation only if the chosen tolerance has been validated to catch realistic injected errors for that relation. Otherwise the relation remains review-class evidence, not a mechanical pass.

### Protected Institutional Memory

If the builder compounds reusable model knowledge across builds, promotion into that shared store must be gated harder than ordinary task advancement. A subtly wrong model that passes the quantitative gates could otherwise be promoted and poison every future build. Even in an otherwise autonomous run, promoting a recipe into shared memory should require an explicit human sign-off.

---

## Gate Stack

### Code Gates

The builder should drive Mimic's existing hard checks:

```bash
make MODEL=<name> SIMULATION=<name>
make MODEL=<name> SIMULATION=<name> check-generated
make MODEL=<name> SIMULATION=<name> validate-modules
make MODEL=<name> SIMULATION=<name> tests-unit
make MODEL=<name> SIMULATION=<name> tests-integration
make MODEL=<name> SIMULATION=<name> tests-scientific
```

Long-running output must be captured under `archive/test-logs/`, exit codes must be checked explicitly, and failing tests must be treated as real problems.

### Science Gates

The builder needs a science-gate layer that does not yet exist as a complete mechanism. It should include:

- Physical invariants such as non-negativity, mass/metal/baryon conservation where applicable, physical ranges, and unit consistency.
- Figure or relation parity against digitised paper targets where tolerances can be defended.
- Regression checks against trusted baseline output where physics is shared.
- A structured report of deviations, uncertainties, and failed or review-class relations.

**An emulator-based candidate for part of this layer is on record.** The emulator brief (`MIMIC-EMULATOR-PLAN.md`, archived on 2026-12-08; the bench's manual, `bench/mimic-bench/README.md`, describes what was built from it) proposed emulation with history matching (a Gaussian process primary since 2026-11-12, Bayes linear a comparator) to answer whether a model package is *well-posed* — whether its parameters are identifiable, whether its degrees of freedom are supported by the constraint set, and which observables constrain which physics. That is a different question from the relation-parity checks above and complements them: it needs no trusted baseline, which is what a novel model requires, and it combines multiple constraints without a weighted-sum objective, though the per-observable discrepancy budget is where their relative weight then lives (see *Calibration trade-offs* below). It does **not** discharge the injected-error validation problem — an emulator gate needs the same mutation evidence as any other gate here.

Unit consistency deserves first-class weight: a silent unit mismatch has already produced a severe defect in Mimic (the quasar-wind unit error in `sage_agn_physics.h`), so unit-explicit assertions are part of the invariant set, not an optional extra.

Reference parity to a trusted Mimic baseline validates regression and shared behaviour. It does not prove correctness for a novel model whose intended physics differs from the trusted baseline.

---

## Workflow Shape

The future implementation should preserve this staged shape:

| Stage | Purpose | Gate |
|---|---|---|
| Intake | Capture paper, goal, scope, target model package, target simulation, available references, budget, and constraints | Inputs complete |
| Evidence | Extract equations, units, parameters, assumptions, calibration targets, validation figures, and ambiguities | Evidence ledger reviewed |
| Specification | Map paper processes to Mimic modules, properties, parameters, phases, tests, plots, and validation targets | Human approval before production code |
| Scaffold | Create package/module structure, metadata, property definitions, and basic tests | Compile, generation, validation, unit tests |
| Implement | Implement one process at a time in isolation | Per-process code gates and relevant science gates |
| Couple and calibrate | Assemble the model and evaluate coupled relations | Full code gates, science gates, and explicit calibration report |
| Audit and report | Perform independent review and produce a scientific quality report | Remaining risks and decisions documented |

The staged shape is more important than any particular future orchestration tool.

---

## Science Gate Open Problems

These must be solved before the builder can safely auto-clear scientific acceptance:

- **Tolerance selection:** Published relations can differ because of sample variance, assumptions, binning, IMF choices, and digitisation error. A loose tolerance may pass subtly wrong physics.
- **Injected-error validation:** Each auto-cleared relation needs a demonstration that a realistic injected bug or parameter perturbation fails the gate.
- **Novel model validation:** A novel model will not be byte-identical to a trusted baseline. Its acceptance must rest on physical invariants, paper-figure parity where defensible, shared-physics non-regression, and explicit scientific review.
- **Calibration trade-offs:** Multi-relation weighting is not automatically determined by code. If the paper does not define the weighting, the builder must ask.
- **Data availability:** Missing figures, unavailable observational data, ambiguous paper text, or unavailable reference implementations are explicit blockers or review items, not reasons to invent hidden assumptions.

---

## Future Design Choices To Make

When the work becomes active, the team will need to choose:

- The orchestration environment and persistence model.
- The isolation model for Mimic workspaces and integration branches.
- The model/tooling stack for paper extraction, coding, review, plotting, and reporting.
- The reporting and steering channels for long-running campaigns.
- The schema for evidence ledgers, task ledgers, acceptance ledgers, and final reports.
- The storage and promotion policy for reusable model knowledge.
- The cost, privacy, and review policies for any external services.

These are important choices, but they are intentionally not specified here.

---

## Definition Of Fit For Purpose

The model-builder plan is ready to become an implementation RFC only when it can answer:

- What exact science gates exist and which relations can they auto-clear?
- Which relations are review-class because tolerances cannot safely separate correct from subtly wrong?
- How does the builder preserve paper-to-code traceability?
- How does it prevent generated-code drift?
- How does it avoid contaminating the Mimic product repo with orchestration artifacts?
- How does it escalate calibration ambiguity and scientific trade-offs?
- How does it preserve dual-driver determinism for stochastic physics?

Until those answers are grounded in working code, the correct target is a traceable best-effort implementation and calibration report, not autonomous scientific certainty.
