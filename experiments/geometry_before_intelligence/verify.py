"""Independent acceptance authority for the restricted four-cup solver format."""

import argparse
import ast
import hashlib
import io
import json
import os
import sys
import tempfile
from collections import Counter
from contextlib import redirect_stdout
from itertools import product
from pathlib import Path
from time import perf_counter_ns
from types import ModuleType
from typing import NamedTuple
from unittest.mock import patch


DIRECTORY = Path(__file__).resolve().parent
PROBLEM_SHA256 = "49856b4ed3701a6c37393352d948df4bb47a0f46e83f4b9efd7718adad5fc320"
# This specification belongs to the verifier. No generator code is loaded.
PERMITTED_WRAPPER = '''def solve(move):
    for turn, (mask, values) in enumerate(OPERATIONS, 1):
        def replace(selected, observed):
            low = selected & -selected
            high = selected ^ low
            index = (1 if observed & low else 0) + (2 if observed & high else 0)
            return values[index]

        outcome = move(mask, replace)
        if type(outcome) is not int or outcome not in (0, turn):
            raise RuntimeError("invalid move outcome")
        if outcome == turn:
            return outcome
    raise RuntimeError("operation sequence exhausted")
'''


class Reject(Exception):
    """A concrete contract violation."""


class Withhold(Exception):
    """The available evidence cannot support acceptance."""


def require(condition, reason):
    if not condition:
        raise Reject(reason)


def check_identity(snapshot, expected):
    digest = hashlib.sha256(snapshot).hexdigest()
    require(digest == expected, f"artifact identity mismatch: {digest} != {expected}")
    return digest


def selected_positions(mask):
    require(type(mask) is int, f"mask must be an exact integer: {mask!r}")
    require(0 <= mask < 16, f"mask outside four positions: {mask}")
    selected = [j for j in range(4) if (mask // 2**j) % 2]
    require(len(selected) == 2, f"mask must select two positions: {mask}")
    return selected


def check_replacement(value, aligned):
    require(type(value) is int, f"replacement must be an exact integer: {value!r}")
    require(value in aligned, f"unaligned raw replacement {value} for {aligned}")


def canonical_source(operations):
    return f"OPERATIONS = {operations!r}\n\n\n{PERMITTED_WRAPPER}".encode("utf-8")


def validate(snapshot):
    # Five records of all two-digit integers bound the largest canonical source.
    longest_record = (15, (15, 15, 15, 15))
    require(len(snapshot) <= len(canonical_source((longest_record,) * 5)),
            "source exceeds the restricted format")
    try:
        tree = ast.parse(snapshot.decode("utf-8"), mode="exec")
    except (SyntaxError, UnicodeError, ValueError) as error:
        raise Reject(f"invalid source: {error}") from error
    require(len(tree.body) == 2 and not tree.type_ignores, "unexpected module structure")
    assignment, wrapper = tree.body
    require(isinstance(assignment, ast.Assign) and len(assignment.targets) == 1
            and isinstance(assignment.targets[0], ast.Name)
            and assignment.targets[0].id == "OPERATIONS", "invalid operation declaration")
    expected_wrapper = ast.parse(PERMITTED_WRAPPER).body[0]
    require(ast.dump(wrapper) == ast.dump(expected_wrapper), "unexpected execution wrapper")
    try:
        operations = ast.literal_eval(assignment.value)
    except (SyntaxError, TypeError, ValueError) as error:
        raise Reject("operation declaration must be literal data") from error
    require(type(operations) is tuple and 1 <= len(operations) <= 5, "invalid plan length or type")
    for record in operations:
        require(type(record) is tuple and len(record) == 2, "invalid operation record")
        mask, values = record
        i, j = selected_positions(mask)
        require(type(values) is tuple and len(values) == 4, "expected four replacements")
        for value in values:
            check_replacement(value, (0, 2**i, 2**j, mask))
    # Exact spelling also excludes encoding directives, extra AST fields, and expressions
    # that literal_eval could otherwise collapse. Compile the original snapshot.
    require(snapshot == canonical_source(operations), "noncanonical source or executable data")
    return compile(snapshot, "<verified-solver>", "exec", dont_inherit=True), operations


def load_original():
    source = (DIRECTORY.parents[1] / "problem.py").read_bytes()
    if hashlib.sha256(source.replace(b"\r\n", b"\n")).hexdigest() != PROBLEM_SHA256:
        raise Withhold("original problem differs from the accepted baseline")
    module = ModuleType("verified_original_problem")
    exec(compile(source, "<original-problem>", "exec", dont_inherit=True), module.__dict__)
    return module


class ScheduledDraws:
    def __init__(self, start, schedule):
        self.start = start
        self.schedule = schedule
        self.initialized = False
        self.consumed = 0

    def randint(self, low, high):
        if not self.initialized and (low, high) == (0, 15):
            self.initialized = True
            return self.start
        if self.initialized and (low, high) == (0, 3) and self.consumed < len(self.schedule):
            rotation = self.schedule[self.consumed]
            self.consumed += 1
            return rotation
        raise Withhold("original interface requested an unexpected random draw")


class Step(NamedTuple):
    turn: int
    before: int
    mask: int
    observed: int
    replacement: int
    rotation: int
    after: int
    outcome: int


def physical_value(cups):
    return sum(value * 2**position for position, value in enumerate(cups))


class Trial:
    def __init__(self, start, schedule, operations):
        self.cups = tuple((start // 2**j) % 2 for j in range(4))
        self.schedule = schedule
        self.operations = operations
        self.trace = []
        self.recognized = False
        self.violation = None
        self.attempt = None
        self.original = None
        self.draws = None

    def move(self, mask, callback):
        if self.violation is not None:
            raise self.violation
        self.attempt = {"turn": len(self.trace) + 1, "mask": mask}
        try:
            return self.complete_move(mask, callback)
        except Reject as error:
            self.violation = error
            raise

    def complete_move(self, mask, callback):
        turn = len(self.trace) + 1
        require(not self.recognized, "additional move after recognition")
        require(turn <= 5, "sixth move attempted")
        i, j = selected_positions(mask)
        require(turn <= len(self.operations), "move beyond declared operations")
        declared_mask, values = self.operations[turn - 1]
        require(mask == declared_mask, "actual mask differs from declared operation")
        aligned = (0, 2**i, 2**j, mask)
        observation = self.cups[i] * 2**i + self.cups[j] * 2**j
        calls = []

        def checked_callback(selected, observed):
            require(not calls, "callback invoked more than once")
            self.attempt.update(selected=selected, observed=observed)
            require(type(selected) is int and selected == mask
                    and type(observed) is int and observed == observation,
                    f"callback arguments differ from expected {(mask, observation)}")
            raw = callback(selected, observed)
            self.attempt["raw_return"] = raw
            check_replacement(raw, aligned)
            require(raw == values[aligned.index(observation)], "callback differs from declared table")
            calls.append((selected, observed, raw))
            return raw

        if self.original is None:
            checked_callback(mask, observation)
        else:
            original_outcome = self.original.move(mask, checked_callback)
        require(len(calls) == 1, "missing callback invocation")
        actual_mask, actual_observation, replacement = calls[0]
        updated = list(self.cups)
        for position in (i, j):
            updated[position] = (replacement // 2**position) % 2
        rotation = self.schedule[turn - 1]
        after = tuple(updated[(p - rotation) % 4] for p in range(4))
        won = all(value == after[0] for value in after)
        outcome = turn if won else 0
        step = Step(turn, physical_value(self.cups), actual_mask, actual_observation, replacement,
                    rotation, physical_value(after), outcome)
        if self.original is not None:
            actual = (self.original.val, self.original.turns, original_outcome, self.draws.consumed)
            expected = (step.after, turn, outcome, turn)
            require(all(type(v) is int for v in actual) and actual == expected,
                    f"original (state, turns, outcome, draws) {actual!r} != {expected!r}")
            step = step._replace(after=self.original.val, turn=self.original.turns, outcome=original_outcome)
        self.cups = after
        self.trace.append(step)
        self.recognized = won
        self.attempt = None
        return step.outcome

    def finish(self, returned):
        if self.violation is not None:
            raise self.violation
        require(self.recognized, "solver stopped before genuine recognition")
        require(type(returned) is int and returned == len(self.trace),
                f"solver returned {returned!r} instead of recognized count {len(self.trace)}")


def execute(code, trial):
    namespace = {"__builtins__": {"enumerate": enumerate, "type": type, "int": int,
                                  "RuntimeError": RuntimeError}}
    exec(code, namespace)
    try:
        returned = namespace["solve"](trial.move)
    except RuntimeError as error:
        if str(error) not in ("invalid move outcome", "operation sequence exhausted"):
            raise
        raise Reject(str(error)) from error
    trial.finish(returned)


def run_case(compiled, start, schedule, original=None):
    code, operations = compiled
    trial = Trial(start, schedule, operations)
    try:
        if original is None:
            execute(code, trial)
        else:
            draws = ScheduledDraws(start, schedule)
            with patch.object(original, "random", draws), redirect_stdout(io.StringIO()):
                trial.original = original.Problem()
                trial.draws = draws
                require(draws.initialized and draws.consumed == 0
                        and trial.original.val == start and trial.original.turns == 0,
                        "original initialization differs from contract")
                execute(code, trial)
    except Reject as error:
        return trial.trace, {"reason": str(error), "attempt": trial.attempt}
    return trial.trace, None


class Coverage:
    """One ledger for one initial configuration and one execution mode."""

    def __init__(self):
        self.schedules = set()
        self.prefix_steps = {}
        self.terminal_hits = Counter()
        self.failed = 0
        self.max_moves = 0

    def record(self, schedule, trace, failure):
        if len(schedule) != 5 or any(type(r) is not int or not 0 <= r < 4 for r in schedule):
            raise Withhold("invalid schedule key")
        if schedule in self.schedules:
            raise Withhold(f"duplicate schedule key {schedule}")
        self.schedules.add(schedule)
        self.max_moves = max(self.max_moves, len(trace))
        for depth, step in enumerate(trace, 1):
            prefix = schedule[:depth]
            if step.turn != depth or step.rotation != schedule[depth - 1]:
                raise Withhold(f"trace does not match its schedule at move {depth}")
            if self.prefix_steps.setdefault(prefix, step) != step:
                raise Withhold(f"inconsistent trace at shared prefix {prefix}")
        if failure is None:
            if not trace or len(trace) > 5 or trace[-1].outcome != len(trace):
                raise Withhold("successful ledger entry lacks genuine recognition")
            self.terminal_hits[schedule[:len(trace)]] += 1
        else:
            self.failed += 1

    def summary(self):
        if len(self.schedules) != 1024:
            raise Withhold(f"incomplete per-start coverage: {len(self.schedules)}/1024")
        depths = Counter()
        for prefix, count in self.terminal_hits.items():
            if count != 4 ** (5 - len(prefix)):
                raise Withhold(f"incorrect credit for terminal prefix {prefix}: {count}")
            if any(prefix[:i] in self.terminal_hits for i in range(1, len(prefix))):
                raise Withhold(f"trace continued past terminal prefix in {prefix}")
            depths[len(prefix)] += count
        succeeded = sum(depths.values())
        if succeeded + self.failed != len(self.schedules):
            raise Withhold("per-start coverage totals disagree")
        return {"evaluated": len(self.schedules), "successful": succeeded, "failed": self.failed,
                "distinct_executed_prefixes": len(self.prefix_steps),
                "distinct_terminal_prefixes": len(self.terminal_hits), "max_moves": self.max_moves,
                "termination_depths": {i: depths[i] for i in range(1, 6)}}


def verify_domain(compiled, original):
    modes = {"oracle": None, "original": original}
    per_start = {mode: [] for mode in modes}
    first_failure = None
    for start in range(16):
        ledgers = {mode: Coverage() for mode in modes}
        for schedule in product(range(4), repeat=5):
            oracle_trace = None
            for mode, module in modes.items():
                trace, failure = run_case(compiled, start, schedule, module)
                if mode == "oracle":
                    oracle_trace = trace
                elif failure is None and trace != oracle_trace:
                    failure = {"reason": "original trace differs from independent execution",
                               "expected": [step._asdict() for step in oracle_trace]}
                ledgers[mode].record(schedule, trace, failure)
                if failure is not None and first_failure is None:
                    first_failure = {"mode": mode, "start": start, "schedule": schedule,
                                     "consumed_prefix": schedule[:len(trace)],
                                     "trace": [step._asdict() for step in trace], **failure}
        for mode, ledger in ledgers.items():
            per_start[mode].append({"start": start, **ledger.summary()})
    report = {}
    for mode, starts in per_start.items():
        counts = {key: sum(row[key] for row in starts)
                  for key in ("evaluated", "successful", "failed", "distinct_executed_prefixes",
                              "distinct_terminal_prefixes")}
        if counts["evaluated"] != 16384 or counts["successful"] + counts["failed"] != 16384:
            raise Withhold("full-domain coverage totals disagree")
        counts["max_moves"] = max(row["max_moves"] for row in starts)
        counts["termination_depths"] = {i: sum(row["termination_depths"][i] for row in starts)
                                       for i in range(1, 6)}
        report[mode] = {"per_start": starts, **counts}
    return report, first_failure


def publish_verified(destination, snapshot, verified_digest):
    """No-overwrite publication on a filesystem supporting same-volume hard links."""
    check_identity(snapshot, verified_digest)
    stage = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".candidate-",
                                         delete=False) as stream:
            stage = Path(stream.name)
            stream.write(snapshot)
            stream.flush()
            os.fsync(stream.fileno())
        if stage.read_bytes() != snapshot:
            raise Withhold("staging bytes changed before publication")
        # Close every temporary handle first on Windows. link fails if the name exists.
        os.link(stage, destination)
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)


def expect_failure(kind, message, action):
    try:
        action()
    except kind as error:
        if message in str(error):
            return
        raise Withhold(f"control expected {message!r}, observed {error!r}") from error
    raise Withhold(f"control failed to detect {message!r}")


def self_test():
    # Deliberately losing fixture: it preserves the two selected cup values.
    plan = ((3, (0, 1, 2, 3)),)
    fixture = canonical_source(plan)
    compiled = validate(fixture)
    schedule = (1, 3, 2, 1, 0)
    passed = []

    def negative(name, kind, message, action):
        expect_failure(kind, message, action)
        passed.append(name)

    def check(name, condition):
        if not condition:
            raise Withhold(f"failed verifier control: {name}")
        passed.append(name)

    for name, mask, message in (("range", 17, "outside four"), ("bit count", 1, "select two"),
                                ("Boolean", True, "exact integer")):
        invalid = canonical_source(((mask, plan[0][1]),))
        negative(f"structural mask {name}", Reject, message, lambda: validate(invalid))
        trial = Trial(1, schedule, plan)
        negative(f"runtime mask {name}", Reject, message, lambda: trial.move(mask, None))

    for name, raw, message in (("out of mask", 4, "unaligned raw"),
                               ("Boolean", True, "exact integer")):
        invalid = canonical_source(((3, (raw, 1, 2, 3)),))
        negative(f"structural replacement {name}", Reject, message, lambda: validate(invalid))
        trial = Trial(1, schedule, plan)
        negative(f"runtime replacement {name}", Reject, message,
                 lambda: trial.move(3, lambda selected, observed: raw))
        check(f"no commit on {name} return", not trial.trace and physical_value(trial.cups) == 1)

    for name, prefix in (("unexpected import", b"import sys\n"),
                         ("top-level expression", b"0\n")):
        negative(name, Reject, "module structure", lambda: validate(prefix + fixture))
    negative("changed wrapper", Reject, "execution wrapper",
             lambda: validate(fixture.replace(b"return outcome", b"return False")))
    negative("artifact identity", Reject, "identity mismatch", lambda: check_identity(fixture, "0"*64))

    # These control drivers deliberately exercise guards independent of the wrapper gate.
    trial = Trial(0, schedule, plan)
    negative("premature stop", Reject, "before genuine recognition", lambda: trial.finish(0))
    check("initial win needs a completed move", trial.move(3, lambda m, o: o) == 1)
    negative("wrong reported count", Reject, "recognized count", lambda: trial.finish(True))
    negative("post-win attempt", Reject, "after recognition", lambda: trial.move(3, None))
    negative("sticky post-win violation", Reject, "after recognition", lambda: trial.finish(1))
    trial = Trial(1, schedule, plan * 5)
    for _ in range(5):
        trial.move(3, lambda m, o: o)
    negative("sixth move", Reject, "sixth move attempted", lambda: trial.move(3, None))

    trace, failure = run_case(compiled, 1, schedule)
    check("losing admissible schedule", failure is not None
          and failure["reason"] == "operation sequence exhausted")
    check("left rotation of position zero", len(trace) == 1 and trace[0].after == 2
          and trace[0].rotation == 1 and trace[0].outcome == 0)
    ledger = Coverage()
    ledger.record(schedule, trace, failure)
    negative("duplicate concealing missing schedule", Withhold, "duplicate schedule",
             lambda: ledger.record(schedule, trace, failure))
    negative("incomplete coverage", Withhold, "incomplete per-start", ledger.summary)
    other_suffix = (schedule[0], 0, 0, 0, 0)
    negative("inconsistent shared prefix", Withhold, "inconsistent trace",
             lambda: ledger.record(other_suffix, [trace[0]._replace(after=8)], failure))

    original = load_original()
    prior_random, prior_stdout = original.random, sys.stdout
    for start in (0, 1):
        oracle_case = run_case(compiled, start, schedule)
        original_case = run_case(compiled, start, schedule, original)
        check(f"original compatibility fixture start {start}", original_case == oracle_case)
    changed = validate(canonical_source(((5, (0, 4, 1, 5)),)))
    expected_step = Step(1, 3, 5, 1, 4, 1, 12, 0)
    for name, module in (("oracle", None), ("original", original)):
        steps, error = run_case(changed, 3, schedule, module)
        check(f"{name} replacement preserves unselected cups", steps == [expected_step]
              and error is not None and error["reason"] == "operation sequence exhausted")
    check("uniform-start executable recognition", run_case(compiled, 0, schedule)[1] is None)
    check("original bindings restored", original.random is prior_random and sys.stdout is prior_stdout)
    return passed


def assess(snapshot, evidence):
    digest = hashlib.sha256(snapshot).hexdigest()
    evidence["artifact_sha256"] = digest
    coverage, failure = verify_domain(validate(snapshot), load_original())
    evidence["coverage"] = coverage
    if failure is not None:
        evidence["counterexample"] = failure
        raise Reject("execution failed")
    for mode in ("oracle", "original"):
        if coverage[mode]["successful"] != 16384 or coverage[mode]["failed"] != 0:
            raise Withhold(f"{mode} lacks complete successful coverage")
    evidence["artifact_verdict"] = "ACCEPT"
    return digest


def verify_and_publish(regenerated, expected_digest, destination, evidence):
    evidence["regenerated_sha256"] = hashlib.sha256(regenerated).hexdigest()
    check_identity(regenerated, expected_digest)
    try:
        snapshot = destination.read_bytes()
        existing = True
    except FileNotFoundError:
        snapshot = regenerated
        existing = False
    evidence.update(existing=existing, regeneration_equal=snapshot == regenerated)
    verified_digest = assess(snapshot, evidence)
    require(snapshot == regenerated, "regeneration mismatch with independently verified artifact")
    if existing:
        if destination.read_bytes() != snapshot:
            raise Withhold("existing artifact changed during verification")
        evidence["publication"] = "verified existing bytes"
    else:
        publish_verified(destination, snapshot, verified_digest)
        evidence["publication"] = "installed verified bytes"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--sha256", metavar="DIGEST", help="verify regenerated bytes from stdin")
    args = parser.parse_args()
    started = perf_counter_ns()
    evidence = {}
    try:
        try:
            evidence["controls"] = self_test()
        except Exception as error:
            raise Withhold(f"verification authority self-test failed: {error}") from error
        if args.self_test:
            print(json.dumps({"self_test": "PASS", **evidence}))
            return 0
        regenerated = sys.stdin.buffer.read()
        verify_and_publish(regenerated, args.sha256, DIRECTORY / "generated_solver.py", evidence)
        disposition, status = "ACCEPT", 0
    except Reject as error:
        disposition, status = "REJECT", 1
        evidence["reason"] = str(error)
    except Exception as error:
        disposition, status = "WITHHOLD", 2
        evidence["reason"] = f"{type(error).__name__}: {error}"
    evidence.update(disposition=disposition, verification_ns=perf_counter_ns() - started)
    print(json.dumps(evidence, sort_keys=True))
    return status


if __name__ == "__main__":
    sys.exit(main())
