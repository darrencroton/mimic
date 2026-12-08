# Mimic Bench: Vision

**Purpose**: State what the bench is for, how it is used, where its boundary lies and the principles it follows, so that the purpose need not be re-explained in each session; the bench follows the principles of [docs/VISION.md](../../docs/VISION.md) wherever they apply and names the one it follows beside each of its own.

## Vision statement

The bench is Mimic's instrument for finding out what a model can and cannot do against data. Given a model package, a parameter space, and declared statistics and observations, it answers a small set of general questions with answers that can be defended:

- **Attribution.** Which parameters, and so which prescriptions, shape which statistics, in which direction and by how much, and which do nothing.
- **Consistency.** Which parameter choices agree with a declared set of observations to a declared tolerance, how tightly each is pinned, which trade against each other, and whether any choice agrees at all.
- **Consequence.** What the consistent choices imply for statistics that were not fitted.
- **A benchmark.** One justified parameter set, confirmed by real runs, with its fit to what it was fitted to and to what was held back.
- **Comparison.** How two models, or two versions of one, differ, calibration against calibration and never point against point.

It is a general tool of the subject, model-agnostic as the core is physics-agnostic. It is used by a Campaign Manager, or by a person, in science campaigns and exploration on Mimic: on a new model or a refined one, against whatever observations the question needs. No one model, question or paper owns it.

## How it is used

A campaign brings a science question. The Campaign Manager turns it into a model (existing, modified or newly built), the statistics the question is about, the observations that anchor it, and a definition of what counts as a match. The bench then does the general part: it runs the model, stores every run once, emulates the statistics, attributes, constrains, predicts and compares. The Campaign Manager does the particular part: it builds the modules or the model, finds and tables the observations, sets the standard and commits it before the run that decides it, writes any statistic or target peculiar to its question as an extension, and judges and words the verdict.

Three kinds of question show the range. They are illustrations, not a specification.

- **Change the physics and ask what follows.** Implement a paper's prescription as a new module in an existing model, then say what it does to some population, over the parameter choices that keep an agreed fit to agreed observations.
- **Build a model for a purpose and ask what is possible.** Construct a model in several designs, fit each to its anchors, and say which designs can match a further set of observations and whether any of those observations cannot be matched by a model of that kind.
- **Attribute and repair.** Find which prescription most affects a population statistic, whether fixing it damages others against a fixed set of anchors, and whether a change can be isolated that helps with little effect elsewhere.

## The boundary

**The toolkit solves the general problems; the Campaign Manager solves its own.** A capability belongs in the bench when several different campaigns would need it. Anything particular to one question is the Campaign Manager's to build in its campaign, as an extension or a script, and the bench's job is to make that easy, not to anticipate it. The bench will never cover every case and should not try.

In: running and storing, emulation and its validation, sensitivity, the consistent region and its posterior, prediction over a region, the benchmark search, held-back checks, comparison of calibrations, the planted-truth control, selections and limits on statistics, the shared observation tables and their conventions. Out, unless a second campaign needs it: any one model's statistics, clustering, luminosities and colours, new samplers, the search over model designs, and the scientific verdict.

## Principles

1. **A model-agnostic instrument** (`docs/VISION.md` principle 1). The bench names no model, no statistic peculiar to one, and no observation. It drives `./mimic` only through run files, stays outside the core, and never changes a package's physics or its output.
2. **Composed at use from registered parts** (principle 2). Statistics, targets and error models are registered components; a campaign's own are extension files that need no edit to the bench. A structural choice (a switch, a pipeline, a set of modules) is fixed and declared for a calibration, and two structures are compared as two calibrations.
3. **Declared, not buried** (principle 3). The spec is the source of truth. Parameter ranges live in the package's metadata, each with its reason. Each observation has one source that states its paper, units, conventions and what its errors mean, and its conversion is declared where it is used. What counts as a match (the statistics, their weights, tolerances and discrepancy) is a file of its own, separate from the runs, so it can be revised without paying for them again.
4. **One coherent chain** (principle 4). One store of real runs feeds one emulator of the statistics, never of a fitness, and every analysis reads that. The real model has the last word: a benchmark and every confirmation are real runs.
5. **Bounded cost and explicit ownership** (principle 5). Every real run is stored once with its provenance and reused by whatever asks next. The cost of a question is knowable before it is paid: the runs it needs, and whether its statistics will contain enough objects. The store owns the runs; every analysis is derived from it and can be remade. The tool carries no code, format or document that nothing uses, and one home for each rule.
6. **Reproducible, traceable answers** (principle 6). Every reported number resolves to a stored artifact that records what produced it. Identities are explicit versions, not the bytes of a source file. A store can be shared between campaigns and branches, and between machines of one platform; across platforms only where the model's output is shown to be the same, and until it is shown, sharing is same-platform.
7. **Fail early, and earn trust before use** (principle 7). Specs are validated strictly before a run starts. An emulator is used only after it passes, on real runs kept out of its training, a criterion declared beforehand. On a new model the instrument first recovers planted truths. Every function that computes a reported value has a control that it passes and one that it must fail. A negative answer is an answer: an empty region, an unconstrained parameter and "best attainable, not consistent" are results, stated as plainly as a fit.

## What it is not

- Not an optimiser that returns a best point whatever the data constrain.
- Not a model builder; models and modules are built with Mimic's own tools.
- Not an orchestrator; the campaign engine runs campaigns and the bench is one of the tools it reaches for.
- Not the holder of conclusions; findings and verdicts belong to a campaign's dossier.

## What the bench does not yet deliver

*This section is temporary: it records which principles the bench is still being brought to, and is removed as each is met.*

- **Principle 3.** The observation tables' sidecars do not all yet state their conventions (units, the power of h, the IMF, what the errors mean): several record these as "not stated" and none has yet been checked against its paper. In the `sage16` ranges file, `RecycleFraction` and `Yield` still carry a placeholder reason, their ranges not being settled.
- **Principle 5.** The runs a question needs are printed before they start (each round's run count, the benchmark's and the planted control's bounds), but there is no dry run and nothing estimates time. Whether a statistic will contain enough objects is known only from a stored pilot set (before fitting, `emulate` lists each column finite in fewer than all training rows or with fewer than 10 objects in a row, with its counts), not before any run. The tool gives no rule for sizing a design.
- **Principle 6.** A store is shared between machines only where the output is shown to be the same, and that is not yet shown across platforms.
- **Principle 7.** The validation gate exists: when a fit definition declares a criterion, `region`, `benchmark` and `rescore` refuse an emulator without a passing validation under it. The shipped fit definitions declare none (the core fit is the record of a stored calibration, so its bytes are not changed), so the shipped walk-through runs unjudged, printing `not judged`, until the next fit definition carries a criterion.
