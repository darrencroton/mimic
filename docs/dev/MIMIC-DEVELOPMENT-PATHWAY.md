# Mimic Development Pathway

**Purpose:** The entry point for the work still to do: the goal, what is next, and what remains, in order.
**Status:** Active · last revised 2026-12-26 · Phase 0 done, **Phase 1 is next**.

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

**The strategy (owner, 2026-12-26).** First make every change to Mimic and the two toolkits that the results need, in a general and public-facing form. Then release v1.8. Then the owner starts one campaign per result, each pinned to v1.8, and the paper is finished from what they produce. What is added to Mimic is general: it names neither the paper nor its results.

---

## What Is Next

**Phases 1 and 2 each have an implementation plan. Run them; they can run side by side.**

1. The owner starts [`MIMIC-PHASE-1-PLAN.md`](MIMIC-PHASE-1-PLAN.md), whose decisions A to G they approved on 2026-12-26, with the launcher at its end.
2. The owner starts ai-agent-coder's plan, `docs/campaign-seats-plan.md`, in that toolkit's development clone, with the launcher at its end.
3. When Phase 1's slices are in, a session runs the throwaway rate-mode trial the plan describes. Any gap it finds in the core is fixed before Phase 3.

No code of Phases 1 to 6 has been written.

| Phase | Work | State |
|---|---|---|
| 0 | Fix the targets: results defined, decisions recorded, documents cleaned | Done (2026-12-26) |
| [1](#phase-1-mimic) | Mimic: the general capabilities the results need | **Next:** plan written, not run |
| [2](#phase-2-the-toolkits) | The toolkits: ai-agent-coder and ai-agent-science | **Next:** plan written, not run |
| [3](#phase-3-briefs-and-rehearsal) | One campaign brief per result, each rehearsed on a small box | After 1 and 2 |
| [4](#phase-4-release-v18) | Release v1.8 and pin the briefs to it | After 3 |
| [5](#phase-5-the-three-campaigns) | The three campaigns, started by the owner | After 4 |
| [6](#phase-6-the-paper) | The paper: results in, figures, text, submission | After each campaign |

---

## Remaining Work

### Phase 1: Mimic

Plan: [`MIMIC-PHASE-1-PLAN.md`](MIMIC-PHASE-1-PLAN.md), run under a Project Manager on one branch, which lands through a pull request with CI green. Every existing package's output stays unchanged, shown by the identity gates.

| Part | What it adds |
|---|---|
| **1A. The rate mode** (Slices 1 and 2, then the trial) | A transfer can take from the FoF central, which a satellite's feedback in `sage16` needs. The mode's memory has a stated limit. A throwaway trial of real cooling, star formation and feedback laws then looks for gaps in the core. [`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md) has the background |
| **1B. The bench** (Slices 5 to 8) | Calibration definitions for `sage16` and `sage26` over 1 to 200 substeps, with `sage26`'s own floors, measured. The signed `sage16` files stay as they are |
| **1C. The benchmark tool and the guides** (Slices 3 and 4) | The benchmark matrix proven through `mpirun`, `sage26`'s memory under the horizontal driver, and three gaps in the guides closed |

Done when every slice is accepted, the trial is reported and its core gaps are fixed, the owner has signed the new definitions, and the branch is on `main`.

### Phase 2: The toolkits

**ai-agent-coder** has a plan, `docs/campaign-seats-plan.md` in its own repository: a campaign's exclusions and no-delete rule reach every seat without the Campaign Manager copying them, a command runs task nodes, the integration checkout leaves out excluded paths, and each deferred entry is decided. Done when it is on that repository's `main` with CI green, and every copy, on both machines, is at the same commit.

**ai-agent-science** needs no change now. The paper workspace was read against its current version on 2026-12-26, and what is still owed waits for the re-pin to v1.8 (`paper/STATE.md`). What the Phase 3 rehearsal exposes is fixed then.

### Phase 3: Briefs and rehearsal

One dossier per result under `/Users/dcroton/Local/git-repos/campaigns/` on the Mac Studio, outside this repository, each with a brief, a launcher and an owner's page. [What every brief carries](MIMIC-PAPER-RESULTS-PLAN.md#what-every-brief-carries) lists the rules earlier campaigns paid for.

Before the briefs pin it, `campaign-policy.json` gives `sage26`'s physics the protection `sage16`'s has (owner, 2026-11-23; the edit is the owner's).

Done when:
- each dossier passes `campaign-preflight --owner` and has been reviewed by the external panel;
- each has been rehearsed on mini-Millennium, from launch to a table in the form the paper reads;
- the existing ladder tables have been taken all the way to a figure and a trial paragraph in the paper workspace, so that the handover is tested before it is needed.

### Phase 4: Release v1.8

By the recipe in the backlog's [Release](MIMIC-BACKLOG.md#release) section. Done when the tag is published, Zenodo has archived it, the concept DOI is in `CITATION.cff` and the README, and the three briefs are pinned to the release commit.

### Phase 5: The three campaigns

**When the owner asks for a result ("produce all data for science result 1"), first check that Phases 1 to 4 are done in the table above. If they are not, say what is missing and do not start. If they are, read the result's definition in the results plan, open its dossier, and follow its launcher.** A campaign's own seats read their dossier and never this directory.

| Campaign | Size | Note |
|---|---|---|
| Result 1 | One command per machine | The owner runs the MacBook Pro's half. Each machine is otherwise idle |
| Result 2 | About a day, from the first ladder campaign | Re-runs the existing ladder on v1.8 |
| Result 3 | Weeks | Gated milestones; the fork's go or no-go is the owner's |

They run one after the other. If Result 3 needs another change to the core, it becomes v1.8.1, and the identity gates show that Results 1 and 2 still stand.

### Phase 6: The paper

The paper's state, section by section, is in its workspace: `mimic-paper-workspace/paper/STATE.md`, from the root of this repository. In outline: re-pin the draft from v1.7 to v1.8; take each result in through its claims; draw the figures; write the sections not yet started; cut the drafted ones; check, referee, and submit. Only one session at a time works in that workspace.

---

## Decisions in Force

| Decision | Date |
|---|---|
| The three results above are the paper's focus. `sage16` and `sage26` stay as published and count equally: results are run for both, and the owner then decides what the paper includes | 2026-11-23, confirmed 2026-12-26 |
| Capabilities first, then v1.8, then the campaigns | 2026-12-26 |
| Result 1 covers four boxes and includes `sage26` | 2026-12-26 |
| Result 3's prerequisites are its campaign's first milestone, behind a hard gate; they no longer have to be met before its brief is frozen | 2026-12-26 |
| The rate mode gains a transfer out of the central; the fork's physics is not changed to avoid it | 2026-12-26 |
| Discrete modules clamp their own negative rounding residues; the core keeps refusing them | 2026-12-26 |
| `sage26rate` is optional and never holds up the paper | 2026-12-26 |
| A fork lives on a tagged branch the paper can cite. It is not part of v1.8 and is not released as a published model | 2026-12-26 |
| Compute limits are set for each milestone after its cost pilot | 2026-12-26 |
| The owner writes no standard of a fit in advance. The Campaign Manager records its own before its runs and never loosens it, and the owner judges it with the results | 2026-12-17 |
| A refused fork is a result the paper reports | 2026-11-23 |

---

## Terms

| Term | Meaning |
|---|---|
| Campaign, dossier, brief, launcher | A long, mostly unattended run by a Campaign Manager; its record, a git repository of its own; the contract the owner approves; the text that starts it. A *seat* is one agent's role in it, and *preflight* is the check that it is ready to start |
| Toolkits | **ai-agent-coder** runs plans and campaigns; **ai-agent-science** holds the paper, literature and reader skills. Developed in `/Users/dcroton/Local/git-repos/`, and used from the iCloud copies in `/Users/dcroton/Documents/AI/repos/` |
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
| [`MIMIC-PAPER-RESULTS-PLAN.md`](MIMIC-PAPER-RESULTS-PLAN.md) | The definition of each result, and the rules every campaign brief carries |
| [`MIMIC-PHASE-1-PLAN.md`](MIMIC-PHASE-1-PLAN.md) | Running Phase 1 |
| [`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md) | Phase 1A and Result 3's forks: what the rate mode is, what is decided, what a fork will meet |
| [`SAGE16-PRESCRIPTION-CLASSIFICATION.md`](SAGE16-PRESCRIPTION-CLASSIFICATION.md), [`SAGE26-PRESCRIPTION-CLASSIFICATION.md`](SAGE26-PRESCRIPTION-CLASSIFICATION.md) | Inputs to the forks: every prescription classed as a rate, jump, algebraic relation or forcing |
| [`MIMIC-PERFORMANCE-REFERENCE.md`](MIMIC-PERFORMANCE-REFERENCE.md) | Estimating a large run's time and memory, until Result 1 replaces it |
| [`MIMIC-BACKLOG.md`](MIMIC-BACKLOG.md) | Small items, known limits, unscheduled candidates and the release recipe |
| [`SAGE26-V112-HANDBACK.md`](SAGE26-V112-HANDBACK.md) | The note for the SAGE26 developers, ready for the owner to send; it leaves when sent |

**After the paper,** and not needed before it:

| Document | Use it for |
|---|---|
| [`AGENTIC-SCIENCE-ARCHITECTURE.md`](AGENTIC-SCIENCE-ARCHITECTURE.md) | The longer direction: science campaigns run from a question, across Mimic and the two toolkits |
| [`MIMIC-MODEL-BUILDER-PLAN.md`](MIMIC-MODEL-BUILDER-PLAN.md) | Requirements for building a model package from a paper |
| [`MIMIC-EMBEDDED-ENGINE-PLAN.md`](MIMIC-EMBEDDED-ENGINE-PLAN.md) | An optional physics-only API for an external host |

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

- **Mac Studio.** Trees: `/Volumes/Internal/data/millennium/` and `/Volumes/Internal/data/uchuu/{micro-uchuu,mini-uchuu}/`; Shin-Uchuu on `/Volumes/LaCie/data/uchuu/shin-uchuu/`. Results: `/Volumes/Internal/results/mimic/`. Campaign workspaces: `/Volumes/Scratch/` and `/Volumes/LaCie/`. `/Volumes/LaCie Big` is almost empty (15 TB free on 2026-12-26). Keep the ladder's raw output, about 1.2 TB in `/Volumes/LaCie/phase-g-campaign/workspace/N4`, until the paper's figures are final.
- **MacBook Pro.** Result 1 needs the Millennium (74 GB) and mini-Uchuu (151 GB) trees there.
- **NT.** `/fred/oz214/dcroton/data/`, in the Mac's layout. The reissued mini-Uchuu and micro-Uchuu sets are the owner's to copy there.
- Each family's `conversion-provenance/` folder records how its data were made. The full Uchuu trees exist only on NT.
