# Geometry Before Intelligence

*Intelligence determines what complexity can be navigated. Architecture determines what complexity must be navigated.*

## Objective

This experiment extends the existing benchmark by approaching its documented failure modes from a different architectural perspective. In the four-cup puzzle, a move observes and updates two positions before the disc rotates. The goal is to make all four cups agree. [Original benchmark](../../README.md) · [Puzzle definition](../../problem.py)

Rather than evaluating how effectively an LLM can navigate the original implementation space, this experiment investigates how architectural reasoning can reduce the intelligence required for synthesis.

Frontier intelligence assisted the upstream engineering of the problem space and its mechanical verification boundary. The resulting pipeline requires no further model inference to discover, verify, or execute its solution.

## The Architectural Inversion

The repository already includes computational search and verification approaches. This experiment emphasizes a different allocation of engineering responsibility: use intelligence upstream to identify invariants, establish constraints, reduce the problem space, and engineer an independent mechanical acceptance boundary.

| Responsibility | Allocation |
|---|---|
| Architectural reasoning | Human-directed frontier AI assistance |
| Constraint and verification design | Upstream engineering |
| Bounded synthesis | Deterministic search |
| Acceptance | Independent mechanical verification |
| Execution | Deterministic computation |

A specification fixed before synthesis governs which moves are admissible, what the solver may observe, and when a win counts. The residual synthesis problem is sufficiently tractable that a deterministic search can propose a fixed sequence of masks and observation-dependent callbacks without invoking a model.

An independent verifier decides whether to accept the generated executable. It checks the restricted wrapper and operation data, then executes those same bytes against a four-cup physical oracle and the original `Problem.move` interface. The oracle uses individual cup positions and draws no transition logic from the synthesizer.

The broader architectural principle is to allocate intelligence according to residual complexity rather than original problem complexity. Where inference remains necessary, less expensive models may be sufficient. Where mechanical computation is sufficient, inference is unnecessary. This experiment demonstrates the latter case.

**Intelligence requirements may descend. Engineering standards must not.**

## Results

| Metric | Result |
|---|---:|
| Legal labeled local operations | 1,536 |
| Distinct behavioral relations | 140 |
| Search relation applications | 2,223 |
| Distinct state sets discovered, including the initial and terminal sets | 17 |
| Synthesized sequence | 5 operations |
| Initial configurations verified | 16 |
| Start-and-rotation combinations verified per mode | 16,384 |
| Verification failures | 0 |
| Maximum legal moves to recognized success | 5 |
| Mean moves across enumerated combinations | 2.625 |
| Verifier controls passed | 33/33 |
| Successful repeated reproductions, including warm-ups | 22/22 |
| Reproduction-time LLM calls / third-party dependencies | 0 / 0 |
| Original repository files modified | 0 |

The labeled operation count follows from six masks and four possible replacements for each of four observations, giving `6 × 4⁴ = 1,536`. Catalog construction found 140 distinct one-move relations. The search counters report the work performed.

Both execution modes passed the same 16,384 cases, covering 1,024 five-rotation schedules for each of 16 starts. Initially uniform states also required a completed legal move to recognize a win. Schedules with the same start and rotations through recognition can differ in their unused suffixes. Each mode recorded 3,840 distinct executed prefixes, including 2,896 terminal prefixes.

| Move of first recognized win | 1 | 2 | 3 | 4 | 5 |
|---|---:|---:|---:|---:|---:|
| Schedule combinations per mode | 4,096 | 4,096 | 4,096 | 2,048 | 2,048 |

## Computational Cost

| Responsibility | Median |
|---|---:|
| Catalog construction | 2.031 ms |
| Search and reconstruction | 1.594 ms |
| Total synthesis through emission | 3.629 ms |
| Verifier phase | 2.208 s |
| Complete reproduction | 2.965 s |

The measurements used an Intel Core i7-1065G7, Windows 11, and CPython 3.12.3. To repeat them, run the command below twice to warm up, then 20 times sequentially in fresh processes against the installed artifact. Use the emitted nanosecond counters for the first four rows. For the last row, time each entire command from a parent process with `time.perf_counter_ns()`. The end-to-end interquartile range was 103 ms using linearly interpolated quartiles.

Summed over the 20 measured runs, the verifier phase took approximately 508 times as long as synthesis. It includes controls, structural checks, exhaustive execution in both modes, coverage accounting, and artifact identity checks.

The architectural investment was made upstream. Subsequent solution discovery and verification require no additional model inference.

## Reproduce

From the repository root, run this command with CPython 3.12.3 (the tested version). It uses the Python standard library and requires no external service or API key.

```text
python -I -B experiments/geometry_before_intelligence/synthesize.py
```

Success requires exit status zero and an `ACCEPT` disposition. The command regenerates the candidate, independently verifies the existing executable, and requires byte-for-byte equality. On first creation, only verified bytes are installed. The verifier reports `REJECT` for a demonstrated contract violation and `WITHHOLD` for insufficient evidence. Both block installation and return a nonzero status. Other pipeline errors can exit nonzero without a verifier disposition.

The accepted executable has SHA-256 `5ab00ad98cbec3a83cee6e1ce58ef30a359de85376bcd911233fdb0732efe1e3`

## Implementation Delta

| Artifact | Responsibility |
|---|---|
| [synthesize.py](synthesize.py) | Deterministic bounded synthesis and reproduction entry point |
| [verify.py](verify.py) | Independent executable verification and publication gate |
| [generated_solver.py](generated_solver.py) | Mechanically synthesized solution |
| [.gitattributes](.gitattributes) | Canonical LF line endings for the generated artifact |
| README.md | Experimental documentation |

The three Python files contain 691 physical lines, including 17 in the generated executable.

## Scope and Limitations

Planning and implementation were AI-assisted. Preliminary research included examining the author's reference solution. Independence here concerns the verifier's acceptance decision. The demonstrated guarantee applies to the stated puzzle domain, restricted executable format, independent verifier, and trusted runtime.

The timings characterize repeated reproduction on this machine. Total development effort, equivalent human-only engineering costs, and productivity on other workloads remain unmeasured. No comparison of model tiers was performed; the possibility of using less expensive models for other bounded synthesis problems remains an empirical question.

## License and Attribution

The original benchmark is copyright (c) 2025 Stefan Nolde. **The ATL-DI v1.1 license prohibits using the covered software and covered derivatives to train, fine-tune, distill, prompt-tune, or otherwise optimize AI models or systems.** Copies or substantial portions must retain the copyright and permission notices. Distribution of a covered derivative must prominently display the training prohibition. [Full license and permission notice](../../LICENSE.no-training)

## Conclusion

The existing benchmark documents legitimate limitations of probabilistic generation.

This experiment treats those limitations as architectural requirements.

Frontier intelligence was applied upstream to engineer the problem space and its mechanical acceptance boundary.

Subsequent synthesis required no model inference. The engineering standard remained unchanged.

The objective was not to demonstrate how much intelligence could solve the problem, but how much intelligence the architecture could make unnecessary.

**The generator was never supposed to be the verifier.**
