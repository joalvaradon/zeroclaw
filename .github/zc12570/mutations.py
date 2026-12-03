#!/usr/bin/env python3
"""Mutations of the staged orphan sweep, for a throwaway verification workflow.

    mutations.py list
    mutations.py check             every pattern occurs exactly once (no build)
    mutations.py apply  <id>       edit the working tree
    mutations.py verdict <id> <log> <rc>

A mutation is detected when the test run fails because a test failed, not
because the mutated code does not compile. CONTROL applies nothing and must
pass.
"""

import pathlib
import re
import sys

SWEEP = "crates/zeroclaw-log/src/orphan_sweep.rs"
GUARD = "crates/zeroclaw-log/src/temp_guard.rs"
WRITER = "crates/zeroclaw-log/src/writer.rs"

NAME_FILTER = """        if age < threshold {
            report.kept_recent += 1;
            continue;
        }
"""
IDLE_FILTER = """    if idle < threshold {
        return Outcome::KeptRecent;
    }
"""
OPENED_IS_FILE = """    if !opened.is_file() {
        return Outcome::KeptNotRegular;
    }
"""
MIGRATION_WARN = (
    '"log: legacy JSONL migration failed; daemon continuing with mixed-shape file"'
)
SLOT = """pub(crate) fn try_begin_sweep() -> Option<SweepSlot> {
    SWEEP_RUNNING
        .compare_exchange(false, true, Ordering::AcqRel, Ordering::Acquire)
        .ok()
        .map(|_| SweepSlot(()))
}"""
SLOT_NOT_ATOMIC = """pub(crate) fn try_begin_sweep() -> Option<SweepSlot> {
    if SWEEP_RUNNING.load(Ordering::Acquire) {
        None
    } else {
        SWEEP_RUNNING.store(true, Ordering::Release);
        Some(SweepSlot(()))
    }
}"""
ZERO_STAMP = """        if stamp_nanos == 0 {
            report.kept_future += 1;
            continue;
        }
"""
FUTURE_MTIME = (
    "        .and_then(|modified_nanos| elapsed_since(now_nanos, modified_nanos))\n"
)
PREFIX_CHECK = """    let rest = file_name
        .strip_prefix(active_file_name)?
        .strip_prefix('.')?;
"""
WINDOWS_UNLOCK = """        #[cfg(windows)]
        {
            self.lock = None;
        }
"""

# id: (what it breaks, [(file, old, new)], expected failing tests (any of))
MUTATIONS = {
    "CONTROL": ("no change; must pass", [], []),
    # --- kept from the first round, adapted to the staged sweep ---
    "M1": (
        "no filter on the age in the name",
        [(SWEEP, NAME_FILTER, "        let _ = threshold;\n")],
        ["a_recent_name_on_a_file_that_was_modified_long_ago_is_kept"],
    ),
    "M2": (
        "accepts any kind of entry (neither the listing nor the opened file is checked)",
        [
            (SWEEP, "            Ok(kind) if kind.is_file() => {}", "            Ok(_) => {}"),
            (SWEEP, OPENED_IS_FILE, ""),
        ],
        ["a_directory_with_an_orphan_name_is_left_alone"],
    ),
    "M3": (
        "the name reader accepts extra segments",
        [(GUARD, "    if parts.next().is_some() {\n        return None;\n    }\n", "")],
        ["only_the_exact_orphan_shape_is_ever_touched"],
    ),
    "M3b": (
        "the name reader does not require ASCII digits",
        [
            (
                GUARD,
                "    ascii_digits(pid_part)?.parse::<u32>().ok()?;",
                "    pid_part.parse::<u32>().ok()?;",
            ),
            (
                GUARD,
                "    ascii_digits(nanos_part)?.parse().ok()",
                "    nanos_part.parse().ok()",
            ),
        ],
        ["only_the_exact_orphan_shape_is_ever_touched"],
    ),
    "M4": (
        "the one-sweep slot is not atomic",
        [(SWEEP, SLOT, SLOT_NOT_ATOMIC)],
        ["under_contention_no_two_sweeps_ever_hold_the_slot_at_once"],
    ),
    "M5": (
        "no check for a name stamped 0",
        [(SWEEP, ZERO_STAMP, "")],
        ["a_name_stamped_zero_is_kept_because_its_age_is_unknown"],
    ),
    "M6": (
        "the name check never keeps",
        [(SWEEP, "        if age < threshold {", "        if false {")],
        ["a_recent_name_on_a_file_that_was_modified_long_ago_is_kept"],
    ),
    "M7": (
        "the name check always keeps",
        [(SWEEP, "        if age < threshold {", "        if true {")],
        ["old_trim_and_migration_orphans_of_any_pid_are_removed"],
    ),
    "M10": (
        "no check of the modification time",
        [(SWEEP, IDLE_FILTER, "    let _ = idle;\n")],
        ["an_old_name_on_a_file_that_was_modified_recently_is_kept"],
    ),
    "M11": (
        "the idle threshold is exclusive",
        [(SWEEP, "    if idle < threshold {", "    if idle <= threshold {")],
        ["the_idle_threshold_is_inclusive"],
    ),
    "M12": (
        "a modification time in the future counts as idle",
        [
            (
                SWEEP,
                FUTURE_MTIME,
                "        .map(|modified_nanos| {\n"
                "            elapsed_since(now_nanos, modified_nanos).unwrap_or(Duration::MAX)\n"
                "        })\n",
            )
        ],
        ["a_modification_time_in_the_future_is_kept"],
    ),
    "M13": (
        "the name threshold is exclusive",
        [(SWEEP, "        if age < threshold {", "        if age <= threshold {")],
        ["a_recent_orphan_survives_and_the_threshold_is_inclusive"],
    ),
    "M14": (
        "the thread-start failure is not reported",
        [
            (
                SWEEP,
                '            "log: could not start the orphan temp-file sweep thread"',
                '            "log: mutation"',
            )
        ],
        ["a_sweep_thread_that_cannot_start_is_a_warning_and_leaves_the_slot_free"],
    ),
    "M8": (
        "startup panics when the migration fails",
        [(WRITER, MIGRATION_WARN + "\n        );", MIGRATION_WARN + '\n        );\n        panic!("mutation");')],
        ["startup_goes_on_when_the_migration_fails_and_the_next_start_completes_it"],
    ),
    "M9": (
        "startup does not say that the migration failed",
        [(WRITER, MIGRATION_WARN, '"log: mutation"')],
        ["startup_goes_on_when_the_migration_fails_and_the_next_start_completes_it"],
    ),
    "M15": (
        "the sweep runs only on the first start",
        [
            (
                WRITER,
                "        spawn_orphan_sweep(&policy.path);",
                "        static FIRST: std::sync::Once = std::sync::Once::new();\n        FIRST.call_once(|| spawn_orphan_sweep(&policy.path));",
            )
        ],
        ["a_config_reload_sweeps_orphans_that_appeared_since_the_last_start"],
    ),
    # --- new: ownership, staging, directory handle, identity ---
    "N1": (
        "the sweep ignores a lock held by an owner",
        [
            (
                SWEEP,
                "        Err(TryLockError::WouldBlock) => return Outcome::KeptOwned,",
                "        Err(TryLockError::WouldBlock) => {}",
            )
        ],
        [
            "a_file_whose_lock_is_held_is_kept_however_old_it_looks",
            "a_sweep_whose_clock_is_far_ahead_cannot_take_the_temp_file_of_a_live_trim",
        ],
    ),
    "N2": (
        "the sweep deletes when the lock cannot be taken for another reason",
        [
            (
                SWEEP,
                "        Err(TryLockError::Error(err)) => return Outcome::Failed(err),",
                "        Err(TryLockError::Error(_)) => {}",
            )
        ],
        ["a_file_that_cannot_be_locked_is_kept_and_reported"],
    ),
    "N3": (
        "no comparison of the opened file with what the name points at",
        [
            (
                SWEEP,
                "        Ok(named) if identity(&named) == identity(&opened) => {}",
                "        Ok(_) => {}",
            )
        ],
        [
            "a_file_replaced_by_another_regular_file_before_deletion_is_kept",
            "a_file_swapped_for_a_symlink_before_deletion_is_kept_and_the_target_untouched",
        ],
    ),
    "N4": (
        "the staging directory is opened following links",
        [
            (
                SWEEP,
                "top.open_dir_nofollow(STAGING_DIR_NAME)",
                "top.open_dir(STAGING_DIR_NAME)",
            )
        ],
        ["a_staging_directory_that_is_a_link_is_refused_and_nothing_behind_it_is_deleted"],
    ),
    "N5": (
        "the producer follows a link at the staging path",
        [
            (
                GUARD,
                "    match fs::symlink_metadata(dir) {",
                "    match fs::metadata(dir) {",
            )
        ],
        ["a_staging_path_that_is_a_link_is_refused_and_nothing_is_written_through_it"],
    ),
    "N6": (
        "the producer takes no lock",
        [(GUARD, "        match try_lock_file(&holder) {", "        match Ok::<(), TryLockError>(()) {")],
        ["a_staged_temp_is_locked_while_its_guard_lives_and_free_after"],
    ),
    "N7": (
        "the lock is released before the rename on every platform",
        [(GUARD, WINDOWS_UNLOCK, "        {\n            self.lock = None;\n        }\n")],
        ["on_unix_the_advisory_lock_stays_through_the_rename"],
    ),
    "N8": (
        "the guard does not remove its file when dropped armed",
        [(GUARD, "        if self.armed {\n            let _ = fs::remove_file", "        if false {\n            let _ = fs::remove_file")],
        [
            "temp_cleanup_removes_only_uncommitted_file",
            "failed_trim_removes_its_temp_file_and_keeps_the_log",
        ],
    ),
    "N9": (
        "on Windows the lock is not released before the rename",
        [(GUARD, WINDOWS_UNLOCK, "        #[cfg(windows)]\n        {}\n")],
        ["on_windows_the_lock_is_released_before_the_rename"],
    ),
    "N10": (
        "the name reader ignores which log a name belongs to",
        [
            (
                GUARD,
                PREFIX_CHECK,
                "    let _ = active_file_name;\n"
                "    let rest = file_name.find(\".tmp.\").map(|i| &file_name[i + 1..])?;\n",
            )
        ],
        [
            "two_logs_in_one_directory_do_not_sweep_each_others_files",
            "only_the_exact_orphan_shape_is_ever_touched",
        ],
    ),
    "N11": (
        "the removal goes by path instead of through the directory handle",
        [
            (
                SWEEP,
                "    match staging.remove_file(name) {",
                "    match std::fs::remove_file(staging_path.join(name)) {",
            )
        ],
        ["a_log_directory_replaced_during_the_sweep_does_not_redirect_the_deletion"],
    ),
    "N12": (
        "the staging directory is not private",
        [(GUARD, "        builder.mode(0o700);", "        builder.mode(0o755);")],
        ["the_staging_directory_is_private_to_its_owner"],
    ),
    # --- new in the reconciliation round: the one-time warning for an unowned temp ---
    "N13": (
        "the unowned-temp warning is not once per process",
        [(GUARD, "    if reported.swap(true, Ordering::Relaxed) {", "    if reported.swap(false, Ordering::Relaxed) {")],
        ["a_temp_file_that_cannot_be_locked_is_reported_once"],
    ),
    "N14": (
        "the unowned-temp warning is never given",
        [(GUARD, "    if reported.swap(true, Ordering::Relaxed) {\n        return;\n    }\n", "    let _ = reported;\n    return;\n")],
        ["a_temp_file_that_cannot_be_locked_is_reported_once"],
    ),
    "N15": (
        "a lock error in the producer is not reported",
        [(GUARD, "            Err(TryLockError::Error(err)) => report_unowned(reported, &self.path, &err),", "            Err(TryLockError::Error(_)) => {}")],
        ["a_producer_that_cannot_lock_its_temp_file_says_so"],
    ),
    "N16": (
        "the warning for a lock error carries the wrapper, not the I/O error inside it",
        [(GUARD, "            Err(TryLockError::Error(err)) => report_unowned(reported, &self.path, &err),", "            Err(err @ TryLockError::Error(_)) => report_unowned(reported, &self.path, &err),")],
        ["a_producer_that_cannot_lock_its_temp_file_says_so"],
    ),
}


def read(path):
    return pathlib.Path(path).read_text(encoding="utf-8")


def check():
    bad = 0
    for ident, (_, edits, _) in MUTATIONS.items():
        for path, old, _ in edits:
            n = read(path).count(old)
            if n != 1:
                print(f"{ident}: pattern in {path} occurs {n} times: {old[:70]!r}")
                bad += 1
    print("every pattern occurs exactly once" if not bad else f"{bad} bad pattern(s)")
    return 1 if bad else 0


def apply(ident):
    what, edits, _ = MUTATIONS[ident]
    print(f"{ident}: {what}")
    for path, old, new in edits:
        text = read(path)
        n = text.count(old)
        if n != 1:
            print(f"ABORT: pattern in {path} occurs {n} times")
            return 4
        pathlib.Path(path).write_text(text.replace(old, new), encoding="utf-8")
    return 0


def verdict(ident, log, rc):
    what, _, expected = MUTATIONS[ident]
    text = read(log)
    failed = sorted(set(re.findall(r"^test (\S+) \.\.\. FAILED$", text, re.M)))
    compile_error = bool(re.search(r"^error(\[E\d+\])?:", text, re.M)) and not failed
    lines = [f"### {ident}: {what}", f"cargo exit code: {rc}"]
    if ident == "CONTROL":
        ok = rc == 0 and not failed
        lines.append("PASS: the unmutated tree passes" if ok else "FAIL: the control fails")
    elif compile_error:
        ok = False
        lines.append("FAIL: the mutated code does not compile (not a detection)")
    elif rc == 0:
        ok = False
        lines.append("FAIL: NOT DETECTED, every test passed on the mutated code")
    else:
        ok = bool(failed)
        lines.append(f"DETECTED by {len(failed)} test(s):")
        lines += [f"- {name}" for name in failed]
        hit = [name for name in failed if any(e in name for e in expected)]
        lines.append(
            "the expected test is among them" if hit else
            f"NOTE: none of the expected tests failed ({expected})"
        )
    out = "\n".join(lines)
    print(out)
    summary = pathlib.Path(__import__("os").environ.get("GITHUB_STEP_SUMMARY", "/dev/null"))
    with summary.open("a", encoding="utf-8") as handle:
        handle.write(out + "\n\n")
    return 0 if ok else 1


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "list":
        print(" ".join(MUTATIONS))
        return 0
    if cmd == "check":
        return check()
    if cmd == "apply" and len(argv) == 3 and argv[2] in MUTATIONS:
        return apply(argv[2])
    if cmd == "verdict" and len(argv) == 5 and argv[2] in MUTATIONS:
        return verdict(argv[2], argv[3], int(argv[4]))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
