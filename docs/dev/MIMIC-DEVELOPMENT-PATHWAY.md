# Mimic Development Pathway

**Purpose:** The entry point for the work still to do: the goal, what is next, and what remains, in order.
**Status:** Active · last revised 2027-01-02 · Result 3's first campaign is closed and its change is released as v1.8.1. **Next: Result 1 runs on v1.8.1, and Result 3's second campaign, with Result 2 inside it, is written with the owner.**

Finished work is not described here. What Mimic is and does is in the guides, the package READMEs and `CHANGELOG.md`; how it got there is in git history and, on the owner's machines, `archive/dev-plans/`.

---

## The Goal

**Publish the Mimic paper: a platform paper for PASA that describes Mimic and shows what it can do through three results.** Mimic itself is the paper's core result; the three are the evidence for it.

| Result | The question it answers |
|---|---|
| **1. The benchmark** | What does Mimic cost to run: time, memory and output, on four simulation boxes and two machines? |
| **2. The module ladder** | What does each piece of physics do, as `sage16` is built up from no physics to the full model and then on to `sage26`? |
| **3. Recalibration** | How far must the calibrated parameters move to keep the same fit when the numerics change: the time step from 1 to 200 substeps, the model integrated as coupled rate equations, and both together? |

[`MIMIC-PAPER-RESULTS-PLAN.md`](MIMIC-PAPER-RESULTS-PLAN.md) defines each one: its runs, data, figures, checks and what counts as done.

**The strategy (owner, 2026-12-26, amended 2027-01-02).** Every change to Mimic and the two toolkits that the results need was made first, in a general and public-facing form, and released as v1.8. Result 3 came first, because it was the longest and the likeliest to change the core. It did change it, so Results 1 and 2 run on the release that follows: Result 1 on its own, and Result 2 inside Result 3's second campaign. The paper is finished from what the results produce. What is added to Mimic is general: it names neither the paper nor its results.

**What the campaigns are for (owner, 2027-01-02).** They produce the data and the first results, so that the results sections can be written. Nothing is final until the owner writes, and what the work shows may change the plan.

---

## What Is Next

**Start here, in a fresh session.** The job is to write the dossier and brief of Result 3's second campaign with the owner. Ask first for the decisions that the seed lists under *What only you can decide*. Do not launch the campaign. Read, in this order:

1. This file, then the [results plan](MIMIC-PAPER-RESULTS-PLAN.md), and for Result 2 the paper's request that it points to, `mimic-paper-workspace/paper/r2-campaign-requests.md`.
2. `campaigns/r3-recalibration/next-campaign-seed.md`, the seed; then section 10 of `post-campaign-review.md`, and `findings.md`, in the same dossier.
3. [`docs/VISION.md`](../VISION.md) and [`docs/STYLE-GUIDE.md`](../STYLE-GUIDE.md).
4. The campaign-mode reference and the dossier template of ai-agent-coder's `project-manager` skill (`references/campaign-mode.md` and `references/dossier-template.md`).

**The order of work (owner, 2027-01-02).**

1. **The release is tagged: v1.8.1** (2027-01-02). It holds all of Mimic's changes from Result 3's first campaign and its review (pull requests 31 and 32). Results 1 and 2 run on that tag.
2. **Run Result 1, outside the campaign.** It is one command on each machine, with nothing else running there: the Mac Studio's half before the campaign launches, and the MacBook Pro's half whenever the owner runs it.
3. **Run Result 3's second campaign, in two stages.** Stage 1 finishes Result 3 as defined and includes Result 2. When it closes, with Result 1 run, the data for all three results are complete and the results sections can be written. Stage 2 makes new parameter sets, and starts only on the owner's word. [Phase 5](#phase-5-the-three-results) describes both.

| Phase | Work | State |
|---|---|---|
| 0 to 4 | The targets; Mimic's general capabilities; the toolkits; the release of v1.8 | Done (2026-12-27) |
| [5](#phase-5-the-three-results) | Result 3, first campaign, `r3-recalibration` | Done (2027-01-02) |
| | The release that closes its changes, v1.8.1 | Done (2027-01-02) |
| | Result 1 | After the tag; the Mac Studio's half before the campaign launches |
| | Result 3, second campaign, stage 1, with Result 2 | **Next** to be written, with the owner |
| | Result 3, second campaign, stage 2 | On the owner's word, after stage 1 |
| [6](#phase-6-the-paper) | The paper: results in, figures, text, submission | The results sections can be written when stage 1 closes |

---

## Remaining Work

### Phase 5: The three results

**When the owner asks for a result ("produce all data for science result 1"), first check that the checkout is at the release, v1.8.1, or at a later tag the owner names. If not, say so and do not start. If so, read the result's definition in the [results plan](MIMIC-PAPER-RESULTS-PLAN.md) and run it as this section says.** No long run starts without the owner's word.

**Result 3's first campaign is done.** `r3-recalibration` closed on 2027-01-02, signed off by the owner. It showed that at 10 steps and fixed parameters the released models are far from converged, that every step count tried has a good fit to the z = 0 mass function, and that a fit of the released `sage16` does not carry to another step count. Fitted to z = 0 alone, `sage26` matches the mass function at z = 1.25 and the star formation history worse than the released model, and has far too many very massive galaxies. What it banked is in the [results plan](MIMIC-PAPER-RESULTS-PLAN.md#what-the-first-campaign-banked); the numbers are in `campaigns/r3-recalibration/findings.md` and `campaigns/r3-recalibration/product/paper-data/`.

**Result 3's second campaign runs in two stages.** It has no name yet. What each part needs is in the [results plan](MIMIC-PAPER-RESULTS-PLAN.md#what-remains-the-second-campaign).

| Stage | Part | What | Size |
|---|---|---|---|
| 1 | A | The first campaign's data on disk, analysed again. This gives the paper its lead result, the paired transfer test and its figure | About half a day, no model runs |
| 1 | B | The cheap runs that make part A's claims safe | About 100 to 300 runs, one to two days |
| 1 | D | Result 2, the ladder, as one evidence node beside part B | About a day, limited by the disk |
| 2 | C | Each model fitted to low and high redshift together, with the massive end constrained. This gives the new parameter sets the owner is considering for the paper | One to two weeks, to be priced from a pilot |

- **Stage 1 takes about three to four days.** When it closes, with Result 1 run, the data for all three results as defined are complete and the results sections can be written.
- **Stage 2 starts only on the owner's word,** after the owner has seen stage 1, because what stage 1 shows may change the plan. Its design decisions are the owner's: which models, the weights between redshifts, the target at the massive end. It never holds up the sign-off of stage 1.
- **It is one campaign and not two,** because writing, reviewing and launching a campaign costs about half a day each time, and part C uses the stores, specs and instruments of parts A and B again.
- **The brief allows changes only under `bench/`,** `bench/calibrations/` included, so that the release tag stays the final version for Results 1 and 2. New parameter sets ship in a later release that changes no galaxy. A finding that a model or the core must change is a reserved decision, and Results 1 and 2 would then be made again on the release that follows.

**It starts with its brief.** The brief is written with the owner, in a fresh session, from the seed. [What a campaign brief carries](MIMIC-PAPER-RESULTS-PLAN.md#what-a-campaign-brief-carries) lists the rules earlier campaigns paid for. The dossier goes under `campaigns/` on the Mac Studio (a link that git ignores: the dossiers are outside this repository), with a brief, a launcher and an owner's page, pinned to a named commit of `main` and to `campaign-policy.json`. The campaign starts when the dossier passes `campaign-preflight --owner`, the external panel has reviewed it and the owner says so. A campaign's own seats read their dossier and never this directory.

**It can have a dashboard.** The `dashboard` skill of ai-agent-coder makes a public web page that follows a campaign; its clone is at `~/Local/agent-dashboards`. The brief says whether the campaign has one, who publishes, and what is held back.

**How Results 1 and 2 run.**

| Result | How it is run | Size |
|---|---|---|
| 1 | A session runs one command on each machine, from the definition, on the release tag, outside the campaign. Each machine is otherwise idle. The Mac Studio's half goes before the campaign launches; the owner runs the MacBook Pro's half at any time | One command per machine |
| 2 | One evidence node in stage 1 of the campaign, from the definition, on the release tag: the ladder, and the figure of three kinds of model on the same trees | About a day |

**The final version** is the version that the paper describes and cites, and that Results 1 and 2 run on: v1.8.1.

### Phase 6: The paper

The paper's state, section by section, is in its workspace: `mimic-paper-workspace/paper/STATE.md`, from the root of this repository. In outline: re-pin the draft from v1.7 to the final version; take each result in through its claims; draw the figures; write the sections not yet started; cut the drafted ones; check, referee, and submit. Only one session at a time works in that workspace.

---

## Decisions in Force

| Decision | Date |
|---|---|
| The three results above are the paper's focus. `sage16` and `sage26` stay as published and count equally: results are run for both, and the owner then decides what the paper includes | 2026-11-23, confirmed 2026-12-26 |
| The campaigns produce the data and first results, so that the results sections can be written. Nothing is final until the owner writes, and what the work shows may change the plan | 2027-01-02 |
| Results 1 and 2 run on the final version, the release that closes the changes of Result 3's first campaign | 2026-12-27, amended 2027-01-02 |
| Only Result 3 is a campaign, now with a second one. Result 2 runs as a node of it. Result 1 stays outside it, on idle machines. Each is run once, from its definition | 2026-12-27, amended 2027-01-02 |
| Result 3's second campaign has two stages. Stage 1 is parts A and B and Result 2. Stage 2, part C, starts only on the owner's word after stage 1 has been seen, and never holds up its sign-off | 2027-01-02 |
| The second campaign changes only `bench/`. A change to a model or the core is reserved to the owner | 2027-01-02 |
| In the paper, Result 3 leads with the convergence curves, then the transfer test as a paired change. "No parameter moves" is a null result of low power and goes to the discussion | 2027-01-02 |
| Parameter sets fitted to low and high redshift are under consideration for the paper, and stage 2 of Result 3's second campaign makes the data for them | 2027-01-02 |
| The corrections `PublishedRadioHeating` and `FFBMaxMassLoading` stay off by default | 2027-01-02 |
| `sage26` stays at SAGE26 v1.1.2 and does not follow later releases: it represents SAGE26 Paper I, not the dust, DarkSAGE and spectra work since. On mini-Uchuu both packages run Paper I's parameters (baryon fraction 0.15) | 2026-12-27 |
| Result 1 covers four boxes and includes `sage26` | 2026-12-26 |
| Result 3 is a demonstration of the toolkit and does the least that gives the paper an honest version of each figure. A fit is equivalent when it is roughly as good as the shipped model's. This replaces the hard gate on the instrument | 2026-12-28 |
| The rate versions ship on `main` as worked examples of the rate mode and not as published models | 2026-12-28 |
| Discrete modules clamp their own negative rounding residues; the core keeps refusing them | 2026-12-26 |
| Compute limits are set for a Result 3 campaign as a whole, in its brief | 2026-12-28 |
| The owner writes no standard of a fit in advance. The Campaign Manager records its own before its runs and never loosens it, and the owner judges it with the results | 2026-12-17 |
| The toolkits' rules are left as they are. A campaign's lessons go into the next brief | 2027-01-02 |

---

## Terms

| Term | Meaning |
|---|---|
| Campaign, dossier, brief, launcher | A long, mostly unattended run by a Campaign Manager; its record, a git repository of its own; the contract the owner approves; the text that starts it. A *seat* is one agent's role in it, and *preflight* is the check that it is ready to start |
| Toolkits | **ai-agent-coder** runs plans and campaigns; **ai-agent-science** holds the paper, literature and reader skills. Developed in checkouts beside this one, and used from their iCloud copies |
| External panel | Two independent reviewers on different model families, repeated until neither has a serious finding |
| Fork, rate version | A new model package made from a published one, which stays as it is. The two forks, `sage16rate` and `sage26rate`, are the rate versions: their continuous processes are rates that the core integrates together |
| Released, corrected | *Released*: `sage16` or `sage26` with its default options. *Corrected*: the same package with `PublishedRadioHeating` on, and for `sage26` also `FFBMaxMassLoading` and the fixed time-step scheme |
| Transfer test | Parameter sets fitted at one step count are run at another without refitting. The paired change is each run's misfit there over its own misfit where it was fitted |
| Bench | The calibration tool, `bench/mimic-bench/`. Its *signed* or *frozen* definitions are the targets and tolerances the owner approved; they do not change |
| Planted control | A calibration against Mimic's own output at known parameters, which it must recover |
| Identity gates | Tests that a change leaves every galaxy byte the same: `make tests-reference-identity`, `tests-distributed` and `tests-rate` |
| NT | The Ngarrgu Tindebeek supercomputer |

---

## Documents in This Directory

| Document | Use it for |
|---|---|
| [`MIMIC-PAPER-RESULTS-PLAN.md`](MIMIC-PAPER-RESULTS-PLAN.md) | The definition of each result, what Result 3's second campaign must do, and the rules a campaign brief carries |
| [`MIMIC-PERFORMANCE-REFERENCE.md`](MIMIC-PERFORMANCE-REFERENCE.md) | Estimating a large run's time and memory, until Result 1 replaces it |
| [`MIMIC-BACKLOG.md`](MIMIC-BACKLOG.md) | Small items, known limits, unscheduled candidates and the release recipe |

**After the paper,** and not needed before it:

| Document | Use it for |
|---|---|
| [`AGENTIC-SCIENCE-ARCHITECTURE.md`](AGENTIC-SCIENCE-ARCHITECTURE.md) | The longer direction: science campaigns run from a question, across Mimic and the two toolkits |

---

## Standing Constraints

- `docs/VISION.md` owns the architectural principles and changes only when implemented behaviour justifies it. Nothing outside `docs/dev/` cites anything inside `docs/dev/`.
- `input.tree_type` selects the reader and `input.processing_order` the driver. Consistent-Trees ASCII stays a live vertical reader. The ordinary physics-module ABI is preserved unless an approved plan changes it.
- Output identity is deterministic across MPI task counts, chunk counts and equivalent vertical and horizontal inputs.
- Horizontal input (format version 3) records gapped links losslessly. Mimic validates and aborts; it never repairs.
- No backwards-compatibility code is kept for replaced behaviour unless a plan says so. Failing tests, generated-code drift, broken links and validation failures block a release.
- **Keeping this directory clear:** when a piece of work closes, its plan moves to `archive/dev-plans/`, its row here is updated, and anything it left goes to the backlog. No history is kept in this file.

---

## Where the Data Are

- **Paths here are the checkout's own.** `simulations/<name>/snapshots`, `output/` and `campaigns/` are links that git ignores, and each machine points them at its own disks.
- **Mac Studio.** Trees: `simulations/<name>/snapshots`; Shin-Uchuu's are on the LaCie drive, and its vertical package has no link in the checkout. Results: `output/`. Campaign dossiers: `campaigns/<name>/`; their results and workspaces: `campaigns/results/<name>/`, on the external campaign drive. The Scratch drive is for cold storage only. Keep the ladder's raw output, about 1.2 TB in `campaigns/results/phase-g/workspace/N4`, until the paper's figures are final.
- **Result 3's first campaign.** Its dossier is `campaigns/r3-recalibration/`: the findings, the tables and their index of runs in `product/paper-data/`, the figures of the best fits in `product/model-plots/`. Its runs are under `campaigns/results/r3-recalibration/workspace`: the run stores in `stores` (37 GB), which the second campaign can use, and 23 core runs with their galaxies in `p1-paper-data/core` (39 GB). Keep both until the paper is out.
- **MacBook Pro.** Result 1 needs the Millennium (74 GB) and mini-Uchuu (151 GB) trees there.
- **NT.** The owner's project data directory, in the Mac's layout. The reissued mini-Uchuu and micro-Uchuu sets are the owner's to copy there.
- Each family's `conversion-provenance/` folder records how its data were made. The full Uchuu trees exist only on NT.
