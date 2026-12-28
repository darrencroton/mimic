# Mimic Development Pathway

**Purpose:** The entry point for the work still to do: the goal, what is next, and what remains, in order.
**Status:** Active · last revised 2026-12-28 · v1.8 is released; **Phase 5, the three results, is next**, starting with Result 3.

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

**The strategy (owner, 2026-12-26).** First make every change to Mimic and the two toolkits that the results need, in a general and public-facing form. Then release v1.8. Then the owner starts the results one at a time, in the order 3, 2, 1: recalibration first, because it is the longest and the likeliest to change the core, then the ladder and last the benchmark, both on the final version. The paper is finished from what they produce. What is added to Mimic is general: it names neither the paper nor its results.

---

## What Is Next

**[Phase 5](#phase-5-the-three-results), the three results, is next, and Result 3 is the first.** v1.8 was released on 2026-12-27 (tag `v1.8`, commit `4c7d62a4`), and Zenodo archived it. The owner starts each result.

| Phase | Work | State |
|---|---|---|
| 0 | Fix the targets: results defined, decisions recorded, documents cleaned | Done (2026-12-26) |
| 1 | Mimic: the general capabilities the results need | Done (2026-12-27) |
| 2 | The toolkits: ai-agent-coder and ai-agent-science | Done (2026-12-27) |
| 3 | A brief and rehearsal for every result | Dropped as a phase (2026-12-27): only Result 3 needs them, and they open it in Phase 5 |
| 4 | Release v1.8 | Done (2026-12-27) |
| [5](#phase-5-the-three-results) | The three results, in the order 3, 2, 1, each started by the owner | **Next** |
| [6](#phase-6-the-paper) | The paper: results in, figures, text, submission | After each result |

---

## Remaining Work

### Phase 5: The three results

**When the owner asks for a result ("produce all data for science result 1"), first check in the table above that Phase 4 is done and, for Results 2 and 1, that Result 3 has closed and the final version is tagged, unless the owner names an earlier tag for the ladder (below). If not, say so and do not start. If so, read the result's definition in the [results plan](MIMIC-PAPER-RESULTS-PLAN.md) and run it as the table below says.** No long run starts without the owner's word.

| Result | How it is run | Size |
|---|---|---|
| 3, first | A campaign on v1.8's source (`cfe701ce`), `r3-recalibration`; the owner is asked only if a fork misses its conditions or a limit is reached | About two weeks |
| 2, second | A session runs one command, from the definition. No campaign: it makes the existing ladder again on the final version | About a day |
| 1, last | A session runs one command on each machine, from the definition. No campaign. The owner runs the MacBook Pro's half, and each machine is otherwise idle | One command per machine |

They run one after the other, each starting from a pinned commit and not from `main`, which moves on: Result 3 from `cfe701ce`, Results 2 and 1 from a release tag. **The final version** is v1.8 if Result 3 changes nothing in Mimic, and otherwise the release that closes it, tagged before Results 2 and 1 start; the paper describes and cites that version. If the core changes while Result 3 runs, the identity gates show that its earlier milestones still stand. The benchmark is last because those gates compare galaxies, not time or memory, so only a run on the final version gives timings the paper can cite. The owner may start the ladder earlier, on a tag made once the fork is built and the core has settled, but never beside Result 3's timed runs; the identity gates must then show that the final version gives the same galaxies.

**Result 3 opens with its brief, and its campaign with one small rehearsal.** The dossier goes under `campaigns/` on the Mac Studio (a link that git ignores: the dossiers are outside this repository), with a brief, a launcher and an owner's page, pinned to a named commit of `main` and to `campaign-policy.json`. That commit is `cfe701ce` (owner, 2026-12-28): v1.8 with later fixes to a spec's store entry, the baseline's record and documents, and no change to the source, the models or the simulations. [What a campaign brief carries](MIMIC-PAPER-RESULTS-PLAN.md#what-a-campaign-brief-carries) lists the rules earlier campaigns paid for. The rehearsal is the campaign's first node. It takes the calibration over a range of substeps, the one part that has never run from end to end, through on mini-Millennium with small sets, from launch to a table in the form the paper reads. The campaign starts when the dossier passes `campaign-preflight --owner`, the external panel has reviewed it and the owner says so. A campaign's own seats read their dossier and never this directory.

### Phase 6: The paper

The paper's state, section by section, is in its workspace: `mimic-paper-workspace/paper/STATE.md`, from the root of this repository. In outline: re-pin the draft from v1.7 to the final version; take each result in through its claims; draw the figures; write the sections not yet started; cut the drafted ones; check, referee, and submit. Only one session at a time works in that workspace.

---

## Decisions in Force

| Decision | Date |
|---|---|
| The three results above are the paper's focus. `sage16` and `sage26` stay as published and count equally: results are run for both, and the owner then decides what the paper includes | 2026-11-23, confirmed 2026-12-26 |
| Capabilities first, then v1.8, then the results | 2026-12-26 |
| The results run in the order 3, 2, 1, with Results 2 and 1 on the final version | 2026-12-27 |
| `sage26` stays at SAGE26 v1.1.2 and does not follow later releases: it represents SAGE26 Paper I, not the dust, DarkSAGE and spectra work since. On mini-Uchuu both packages run Paper I's parameters (baryon fraction 0.15) | 2026-12-27 |
| No throwaway trial of the rate mode: Result 3's third milestone writes the laws and keeps them, and a gap it finds in the core is fixed in the release that closes Result 3 | 2026-12-27 |
| Only Result 3 is a campaign, with one brief and one small rehearsal. Results 1 and 2 are run once, on the final version, from their definitions | 2026-12-27 |
| Result 1 covers four boxes and includes `sage26` | 2026-12-26 |
| Result 3 is a demonstration of the toolkit and does the least that gives the paper an honest version of each figure. A fit is equivalent when it is roughly as good as the shipped model's. This replaces the hard gate on the instrument | 2026-12-28 |
| The rate mode gains a transfer out of the central; the fork's physics is not changed to avoid it | 2026-12-26 |
| Discrete modules clamp their own negative rounding residues; the core keeps refusing them | 2026-12-26 |
| `sage26rate` is in the Result 3 campaign, last, and never holds up the paper | 2026-12-28 |
| The forks ship on `main`, in the release that closes Result 3, as worked examples of the rate mode and not as published models | 2026-12-28 |
| Compute limits are set for the Result 3 campaign as a whole, in its brief | 2026-12-28 |
| The owner writes no standard of a fit in advance. The Campaign Manager records its own before its runs and never loosens it, and the owner judges it with the results | 2026-12-17 |
| A refused fork is a result the paper reports | 2026-11-23 |

---

## Terms

| Term | Meaning |
|---|---|
| Campaign, dossier, brief, launcher | A long, mostly unattended run by a Campaign Manager; its record, a git repository of its own; the contract the owner approves; the text that starts it. A *seat* is one agent's role in it, and *preflight* is the check that it is ready to start |
| Toolkits | **ai-agent-coder** runs plans and campaigns; **ai-agent-science** holds the paper, literature and reader skills. Developed in checkouts beside this one, and used from their iCloud copies |
| External panel | Two independent reviewers on different model families, repeated until neither has a serious finding |
| Fork | A new model package, such as `sage16rate`, made from a published one, which stays as it is |
| Bench | The calibration tool, `bench/mimic-bench/`. Its *signed* or *frozen* definitions are the targets and tolerances the owner approved; they do not change |
| Planted control | A calibration against Mimic's own output at known parameters, which it must recover |
| Identity gates | Tests that a change leaves every galaxy byte the same: `make tests-reference-identity`, `tests-distributed` and `tests-rate` |
| NT | The Ngarrgu Tindebeek supercomputer |

---

## Documents in This Directory

| Document | Use it for |
|---|---|
| [`MIMIC-PAPER-RESULTS-PLAN.md`](MIMIC-PAPER-RESULTS-PLAN.md) | The definition of each result, and the rules a campaign brief carries |
| [`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md) | Result 3's forks: what the rate mode is, what is decided, what a fork will meet |
| [`SAGE16-PRESCRIPTION-CLASSIFICATION.md`](SAGE16-PRESCRIPTION-CLASSIFICATION.md), [`SAGE26-PRESCRIPTION-CLASSIFICATION.md`](SAGE26-PRESCRIPTION-CLASSIFICATION.md) | Inputs to the forks: every prescription classed as a rate, jump, algebraic relation or forcing |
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
- **MacBook Pro.** Result 1 needs the Millennium (74 GB) and mini-Uchuu (151 GB) trees there.
- **NT.** The owner's project data directory, in the Mac's layout. The reissued mini-Uchuu and micro-Uchuu sets are the owner's to copy there.
- Each family's `conversion-provenance/` folder records how its data were made. The full Uchuu trees exist only on NT.
