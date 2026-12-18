# Agentic Science Architecture

**Status:** Direction, adopted by the owner as the working direction on 2026-11-12 (revision 2). It is a direction and not a frozen plan: each stage below is chosen for what it teaches, and it may supersede every other plan in `docs/dev/` depending on how the shakedowns go. Stage 2a restructured sci-paper as ai-agent-science on 2026-11-17, ai-agent-science v5 reshaped its paper skill on 2026-11-19, and v6 completed it as a first version on 2026-11-21, every stage with a file, which v6.1 generalised the same day so that an investigation can commission its readers (see [The Road](#the-road)). On 2026-11-27 the toolkit was reorganised around its purpose (its `e8b2e4f`): four skills (`paper`, `literature`, `readers` and `frame`), a core of seven portable rules, and effort that follows how settled a text is. Four lab campaigns and `uchuu-trees` have run as the first shakedowns ([The shakedowns that ran](#the-shakedowns-that-ran)); no repository has yet been restructured on a branch for stage 3.

**Scope:** The architecture for campaign-style autonomous model building and scientific exploration across three repositories (Mimic, ai-agent-coder, and ai-agent-science, which was sci-paper until 2026-11-17): what each home owns, which tools exist and where they live, what a science campaign run is, and the ordered road from today to the first shakedowns. It reaches beyond Mimic and lives here because Mimic is the first subject and `docs/dev/` is where its owner plans; it moves when a second subject exists.

**Design guides:** ai-agent-coder's `docs/VISION.md` for the toolkits and the engine. Mimic's [`docs/VISION.md`](../VISION.md) and [`docs/STYLE-GUIDE.md`](../STYLE-GUIDE.md) bound what may live in Mimic. This document superseded the science-campaigns map (`MIMIC-SCIENCE-CAMPAIGNS-MAP.md`, 2026-11-10), which was archived on 2026-11-21 to the gitignored `archive/dev-plans/`; where its content now lives is under [What Happens to `docs/dev`](#what-happens-to-docsdev).

---

## Summary

**Two toolkits hold method, and a subject is what they work on.** ai-agent-coder holds technical method and the one orchestration engine. ai-agent-science holds scientific method in four skills: `literature`, `frame` (an idea becomes a question with a declared test), `readers` (the challenger, checker, referee and stylist) and `paper`. The parts that meet the engine are `frame`, `readers` and the `paper` skill's evidence procedure (`evidence.md`), which reads findings back in. Mimic is the subject, and another model framework can stand in its place. A binding (a person at the keyboard, a paper workspace, or a campaign brief) picks the parts a piece of work needs.

Seven points define the direction:

1. **Mimic is a subject, not a third toolkit.** It describes only itself.
2. **There is one engine.** Campaign mode (Mode C) in ai-agent-coder runs every campaign. There is no science manager.
3. **Dependencies run one way.** The engine names no domain, the science toolkit names no subject, and only a brief names all the parts.
4. **The standard of evidence is a set of clauses in the brief.** The owner writes them for each question. Nothing is called a floor unless code enforces it.
5. **The Campaign Manager stands in the author's seat.** Where a science skill says the author decides or verifies, in a campaign that is the Campaign Manager, acting under the brief. A child session writes, the Campaign Manager judges, and anything that leaves the machine stays the owner's.
6. **Build a minimal version, run a shakedown, apply the lessons, repeat.** Each repository takes a branch that looks like the intended shape, and shakedowns find the gaps and the friction until the problems drop into the noise. (In practice the shakedowns came first: ai-agent-coder took the lessons of three lab campaigns on its `main` between campaigns, and ai-agent-science changed through its v5 and v6 branches, each merged to its `main`.)
7. **The published models are the proving ground.** `sage16` and `sage26` stay as published. Each is forked onto the coupled rate formulation (the first fork has the working name `sage16rate`) and recalibrated: as first decided, to reproduce the published results; since 2026-11-23, against the same observations as its parent as well, the two comparisons carrying equal weight. The forks are not new models for publication: they exist to develop the tools and the workflow, and for the owner's scientific curiosity. The first fork is the first science campaign, as the SAGE26 import was the first real test of campaign mode. Since 2026-11-23 the Mimic paper reports what the forks show, and a calibration instrument is built before them (the next paragraph).

**What is next:** stage 1 is built and released (v1.7). The four lab campaigns have run (2026-11-14 to 11-19) and `uchuu-trees` has closed (2026-11-22; reviewed 2026-11-23, its toolkit lessons in ai-agent-coder `59d16cf`). Stage 2b, the Mimic paper, has seven sections drafted. Its science focus was chosen on 2026-11-23 and revised by the owner the same day: a calibration instrument is built first (the campaign `calibration`), then the `sage16` fork (stage 4b) and the time step from 1 to 200 substeps (stage 4a with a recalibration), which with the later `sage26` fork are the evidence for the paper's core result, Mimic itself. [The pathway](MIMIC-DEVELOPMENT-PATHWAY.md#the-sequence-from-here-owner-2026-11-17) has the order and the owner's reasons. For the toolkits, in order: `uchuu-trees`' findings read into the paper with `evidence.md` (its first real use); the focus session (held 2026-11-23), then the stylist's outline mode for the paper's narrative; the referee's first runs; and `finish` at submission.

### Terms

| Term | Meaning |
|---|---|
| Subject | The code a piece of work is done on. Mimic today. |
| Engine | The orchestrator, Project Manager and Campaign Manager in ai-agent-coder. |
| Brief | The owner-approved contract a campaign runs against, frozen by its digest. |
| Dossier | A campaign's working record, a git repository of its own: brief, work, evidence, decisions, receipts. |
| Node | One unit of campaign work: a change, a measurement (evidence), or a read-only task. |
| Receipt | The record a measurement leaves: product commit, instrument version, configuration, command, outcome, artefact hashes. |
| Binding | What ties general skills to one piece of work: the keyboard, a paper workspace, or a brief. |
| Evidence clause | A rule in a brief stating what a claim must rest on. Chosen by the owner for the question. |
| Claim ledger | The dossier's list of claims, each with its declared test and its verdict. |
| Verdict | The outcome of a question: supported, refuted, or unresolved with reasons. |
| Shakedown | A campaign run to find gaps and friction in the machinery. |
| Seam | The boundary between the general part of a tool and the part specific to one subject. |

---

## The Architecture

### The homes

| Home | Kind | Owns | Never holds |
|---|---|---|---|
| **ai-agent-coder** | Method | The atomic technical skills (plan, implement, audit, review, commit, report); the engine; the mechanical floor; the brief, dossier and receipt formats | Any domain: no science, no subject |
| **ai-agent-science** (sci-paper until 2026-11-17) | Method | The science skills (`paper`, `literature`, `readers`, `frame`), of which the last three need no paper, so an investigation can commission them; a core of seven rules every agent reads, with the paper workspace's own contract beside the `paper` skill; the literature notebook format | Any subject; any orchestration |
| **Mimic** | Subject | The framework and model packages; its own skills (facts about itself); its tools `plot/`, `convert/` and `bench/`; its observational tables | Campaign state; literature; general method |
| **Campaign dossiers** | Records | One repository per campaign under `campaigns/`, outside every product | Method; anything a later campaign should not read |
| **Paper workspaces** | Records | One repository per paper: the manuscript and its memory | — |

The records are not a third kind of toolkit. They hold state and no method, and nothing depends on them.

### The dependency rule

Mimic's first principle is a physics-agnostic core that never names a physics module. The same rule applies one level up.

- **ai-agent-coder names no domain.** The engine reads a brief and runs nodes. It owns the general idea that a target can be a question with a verdict, because that serves any investigation.
- **ai-agent-science names no subject.** It may read and write the engine's files (a brief, a receipt), because they are plain files.
- **A subject describes only itself.** Mimic's skills hold Mimic facts. A search of `.agents/skills/` finds no reference to another repository today.
- **Only a binding names all the parts.** A brief lists the subject, the skills its nodes load, the pinned inputs and the standard of done.

Nothing in Mimic's `docs/VISION.md` needs to change. Literature, campaign rules and general instruments stay out of Mimic for the same reason physics stays out of the core.

### The shape

```mermaid
flowchart TB
    owner(["Owner: a question, a paper to reproduce, or a code to port"])

    subgraph coder["ai-agent-coder: technical method and the one engine"]
        c1["Atomic skills: plan, implement, audit, review, commit, report"]
        c2["Engine: orchestrator, Project Manager, Campaign Manager"]
    end

    subgraph science["ai-agent-science: scientific method"]
        s1["literature; frame; readers: challenger, checker, referee, stylist"]
        s2["paper: a map of stages, a file for each stage, the evidence procedure"]
        s3["Evidence clauses (catalogue: open)"]
    end

    subgraph subject["Subject: Mimic today"]
        m1["Framework and model packages"]
        m2["Its own skills"]
        m3["Tools: plot, convert, bench; observational tables"]
    end

    brief[["Brief: names the subject, the skills, the pins, the evidence clauses"]]
    dossier[("Dossier: claim ledger, receipts, decisions")]
    code["Code merged into the subject"]
    findings["Findings: claims, verdicts, receipts"]
    paper["Paper workspace: a draft"]

    owner --> brief
    c2 --> brief
    s1 --> brief
    s3 --> brief
    m1 --> brief
    brief --> dossier
    dossier --> code
    dossier --> findings
    findings --> s2
    s2 --> paper
    paper -->|"submission is the owner's"| owner
```

### The tools, and where each lives

| Tool | Job | Home | State |
|---|---|---|---|
| Atomic technical skills | Plan, implement, audit, review, commit, report | ai-agent-coder | Built |
| Project Manager (Mode B) | Supervise one frozen plan under the mechanical floor | ai-agent-coder | Built |
| Campaign Manager (Mode C) | Plan and run many nodes against a brief; judge; merge | ai-agent-coder | Built and proven on the SAGE26 import (merged to its `main` on 2026-11-08) |
| `literature` | Search, follow citations, mine values with their exact source | ai-agent-science | Built at stage 2a on NASA ADS: unbound from the paper (it runs in a paper workspace, in a notebook directory a caller names, or with no paper), with a fifth question, provenance |
| `summarise-paper` | Structured summary of one paper | ai-agent-science | Not in the toolkit: it exists in the owner's home skills, with a near-copy in two summary applications; to be one |
| `paper` | A one-page map of stages (orient, position, evidence, draft, verify, style and shape, referee, finish, respond), none a gate, over a core of seven portable rules and the workspace's contract (`skills/paper/workspace.md`); procedures, techniques, and `tools/traces.py` with a check stamp. It composes `literature`, `frame` and `readers` | ai-agent-science | Built (v6, 2026-11-21, generalised as v6.1 the same day, reorganised on 2026-11-27 at `e8b2e4f`; the toolkit's purpose, commitments and design principles are in its `docs/VISION.md`): every stage has a file, among them `start`, `evidence`, `draft`, `revise` and `finish`. Text is a sketch, a draft or checked, and a check is due before anything rests on it, so a paper whose shape is still moving is not verified section by section. A result that changes comes back in through its claim (`evidence.md`, *When a result changes*). `tools/traces.py` has `sample`, the author's audit sheet, and `quotes`, which looks for each quoted phrase in its source. Deliberately left out: a reply-letter procedure (the loop's dispositions, with a `latexdiff`, are the reply) |
| `frame` and `evidence.md` | Turn an idea or a claim into a question with a declared test (`frame`); the form findings come back in, how a paper pins them, and how a changed result re-enters through its claim (`evidence.md`) | ai-agent-science: `frame` is a skill of its own since 2026-11-27 and needs no workspace; `evidence.md` is a stage file of `paper` | Built. The first real use of `evidence.md` is reading `uchuu-trees`' findings into the Mimic paper. `frame` has been tried once, outside a campaign (2026-11-27); no campaign has yet called it |
| Reader briefs | Each a file in `skills/readers/`, the toolkit's `readers` skill since 2026-11-27, handed to a fresh context. The challenger tries to refute a headline claim from the artefacts; the checker asks whether each sentence says what its source says; the referee judges a paper against its field and journal; the stylist reads how a text communicates, in four modes (outline, paragraph plan, section, milestone) and a document mode for an investigation's report, brief or plan | ai-agent-science | Built. Since v6.1 an investigation can commission any of them under its brief (a Campaign Manager) or plan (a Project Manager), loading the brief as a pinned input with the binding supplying what a workspace would (`skills/readers/SKILL.md`, *What a reader is given*); each brief opens with what it must be given. That use has been tried in single calls (2026-11-27) and not yet by a campaign. In the paper workspace the challenger has narrowed claims, and the stylist has made its first milestone read |
| Evidence-clause catalogue | The known failures of agent-run science, each with the clause that guards against it | Open | Not in the toolkit: its nearest are the challenger's named attacks and the declared test's conventions for scoping a claim (`frame`). Seeded, if kept, from the failure table under [The Standard of Evidence](#the-standard-of-evidence) |
| Mimic and its packages | Run specified physics deterministically, with provenance | Mimic | Built |
| `mimic-*` skills | Facts about Mimic, loaded by any agent working on it | Mimic | Built, seventeen (`mimic-calibration`, the bench's judgement layer, since 2026-12-08) |
| The bench | Turn parameters into observables with provenance; host the methods that use them | Mimic, `bench/mimic-bench/` | Built as an evaluation boundary with history matching (v1.7). The campaign `calibration` (written 2026-11-23) rebuilds it as the calibration instrument: sensitivity, the region the observations allow, and a benchmark point; the owner expects an emulator and an optimiser together, and the design is the Campaign Manager's. Its home is reviewed in stage 3 |
| Observational tables | One source per observation, read by the figures and the bench | Mimic | Missing: the figures hold literals and the bench holds a copy. A target of the campaign `calibration` |
| The published models | `sage16` and `sage26`, housed as published: the references the first campaigns are judged against | Mimic, `models/` | Built |

### What works today

| Configuration | Bound by | Use | Works today |
|---|---|---|---|
| ai-agent-coder alone | Keyboard or brief | Any software project | Yes |
| ai-agent-science alone | Keyboard or paper workspace | A literature question; framing an idea; an independent read of a document, a claim or a result; writing a paper | Yes: `literature`, `frame` and `readers` run with no paper, and `paper` writes a paper in its workspace, every stage having a file |
| Mimic alone | Keyboard | Running and extending a model | Yes |
| Coder and Mimic | Brief | A software campaign on Mimic (the SAGE26 import) | Yes |
| Science and Mimic | Keyboard, then paper workspace | An experiment, then the paper about it | Partly: four lab campaigns' findings pinned and read into the Mimic paper's workspace, `uchuu-trees`' next; the paper not yet finished |
| Coder and science | Brief | A science campaign on a code that is not Mimic | Never exercised |
| All three | Brief | A science campaign on Mimic | The goal |

---

## A Science Campaign Run

A science campaign is an ordinary Mode C campaign whose targets are questions. One brief gives one dossier and one integration branch on the subject, and the run ends with a verdict on every question, the receipts behind each verdict, any code the questions needed, and a retrospective. The engine's contract (`skills/project-manager/references/campaign-mode.md` in ai-agent-coder) is unchanged except where [What the engine gains](#what-the-engine-gains) says so.

### The brief

The brief keeps its existing sections. Science is written into them as conventions.

| Brief section | What a science brief puts there |
|---|---|
| Goal | The question, in one paragraph |
| Targets and tolerances | Each target reads "claim X is adjudicated to standard S". Supported, refuted and unresolved-with-reasons all close it |
| Evidence clauses | The clauses the owner selects for this question (see [The standard of evidence](#the-standard-of-evidence)) |
| Allowed and protected paths | Where a build may land; the instruments and tables no node may change |
| Exclusions | Held-out data and any answer key, as paths removed mechanically from node worktrees and denied to the sandbox |
| Reserved decisions | What only the owner decides: the constraint set and its budgets, anything that narrows a claim, promotion into shared knowledge |
| Budgets and stopping rules | Per-target and campaign-wide, with a rule for stopping an unproductive line |
| Sandbox | The pinned policy, including the literature hosts a node may reach |
| Pinned inputs | Owner scripts, experiment templates and science skills, each copied into the dossier and pinned by digest |
| Author policy | Which kinds of author decision the Campaign Manager takes the recorded recommendation for, and which are reserved |

### Activities and node kinds

The three node kinds are unchanged. Each science activity is one of them.

| Activity | Node kind | Notes |
|---|---|---|
| Literature | Evidence | It executes queries, so it cannot be a read-only task. Its report is the survey; its receipt hashes the query log and the records retrieved |
| Build a model variant, an analysis tool or an instrument | Change | An instrument counts only after it passes a known-good control and fails a known-bad one |
| Experiment | Evidence, from an owner-approved template | The template is reviewed once and each instance records its substitution diff, which the contract already allows. An exploratory instance is labelled and is never cited in a verdict |
| Diagnosis, plan review, challenge, audit | Task | Read-only, and for a challenge or the audit on a different model from the Campaign Manager's |
| Write-up of findings | Evidence | A report in the dossier, written from the ledger and the receipts |

### Verdicts, stopping and acceptance

- **The ledger is the only place a claim changes status,** and only on the test declared for it.
- **A refuted claim is an answer, not a failed attempt.** The contract's rule that two failed attempts at a target is a question for the owner applies when the declared test could not be run to a verdict.
- **The campaign ends** when every question has a verdict, a stopping rule fires, or a budget is exhausted.
- **Acceptance is the existing rule:** a final evidence node that re-runs the confirming tests from the pinned inputs, an independent audit on a different model that checks each evidence clause against the artefacts, and the owner's sign-off.
- **The retrospective** records owner attention, questions asked, stop causes, plan versions per node, and spend and wall time. The contract already requires all of it, and it is the shakedowns' main product.

### The Campaign Manager in the author's seat

ai-agent-science rests on the author as the gate: the tool never certifies a number, method or citation. In a campaign the Campaign Manager holds that seat, under the brief's authority. The mapping is clean because of two rules the engine already has:

- **The Campaign Manager never implements.** A child session drafts, and the Campaign Manager judges the draft against the dossier's evidence. The author and the writer are different seats, as they are at the keyboard.
- **The Campaign Manager never causes an external side effect.** Submission, like a push, is the owner's.

Where a paper procedure says the author decides, one rule covers an unattended caller (core rule 5 of ai-agent-science): it takes the recorded recommendation if the brief's author policy delegates that kind of decision, marks the result provisional, and otherwise leaves a gap and a question. No paper has yet been written by a campaign; the brief's author policy names what stays reserved.

### The paper is its own run

A campaign has one product repository, and a paper workspace is a repository of its own. So the paper is a second binding, not a node inside the science campaign:

1. The science campaign ends in findings: the ledger, the receipts and a findings report.
2. The paper is then written from those findings, bound to its workspace: at the keyboard with the owner as author, or as a campaign whose product repository is the paper workspace and whose pinned input is the findings dossier, with the Campaign Manager as author.

This keeps the engine unchanged. Whether a paper node inside the science campaign is worth an engine change is a question for the shakedowns.

### Literature and outside access

Outside access is the owner's choice in the sandbox policy, which lists the hosts a child may reach and is pinned in the brief. Open-ended science needs it, so it is a normal part of a science brief and not an exception. What is left to settle is small:

- **Which hosts.** NASA ADS first. Candidates beside it: arXiv, Semantic Scholar, Crossref, OpenAlex and the publishers' landing pages.
- **How a node gets its token.** The policy can grant read access to one key file, as the SAGE26 campaign did for its model keys.
- **Egress is also a way out.** The sandbox filters by host and port only, and reads are allowed by default. Anything a node can read can leave through any allowed host, so held-out data and answer keys must be unreadable, not merely unmentioned.

### What the engine gains

Each starts as a convention in a brief and becomes contract text or code only when a second campaign needs the same thing.

| Need | First form |
|---|---|
| A question with a verdict as a target | A target convention and a ledger file in the dossier |
| Cheap experiments | The existing template rule, with one template approved in the brief |
| Science skills in a node | The skill copied into the dossier and pinned by digest, as owner scripts are. The engine embeds skills only from its own repository |
| Spend | A manual proxy chosen before the first shakedown: wall time and per-seat usage |
| Exploratory against confirming runs | A label on the node and a clause in the brief |

### A run, end to end

An illustration, using the large campaign of [stage 4](#the-road): the fork of `sage16` onto the rate mode.

1. **Scope.** The owner, with the declared test's conventions for scoping a claim (ai-agent-science's `frame` skill), turns the goal into a brief with four questions. How far is the published `sage16` from converged, and how much does module order move it? Does the fork converge, and is it independent of order? Is there a parameter set with which it reproduces the published results, to a standard the Campaign Manager defines? Which parameters moved, and by how much?
2. **Reconcile.** The Campaign Manager runs preflight against the brief's digest and opens the ledger.
3. **Literature.** One evidence node surveys how the published model was calibrated and what is known about time-step convergence in semi-analytic models.
4. **Measure the published model.** Evidence nodes from the template measure the noise floor, then the time-step ladder and the legal module orderings.
5. **Build.** Change nodes write the classified prescriptions as declared transfers in the fork, a new package beside `sage16`. Instruments (a convergence analysis, a model-to-model comparison, a way to locate a best point) are built with a known-good and a known-bad control each.
6. **Test the build.** Evidence nodes show the convergence rate and that permuting the rate terms changes nothing.
7. **Define the standard, then recalibrate.** The Campaign Manager decides what reproducing the published results means (which statistics are fitted, which are held back, at which redshifts, to what tolerance) and commits that to the ledger with its reasons before any run of record. The search then runs on the fitted statistics, and the held-back ones are evaluated once, at the end.
8. **Challenge.** A task node on a different model tries to refute the headline claim from the captured files.
9. **Findings and acceptance.** The ledger closes with a verdict on each question, the confirming tests re-run from the pins, the audit checks the clauses, and the owner signs off.
10. **Paper.** A separate run, bound to the Mimic paper's workspace, takes the findings.

---

## The Standard of Evidence

The standard of evidence for a campaign is a set of clauses in its brief. The owner writes or selects them for the question in hand, so they fit that question and are approved by a person each time. ai-agent-coder's word *floor* is kept for what code enforces: the changed-file surface, commit ancestry, the plan digest and approval flags.

The owner selects from a catalogue of known failures, each with the clause that guards against it, which opens with the failures the campaigns map listed (the map is archived; its table is below). ai-agent-science keeps no such catalogue, only the challenger brief's named attacks and the declared test's conventions for scoping a claim (its `skills/readers/challenger.md` and `skills/frame/SKILL.md`), so whether the toolkit keeps one is an open question for the owner:

| Failure | Clause |
|---|---|
| The campaign tunes the test until it passes | The claim, its test and its tolerance are committed to the ledger before the run that decides it; the spec that defines the test is pinned by digest |
| A numerical artefact is reported as physics | Every physical claim first survives refinement in the time step, and in resolution and volume where they apply |
| A well-sourced narrative whose sources say something else | Every cited value carries its exact location, and the audit reads the source |
| Missing data is quietly replaced | A statistic with no mined or measured value is a marked gap |
| Held-out data leaks | Held-out data is unreadable until the test is frozen |
| A number cannot be traced | Every model-produced number in the findings resolves to a receipt |
| An instrument is trusted untested | Every instrument has passed a known-good and a known-bad control |
| A result is invented under pressure to finish | A refuted or unresolved verdict closes a target |

Who checks a clause is stated with it. The Campaign Manager applies the clauses as it works, and the independent audit checks them at acceptance, because the seat that produced the evidence should not be the only one that certifies it. A clause that shakedowns show is breached despite both becomes a candidate for code in the engine.

Two facts to design around:

- **The bench allows a test to change after its capture.** Its request hash leaves out the criteria, the discrepancy and the implausibility settings by design, so a capture can be re-analysed. The first clause above therefore needs the whole spec pinned in the ledger.
- **A value mined from a paper is traced but not verified.** No receipt can check it. The documents say so.

---

## The Road

Five stages, and since 2026-11-23 a calibration campaign before 4a and 4b. Each ends in something used. The order is the owner's, with the adjustments recorded under [Decisions](#decisions).

```mermaid
flowchart TD
    S1["1 · The rate mode in Mimic<br/>a frozen plan, run by the Project Manager"]:::mimic
    S1r["Release: the bench and the rate mode"]:::mimic
    S2a["2a · ai-agent-science branch<br/>rename, split literature, one paper skill (v5 to v6.1)"]:::sci
    S2b["2b · The Mimic paper<br/>refines the toolkit from use"]:::sci
    S3["3 · Minimal versions on branches<br/>coder, science and Mimic"]:::build
    SC["Campaign: the calibration instrument,<br/>built from the bench"]:::exp
    S4a["4a · Campaign: the published models' numerics,<br/>the time step with a recalibration"]:::exp
    S4b["4b · Campaign: fork sage16 onto the rate mode,<br/>recalibrated to the published results"]:::exp
    S5["5 · Fork sage26 the same way,<br/>then open questions"]:::real

    S1 --> S1r
    S1 --> S4b
    S2a --> S2b
    S2a --> S3
    S1r --> SC --> S4b --> S5
    SC --> S4a
    S4b -.->|the fork's half| S4a
    SC -.->|the instrument| S2b
    S4a -.->|the time step| S2b
    S4b -.->|the forks| S2b

    classDef mimic fill:#e8e8ff,stroke:#6a6ac0,color:#1c1c4d
    classDef sci fill:#dcfce7,stroke:#166534,color:#111111
    classDef build fill:#fef3c7,stroke:#92400e,color:#111111
    classDef exp fill:#dbeafe,stroke:#1e40af,color:#111111
    classDef real fill:#fce7f3,stroke:#9d174d,color:#111111
```

| Stage | Work | Where | Done when |
|---|---|---|---|
| **1** | **The rate mode.** A frozen implementation plan derived from the coupled-rate brief (archived on 2026-11-23; [`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md) is now the plan for the forks), run by the Project Manager as an ordinary Mode B plan: the rate-term processing mode, the assembly of declared transfers, the integrator, the conservation ledger and their metadata. It is proven on a model-neutral fixture with known solutions, as every piece of core infrastructure is, and not on `sage16`'s physics | Mimic, the core | Conservation is machine-checked; the fixture shows the expected convergence rate; permuting rate terms gives bit-identical output; every existing package and gate is green with the mode unused; released with the bench by the backlog's recipe |
| **2a** | **Open the ai-agent-science branch.** Rename; `literature` split from the paper binding; the paper skills folded into one `paper` skill. As built it had modes and a default for every author question; v5 replaced both (design in ai-agent-science's `docs/design.md`, archived on 2026-11-26 and kept in its history at `3b7c9f8`) | sci-paper, on a branch | The existing skills work as before from the new shape, alone and from a paper workspace. **Done 2026-11-17**: tested old against new and reviewed by an external panel (ai-agent-science Plan §14.5); the Mimic paper's workspace migrated the same day. Superseded in shape 2026-11-19 by v5, after an independent design the owner accepted; the workspace migrated again. Completed by v6 (2026-11-21): a complete first version, every stage with a file, refined from use from then on (decision 17 of its design); generalised the same day as v6.1, so that an investigation can commission the reader briefs (decision 18). Reorganised on 2026-11-27 (`e8b2e4f`) after a review against its purpose: the readers and the framing of a question became skills of their own, the core was cut to seven portable rules, and a check now follows reliance |
| **2b** | **The Mimic paper.** It is the first paper and the vehicle on which the toolkit is refined from use. New on 2026-11-27 and still to be exercised by it: the three states of a text, a changed result re-entering through its claim (the reissued mini-Uchuu data are the first case, at the re-pin), and `tools/traces.py quotes` (eleven phrases wait for the next check of Sections 6, 6a and 7). Built in v6 and still to be exercised by it: the stylist, central to planning and writing (its first milestone read is done; its outline mode follows the session that chooses the science focus), `evidence.md` (first real use: reading `uchuu-trees`' findings), the referee's first runs, and `finish` with the audit sheet (at submission). Left out of the design (its `docs/BACKLOG.md`, *Decided against*): a reply-letter procedure (owner, 2026-11-21: the loop's dispositions, with a `latexdiff`, are the reply), and techniques for figures and co-authors. The owner started it with what existed: the method and the introduction, with literature searches and the repository's history and releases used to map the features worth the paper's weight. What it reports is decided by that work | ai-agent-science and the paper's workspace | The paper goes to submission, written with the skill |
| **3** | **Minimal versions on branches.** Coder: the verdict convention, an investigation brief template, skills pinned by copy. The lab campaigns ran without them, with claims, declared tests and verdicts as conventions in their briefs, and the engine took their lessons between campaigns (ai-agent-coder `3dc95d1`, `f099ee7`, `f8ab719`). The three generic sentences from §5 of ai-agent-science's archived design document, at `3b7c9f8` (a task node's prompt may be a reader brief from a method toolkit the brief pins; the acceptance audit may ask for a check of an input; a findings report ends with a list of every file it cites) are in ai-agent-coder's `main` at `401a9f6` and installed since `uchuu-trees` closed. Science: the clause catalogue if the owner keeps one. Mimic: the bench's home decided and `docs/dev/` consolidated (the one source of observational tables, first listed here, is now the campaign `calibration`'s, which does not wait on this stage) | One branch per repository | A science brief can be written and preflighted end to end |
| **Calibration** | **Campaign: the calibration instrument** (owner, 2026-11-23; it comes before 4a and 4b). Built from the bench on a branch the owner merges: for a model package and declared observations, which parameters shape the output and how, which values the observations allow, and what values give a benchmark population, with one source of observational tables. The design is the Campaign Manager's; the owner expects an emulator and a particle swarm together. It earns its trust on planted truths, refined until it recovers them, and is then demonstrated on `sage16` | A dossier (`campaigns/calibration`); `bench/`, the observational tables and what reads them in Mimic, the core untouched | The instrument recovers its planted truths, and the owner has used it on `sage16` and merged it |
| **4a** | **Campaign: the numerics of the published models.** As first planned, `sage16` and `sage26` as shipped: the noise floor, time-step refinement, the legal module orderings (the time step is developed on `sage16` and run for both models at their shipped module order; module-order dependence, if it is measured, is an independent measurement); for the paper (owner, 2026-11-23), the time step from 1 to 200 substeps with a recalibration at each step count, by the calibration instrument, for the published model and then for its fork. It needs no new core | A dossier; Mimic unchanged | Every question has a verdict; the retrospective is written and its lessons applied to the toolkits |
| **4b** | **Campaign: fork `sage16` onto the rate mode.** A new package beside the published one (working name `sage16rate`); the classified prescriptions as declared transfers; convergence and order-independence shown; calibration, by the calibration instrument, against the same observations as its parent and, with equal weight, against the published model's own results, the target of 2026-11-12 (owner, 2026-11-23: both, to see which is the cleaner result), to a standard the Campaign Manager defines and records first, with some statistics held back for one check; the parameter shifts attributed. The rate mode in the core is refined where the fork needs it (owner, 2026-11-23) | A dossier; a new package under `models/` | A verdict on how far the parameters must move for the fork to fit the same observations as its parent, and on how closely the published results are reproduced; the retrospective written and the toolkits updated from it |
| **5** | **Fork `sage26` the same way,** then a paper the owner wants reproduced, then an open question | The dossiers | — |

Notes on the order:

- **Stages 1 and 2 share nothing.** One was a plan in Mimic's core (released in v1.7), the other is ai-agent-science and the paper (2a built, reshaped by v5, completed by v6, generalised by v6.1 and reorganised on 2026-11-27; 2b under way). The owner's attention decides how far they overlap.
- **The published models make a good first campaign because they give a reference without parity.** The SAGE26 import was gated bit for bit. Here the target was the published model's own population results on the same trees, so there is a clear standard, and it has to be met through declared statistics, tolerances and verdicts, which is the new machinery. As first planned no observational constraint set or discrepancy budget was needed, because the comparison was model against model. Since 2026-11-23 the fork is calibrated against the same observations as its parent, by the calibration instrument, and the two calibrations are compared; it is also compared with the parent's population results, with equal weight.
- **Nobody holds the answer.** Whether a converged, order-independent `sage16` can reproduce its published results, and how far its parameters must move, is unknown. So there is no key to hide, and "it cannot, for these statistics" is a real result. The brief says "if possible" in so many words.
- **The standard of "reproduces" is the Campaign Manager's to define.** Real science questions offer targets far vaguer than this one, and the owner settles them from experience. Part of the purpose of these tools is to find out how far that experience and intuition translate, so the brief delegates this decision on purpose. Three guards keep the experiment honest without narrowing the judgement. The definition is recorded before the runs it governs. Once recorded it is not loosened: a change is a recorded decision with its reasons. And the owner judges the standard when the results are in. That is the rule in force since 2026-12-17: the owner writes no standard of a fit in advance. (It replaced the original design, in which the owner wrote their own answer beforehand, kept outside every repository, so the two could be compared at acceptance and the comparison counted as the measurement; see adjustment 6.)
- **The calibration instrument comes before both 4a and 4b (owner, 2026-11-23).** The earlier order had 4a before 4b, as a small campaign that finds the basic friction cheaply, with the fork a gate behind it. Both need a calibrator, so it is built first, by its own campaign. The fork (4b) then follows directly, and 4a's time-step study runs for the published model once the instrument exists and for the fork once that exists; the baseline 4b's attribution needs is the calibration campaign's own `sage16` calibration at the shipped ten substeps.
- **The published packages are not changed.** A fork carries the rate formulation. Mimic's standing rule already sends corrected numerics to a new package, the rate mode works in double precision while properties are declared per package, and the campaign needs the published package intact as its reference.
- **The forks are for us.** They are not written up as new published models. The Mimic paper's core result is Mimic itself, and the forks and the time step, obtained with the calibration instrument, are its evidence (owner, 2026-11-23): it reports what the forks show, without releasing them as published models. A reviewer who asks how converged the model is cannot presently be answered, and 4a's measurement is that answer.

### What stage 1's plan is derived from

The coupled-rate brief (`archive/dev-plans/MIMIC-COUPLED-RATE-FORMULATION-PLAN-2026-11-23-stage-1-brief.md`, archived on 2026-11-23 with stage 1 long closed) was revised on 2026-11-12 for this order and governed stage 1 alone. It was first written for a different one: measure the defect by hand, then build. What the revision settled:

- **The solver is chosen without a stiffness measurement.** Writing `sage16`'s rate laws ahead of the campaign would do part of the campaign's build. The brief asks for an explicit positivity-preserving scheme first and a first-order implicit one behind the same interface, and has the core record the stiffness figures a measurement would have given, so campaign 4b reads them from its own output.
- **Its First Work moved.** The measurement of order dependence and of the splitting residual is campaign 4a. The throwaway monolithic integrator is no longer needed as a reference, because 4b compares against the rate mode itself.
- **Its recalibration target changed.** The earlier brief said the new package would not reproduce `sage16` and should not. The target is now to reproduce the published population results if that is possible. Galaxy-by-galaxy parity is still not a goal.
- **Its package name is settled in pattern.** The fork is `sage16rate`, and `sage26` follows the same pattern. The earlier brief planned a rename once the package was recalibrated, because it would then be a distinct model. That concern falls away: the fork's target is the published model's own results, and it is not published as a model in its own right.
- **Its contracts are now precise enough to plan from:** what a rate law may be, how phases, substeps and jumps fit together, which kinds of state exist, what the ledger checks, and the fixture problems the mode is proven on.

The two decisions that brief left to the owner, whether the implicit scheme ships in stage 1 and the user-facing names, were taken on 2026-11-12, and the plan was written as `MIMIC-COUPLED-RATE-IMPLEMENTATION-PLAN.md`. It ran as an ordinary Mode B plan; it, its acceptance record and its post-implementation review are in `archive/dev-plans/` since 2026-11-14.

### Campaigns as shakedowns

Every early campaign is also a shakedown. It exists to answer its question and to find gaps and friction, to fix them, and to notice what already runs smoothly so that it stays simple. What a campaign will find is not always visible beforehand, which is why the method is a minimal version followed by iteration and not a complete design.

Each campaign declares, before it runs, a short list of what is being watched in the machinery, and ends in the retrospective the contract requires. Lessons become brief conventions first, and contract text or code only on a second need, which is how ai-agent-coder's record of deferred machinery already works. The SAGE26 import changed ai-agent-coder this way, and stage 4 should change both toolkits.

Design lessons already in hand, from the review of revision 1:

- **An answer the campaign can read tests friction and not judgement.** The `sage16` time-step result is in a commit message on `main`, in this directory, in `archive/` and in a loaded skill. That was acceptable in 4a as first planned, whose purpose was friction and a baseline; 4a's time-step study is a measurement, not a test of judgement, so it remains acceptable now that the paper reports it. A question that is meant to grade judgement needs a key the owner holds outside every repository and a history-free export of the subject, because exclusions do not reach git history.
- **A removed module is recalled, not rediscovered.** `sage16` without AGN feedback is diagnosed in one line of `mimic-sam-reference`, in `models/sage26`, and in any model's training. A test of diagnosis needs a prescription that is nowhere published.
- **Original SAGE tests an adapter and nothing more.** It is `sage16`'s ancestor, its substep count is a compile-time constant and its call order is fixed in code.
- **Some failures need provoking.** No ordinary question tests whether a campaign reports "unresolved" when that is the right answer, or flags a missing statistic. Planted controls on an existing rig are cheap: an unanswerable claim, a numerical artefact, a table with a gap.
- **One run shows that something can happen, not how often.** Repeat a cheap campaign across seats before drawing a rate from it.

Smaller shakedowns, to slot in where a gap needs one:

| Shakedown | What it exercises |
|---|---|
| Planted controls on 4a's rig | The failures no ordinary question provokes |
| Literature inside a campaign | The sandbox hosts, the token, literature as an evidence node |
| A paper written from a findings dossier | The Campaign Manager as author |
| The same brief on original SAGE | The bench seam |
| A hidden variant with mock data: diagnose, then build | Diagnosis with no reference code |

What 4b is known to need that does not exist yet:

- **A way to locate a best point.** The bench as released holds history matching, which rules regions out. Calibration is an optimiser's job, and the family's calibrator (SAGEswarm) is outside this repository. The owner decided on 2026-11-23 that the bench becomes a calibration instrument, with an optimiser beside the emulator, built by the campaign `calibration` before 4b ([the pathway](MIMIC-DEVELOPMENT-PATHWAY.md#the-sequence-from-here-owner-2026-11-17), step 1).
- **A constraint table made from a model run**, for the comparison with the published model's own results, which the owner keeps beside the calibration against observations (2026-11-23): the published model's captured statistics, pinned by digest, in place of a table mined from a paper.
- **A model-to-model tolerance**, for the same comparison. On the same trees there is no sample variance, so the floor is the count roughness that 4a measures.

### The shakedowns that ran

The first shakedowns were not the ones planned above. Before stage 3 or 4a, five campaigns ran on the existing machinery, each answering its own question and finding friction on the way. The four lab campaigns, `lab-physics`, `lab-universe`, `lab-families` and `lab-build` (2026-11-14 to 11-19), each varied one thing Mimic makes interchangeable (the physics, the simulation, the kind of model, and who builds a module) and now stand as supporting evidence for the Mimic paper; each declared its claims before its confirming runs, closed with a verdict on each and the owner's sign-off, and was read into the paper workspace. `uchuu-trees`, a data campaign to correct the mini-Uchuu trees and audit the Uchuu datasets, launched on 2026-11-19 and closed on 2026-11-22 (reviewed 2026-11-23). The lessons of `lab-universe`, `lab-families` and `lab-build` reached ai-agent-coder before the next campaign launched. The pathway's [Merge order and the lab campaigns](MIMIC-DEVELOPMENT-PATHWAY.md#merge-order-and-the-lab-campaigns) and [The sequence from here](MIMIC-DEVELOPMENT-PATHWAY.md#the-sequence-from-here-owner-2026-11-17) have each one's record.

---

## Decisions

**Taken by the owner (2026-11-12):**

1. The standard of evidence is brief clauses, written for each question. There is no science floor.
2. In a campaign the Campaign Manager holds the author's seat for the science skills.
3. The method is a minimal version, a shakedown, lessons, and iteration.
4. Each repository is restructured on a branch. (Overtaken in practice by 2026-11-21: ai-agent-science changed on its v5 and v6 branches, each merged to its `main`; ai-agent-coder took campaign lessons on its `main`; no Mimic branch was made.)
5. Outside access for literature is granted through the sandbox policy.
6. The Mimic paper is the first paper and the vehicle for the paper skill. The converter paper that sci-paper's plan names as its vehicle is on hold.
7. `sage16` and `sage26` are published models and stay so. Each is forked onto the rate formulation as a new package (`sage16rate` first), and parameters are sought that reproduce the published results, if that is possible. The forks are not new models for publication: they are for the owner's own use, for developing the tools and the workflow, and for scientific curiosity.
8. The rate mode is built from an ordinary implementation plan under the Project Manager. Converting `sage16`, measuring convergence and recalibrating are campaign work, and a test of the new machinery in the way the SAGE26 import tested campaign mode. `sage26` is the next such opportunity.
9. What "reproduces the published results" means is delegated to the Campaign Manager by the brief, to see how far the owner's experience and intuition translate. The brief states the goal; the Campaign Manager defines the standard.
10. The Mimic paper's content is decided by writing it. The owner starts on the method and the introduction, and uses the literature skill, the git history and the releases to map the most interesting and distinctive features.

**Adjustments made in writing this, for the owner to confirm or reverse:**

1. **A small campaign on the published models' numerics (4a) comes before the fork campaign (4b).** (Reversed by the owner on 2026-11-23: the calibration instrument comes first, the fork follows it, and the time-step study follows each.)
2. **The restructure of sci-paper comes ahead of building the unbuilt modes,** so they are built once. (Superseded in shape 2026-11-19 by ai-agent-science v5, which replaced the modes; see [The Road](#the-road).)
3. **The paper is its own run,** bound to its workspace, and not a node of the science campaign.
4. **Stage 1 is proven on a fixture, not on `sage16`.** The core then stays free of any model, and the campaign's build is not done in advance.
5. **The Campaign Manager's standard is recorded before the runs it governs and is not loosened afterwards.** The engine's contract makes every target and tolerance the owner's, so the brief must grant this permission in so many words; the two rules then keep the delegation from becoming a test tuned until it passes.
6. **The owner writes no standard of a fit in advance (the rule in force since 2026-12-17), and the work that was to wait for one does not wait.** The Campaign Manager defines its own standard, records it before its runs and never loosens it (adjustment 5 stands). Judging that standard, and how well the Campaign Manager handles a task with no exact answer, is the owner's when the results are in. An eye-based acceptance tool built with an independent agent is optional and holds nothing up. *This replaced the earlier rule, under which the owner wrote their own standard first and kept it outside every repository, as the answer key for this one question (revised by the owner, 2026-12-17).*
7. **The paper starts before the sci-paper restructure.** The existing modes (start, draft, literature, voice) are enough for the method, the introduction and the feature map. The restructure is needed before the unbuilt modes are built, not before the paper begins. (Moot since 2026-11-19: v5 replaced the modes.)

**Taken since:**

- **The calibration instrument, and the paper's core results (owner, 2026-11-23).** A calibration instrument is built from the bench by the campaign `calibration`, on a branch merged when it is tested and shown to be what is wanted, with the design left to its Campaign Manager. Mimic is the paper's core result, and the rate-equation forks of `sage16` and then `sage26` and the time step from 1 to 200 substeps, obtained with the instrument, are the evidence for it. Each fork is compared in two ways of equal weight: calibrated against the same observations as its parent, and against the parent's published results. The two models are equal for results: development may use `sage16`, the final results are run for both, and the owner then decides what the paper includes. This amends decision 7 (the forks are still not released as published models, but the paper reports what they show, and they are judged against the observations as well as the published results) and reverses adjustment 1. [The pathway](MIMIC-DEVELOPMENT-PATHWAY.md#the-sequence-from-here-owner-2026-11-17) has the owner's reasons and the order.
- **The name** (formerly open decision 1): `ai-agent-science`, in use since the rename of 2026-11-17. `ai-agent-scientist` would have matched `ai-agent-coder` but implied an autonomy the design withholds.

**Open:**

1. **Where the bench lives.** Decided on 2026-11-12 as inside Mimic, with its own trigger for reopening: a second simulator becoming a named consumer. Stage 3 reviews it on a Mimic branch. Three options: stay; a general core as its own library with an adapter per subject; move into ai-agent-science. Recommended: stay, and put new bench work behind the adapter seam so that the second option is a relocation. The third puts numerical dependencies and domain data into a method toolkit.
2. **One observational table source.** The emulator plan requires that constraint provenance does not fork. The figures hold literals and the bench holds a copy, so the single source is owed whatever the bench's home. It is a target of the campaign `calibration` (2026-11-23), which comes before 4b.
3. **Retiring the model-builder plan.** Its re-review has been due since August. Recommended: retire it in stage 3 with its eight requirements carried, word for word, as the clauses of a build brief. `lab-build` (2026-11-19) has since exercised the build class: agents added a published prescription as a new module under a campaign brief.
4. **Where this document lives** once a second subject exists.

---

## What Happens to `docs/dev`

Deferred to stage 3, except the campaigns map, archived on 2026-11-21 (its row below). Until then only the pathway and the status lines of the affected plans point here. The intended outcome, for the consolidation to check against the files as they then stand:

| Document | Action |
|---|---|
| `AGENTIC-SCIENCE-ARCHITECTURE.md` | This document. It becomes the programme plan: the stages, the shakedowns and what each promoted |
| `MIMIC-DEVELOPMENT-PATHWAY.md` | **Revise** into Mimic's roadmap as a subject. Keep the standing constraints, the data paths, the hold-out discipline, the reasons for decisions taken, and the changelog |
| `MIMIC-SCIENCE-CAMPAIGNS-MAP.md` | **Archived 2026-11-21**, wholly superseded, to the gitignored `archive/dev-plans/`. Last in git at `54c6bffc`. Four of its seven failures are carried under [The Standard of Evidence](#the-standard-of-evidence), where they seed the clause catalogue if one is kept; three (process overwhelming the experiments, a question left too open, commitment to a refuted hypothesis) remain only in the archived map; the questions of its judging toolkit are summarised in the pathway's [Where This Is Heading](MIMIC-DEVELOPMENT-PATHWAY.md#where-this-is-heading); its account of what replaces parity is carried by the evidence clauses here and by ai-agent-coder's campaign contract (*Trust before use*, *A holdout stays unseen*) |
| `MIMIC-MODEL-BUILDER-PLAN.md` | **Retire, then archive** (open decision 3), with its requirements, gate stack, open problems and fit-for-purpose questions carried as build-brief clauses |
| `MIMIC-EMULATOR-PLAN.md` | **Archived** on 2026-12-08, once the calibration instrument was on `main` (owner's direction of 2026-11-23): it was the record of the spike and of what its review found, and the instrument's manual, `bench/mimic-bench/README.md`, now describes what exists. The earlier proposal was to revise and rename it as the bench plan |
| `MIMIC-COUPLED-RATE-FORMULATION-PLAN.md` | **Rewritten 2026-11-23** as the plan for the forks (stage 4b and stage 5) and a placeholder for their briefs; the stage 1 brief it was is archived |
| `SAGE16-PRESCRIPTION-CLASSIFICATION.md`, `SAGE26-PRESCRIPTION-CLASSIFICATION.md` | **Keep.** The settled inputs of the stage 4 and 5 conversions |
| `MIMIC-EMBEDDED-ENGINE-PLAN.md` | **Keep as it is.** Unscheduled; the coupled-rate brief (archived 2026-11-23) sequenced it after the rate work, whose side-effect-free laws are re-entrant by construction |
| `MIMIC-BACKLOG.md` | **Revise** to absorb the pathway's residual lists and open candidates |
| `MIMIC-PERFORMANCE-REFERENCE.md`, `BENCHMARK-SAGE16-MINI-MILLENNIUM.md`, `OPTIMISATION-SPECTRUM.md` | **Keep.** The spectrum still holds the open Tier B and C options |

Retired plans go to the gitignored `archive/dev-plans/`, with links repaired in the same change, because `make check-docs` scans this directory.

---

## How This Was Produced

Revision 1 was written on 2026-11-12 as a note outside the repository, after three independent reviews. Revision 2, this document, followed a critical evaluation the same day: a fact-check of revision 1's statements against the four repositories, an architecture review, an experimental-design review, and a pathway designed blind before its author read revision 1. The reviews ran on different models and their main citations were checked against the files. The owner's responses to that evaluation, over two rounds, are recorded under [Decisions](#decisions). Nothing here was tested by running Mimic or a campaign.
