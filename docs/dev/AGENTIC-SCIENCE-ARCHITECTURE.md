# Agentic Science Architecture

**Status:** Direction, adopted by the owner on 2026-11-12, and not a frozen plan. The current work is the Mimic paper, whose order is in [the pathway](MIMIC-DEVELOPMENT-PATHWAY.md); this document is the longer direction it serves and is not needed to do it.

**Scope:** The architecture for autonomous model building and scientific exploration across three repositories, Mimic, ai-agent-coder and ai-agent-science: what each home owns, which tools exist and where they live, and what a science campaign run is. It reaches beyond Mimic and lives here because Mimic is the first subject; it moves when a second subject exists.

**Design guides:** ai-agent-coder's `docs/VISION.md` for the toolkits and the engine. Mimic's [`docs/VISION.md`](../VISION.md) and [`docs/STYLE-GUIDE.md`](../STYLE-GUIDE.md) bound what may live in Mimic.

---

## Summary

**Two toolkits hold method, and a subject is what they work on.** ai-agent-coder holds technical method and the one orchestration engine. ai-agent-science holds scientific method in four skills: `literature`, `frame` (an idea becomes a question with a declared test), `readers` (the challenger, checker, referee and stylist) and `paper`. The parts that meet the engine are `frame`, `readers` and the `paper` skill's evidence procedure (`evidence.md`), which reads findings back in. Mimic is the subject, and another model framework can stand in its place. A binding (a person at the keyboard, a paper workspace, or a campaign brief) picks the parts a piece of work needs.

Seven points define the direction:

1. **Mimic is a subject, not a third toolkit.** It describes only itself.
2. **There is one engine.** Campaign mode (Mode C) in ai-agent-coder runs every campaign. There is no science manager.
3. **Dependencies run one way.** The engine names no domain, the science toolkit names no subject, and only a brief names all the parts.
4. **The standard of evidence is a set of clauses in the brief.** The owner writes them for each question. Nothing is called a floor unless code enforces it.
5. **The Campaign Manager stands in the author's seat.** Where a science skill says the author decides or verifies, in a campaign that is the Campaign Manager, acting under the brief. A child session writes, the Campaign Manager judges, and anything that leaves the machine stays the owner's.
6. **Build a minimal version, run it, apply the lessons, repeat.** Campaigns find the gaps and the friction, and each toolkit takes the lessons between campaigns.
7. **The published models are the proving ground.** `sage16` and `sage26` stay as published. Forks of them onto the rate formulation develop the tools and the workflow; they are not new models for publication, though the Mimic paper reports what they show.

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
| **ai-agent-science** | Method | The science skills (`paper`, `literature`, `readers`, `frame`), of which the last three need no paper, so an investigation can commission them; a core of seven rules every agent reads, with the paper workspace's own contract beside the `paper` skill; the literature notebook format | Any subject; any orchestration |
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
| Campaign Manager (Mode C) | Plan and run many nodes against a brief; judge; merge | ai-agent-coder | Built, and used for every campaign since the SAGE26 import |
| `literature` | Search, follow citations, mine values with their exact source, trace provenance | ai-agent-science | Built on NASA ADS; it runs in a paper workspace, in a notebook directory a caller names, or with no paper |
| `summarise-paper` | Structured summary of one paper | ai-agent-science | Not in the toolkit: it exists in the owner's home skills, with a near-copy in two summary applications; to be one |
| `paper` | A one-page map of stages, none a gate, each with a file; procedures, techniques and `tools/traces.py`. Text is a sketch, a draft or checked, and a check is due before anything rests on it. It composes `literature`, `frame` and `readers` | ai-agent-science | Built. Its purpose and design principles are in the toolkit's `docs/VISION.md` |
| `frame` and `evidence.md` | Turn an idea or a claim into a question with a declared test (`frame`); the form findings come back in, how a paper pins them, and how a changed result re-enters through its claim (`evidence.md`) | ai-agent-science | Built. No campaign has yet called `frame` |
| Reader briefs | Each a file in `skills/readers/`, handed to a fresh context. The challenger tries to refute a headline claim from the artefacts; the checker asks whether each sentence says what its source says; the referee judges a paper against its field and journal; the stylist reads how a text communicates | ai-agent-science | Built. An investigation can commission any of them under its brief or plan (`skills/readers/SKILL.md`, *What a reader is given*) |
| Evidence-clause catalogue | The known failures of agent-run science, each with the clause that guards against it | Open | Not in the toolkit: its nearest are the challenger's named attacks and the declared test's conventions for scoping a claim (`frame`). Seeded, if kept, from the failure table under [The Standard of Evidence](#the-standard-of-evidence) |
| Mimic and its packages | Run specified physics deterministically, with provenance | Mimic | Built |
| `mimic-*` skills | Facts about Mimic, loaded by any agent working on it | Mimic | Built |
| The bench | Calibrate a model against observations: which parameters matter, which values the observations allow, and a benchmark point | Mimic, `bench/mimic-bench/` | Built |
| Observational tables | One source per observation, read by the figures and the bench | Mimic, `observations/` | Built |
| The published models | `sage16` and `sage26`, housed as published: the references the first campaigns are judged against | Mimic, `models/` | Built |

### What works today

| Configuration | Bound by | Use | Works today |
|---|---|---|---|
| ai-agent-coder alone | Keyboard or brief | Any software project | Yes |
| ai-agent-science alone | Keyboard or paper workspace | A literature question; framing an idea; an independent read of a document, a claim or a result; writing a paper | Yes: `literature`, `frame` and `readers` run with no paper, and `paper` writes a paper in its workspace, every stage having a file |
| Mimic alone | Keyboard | Running and extending a model | Yes |
| Coder and Mimic | Brief | A software campaign on Mimic (the SAGE26 import) | Yes |
| Science and Mimic | Keyboard, then paper workspace | An experiment, then the paper about it | In use: the Mimic paper |
| Coder and science | Brief | A science campaign on a code that is not Mimic | Never exercised |
| All three | Brief | A science campaign on Mimic | The goal. The paper's Result 3 is the first: one campaign is done, a second is next, and its brief may call the science skills |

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

An illustration: a fork of `sage16` onto the rate mode as a campaign of its own. The paper's Result 3 is set out differently, in [the results plan](MIMIC-PAPER-RESULTS-PLAN.md#result-3-recalibration-when-the-numerics-change).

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

The owner selects from a catalogue of known failures, each with the clause that guards against it, which opens with the table below. ai-agent-science keeps no such catalogue, only the challenger brief's named attacks and the declared test's conventions for scoping a claim (its `skills/readers/challenger.md` and `skills/frame/SKILL.md`), so whether the toolkit keeps one is an open question for the owner:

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

1. **Now: the Mimic paper.** Mimic and the toolkits are ready, v1.8 is released, and the first campaign of Result 3 is done. The release that closes its changes, Result 1, and a second campaign that holds Result 2 come next ([the pathway](MIMIC-DEVELOPMENT-PATHWAY.md)).
2. **Then:** a published paper the owner wants reproduced, then an open question.

### Designing a campaign that tests judgement

Every early campaign also exists to find gaps and friction in the machinery. Each declares beforehand what is being watched, and ends in a retrospective. A lesson becomes a convention in a brief first, and contract text or code only on a second need.

- **An answer the campaign can read tests friction and not judgement.** A question meant to grade judgement needs a key the owner holds outside every repository and a history-free export of the subject, because exclusions do not reach git history.
- **A removed module is recalled, not rediscovered.** `sage16` without AGN feedback is diagnosed in Mimic's own skills and in any model's training. A test of diagnosis needs a prescription that is nowhere published.
- **Some failures need provoking.** No ordinary question tests whether a campaign reports "unresolved" when that is right, or flags a missing statistic. Planted controls are cheap: an unanswerable claim, a numerical artefact, a table with a gap.
- **One run shows that something can happen, not how often.** Repeat a cheap campaign across seats before drawing a rate from it.
- **Do not pre-solve campaign content.** Fixing by hand a gap the campaign exists to find removes the test.

Smaller campaigns to slot in where a gap needs one:

| Campaign | What it exercises |
|---|---|
| Planted controls on an existing rig | The failures no ordinary question provokes |
| Literature inside a campaign | The sandbox hosts, the token, literature as an evidence node |
| A paper written from a findings dossier | The Campaign Manager as author |
| The same brief on original SAGE | The bench seam: SAGE is `sage16`'s ancestor, so it tests an adapter and nothing more |
| A hidden variant with mock data: diagnose, then build | Diagnosis with no reference code |

---

## Decisions

**Taken by the owner:**

1. The standard of evidence is brief clauses, written for each question. There is no science floor.
2. In a campaign the Campaign Manager holds the author's seat for the science skills.
3. The method is a minimal version, a campaign, lessons, and iteration.
4. Outside access for literature is granted through the sandbox policy.
5. The Mimic paper is the first paper and the vehicle for the paper skill.
6. `sage16` and `sage26` are published models and stay so. Forks are not released as new published models.
7. The Campaign Manager defines the standard of a fit where the owner delegates it, records it before the runs it governs and never loosens it. The owner writes none in advance and judges it with the results (2026-12-17). The brief grants this in so many words.
8. The paper is its own run, bound to its workspace, and not a node of a science campaign.
9. The model-builder plan is retired to `archive/dev-plans/MIMIC-MODEL-BUILDER-PLAN.md`; its eight requirements become, word for word, the clauses of the next build brief (2026-12-27). The campaigns `sage26` and `lab-build` have exercised that class.

**Open:**

1. **Where the bench lives.** Inside Mimic (2026-11-12), reopened if a second simulator becomes a named consumer. Recommended: stay, with new bench work behind the adapter seam, so that a move to a library of its own is a relocation.
2. **A catalogue of evidence clauses.** Whether ai-agent-science keeps one, seeded from the table under [The Standard of Evidence](#the-standard-of-evidence).
3. **Where this document lives** once a second subject exists.
