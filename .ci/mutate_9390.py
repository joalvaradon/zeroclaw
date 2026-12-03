#!/usr/bin/env python3
"""Mutations of the estop phase-1 branch, for the verification workflow only.

Each mutation neutralizes one correction by replacing one exact text, and names
the test that must then fail. Usage:
  mutate_9390.py list                 print the mutation ids as JSON (matrix)
  mutate_9390.py check                assert every anchor occurs exactly once
  mutate_9390.py apply <id>           apply one mutation in the working tree
"""
import json
import sys

RT = "crates/zeroclaw-runtime/src"
LIB = "cargo test --locked -p zeroclaw-runtime --lib -- --test-threads=1"
COMPONENT = "cargo test --locked --test component"

M = []


def mutation(mid, file, old, new, cmd, expect):
    M.append(dict(id=mid, file=file, old=old, new=new, cmd=cmd, expect=expect))


mutation(
    "cron-agent-attempt-not-asked",
    f"{RT}/cron/scheduler.rs",
    "        if let Err(denied) = stop_refusal(job) {\n            return JobRun::Stopped(if attempt == 0 {",
    "        if let Err(denied) = Ok::<(), zeroclaw_api::dispatch_gate::DispatchDenied>(()) {\n            return JobRun::Stopped(if attempt == 0 {",
    f"{LIB} cron::scheduler",
    "an_agent_attempt_the_stop_refuses_is_a_deferral_not_a_run",
)
mutation(
    "cron-deferral-persisted-as-a-run",
    f"{RT}/cron/scheduler.rs",
    "        JobRun::Stopped(_) => {\n            defer_job(&effective_config, job);\n            return None;\n        }",
    "        JobRun::Stopped(refusal) => (false, refusal),",
    f"{LIB} cron::scheduler",
    "a_stop_engaged_before_the_first_attempt_defers_the_job_quietly",
)
mutation(
    "cron-refused-retry-recorded-as-a-run",
    f"{RT}/cron/scheduler.rs",
    "            return JobRun::Stopped(if attempt == 0 {\n                denied.to_string()\n            } else {\n                format!(\"{last_output}\\nretry not attempted: {denied}\")\n            });",
    "            return if attempt == 0 {\n                JobRun::Stopped(denied.to_string())\n            } else {\n                JobRun::Finished(false, format!(\"{last_output}\\nretry not attempted: {denied}\"))\n            };",
    f"{LIB} cron::scheduler",
    "a_retry_the_stop_refuses_is_a_deferral_that_keeps_the_failed_output",
)
mutation(
    "cron-public-agent-entry-not-gated",
    f"{RT}/cron/scheduler.rs",
    "    if let Err(denied) = stop_refusal(job) {\n        return (false, denied.to_string());\n    }\n",
    "",
    f"{LIB} cron::scheduler",
    "run_agent_job_with_capabilities_is_refused_by_the_stop",
)
mutation(
    "cron-selection-ignores-the-stop",
    f"{RT}/cron/scheduler.rs",
    "    due_jobs_where(config, now, |job| stop_refusal(job).is_ok())",
    "    due_jobs_where(config, now, |_| true)",
    f"{LIB} cron::scheduler",
    "a_job_the_stop_refuses_does_not_hold_a_max_tasks_slot",
)
mutation(
    "sop-marker-written-before-the-gate",
    f"{RT}/sop/capability/registry.rs",
    "        zeroclaw_api::dispatch_gate::check_work(&format!(\"SOP capability '{id}'\"))?;\n        on_admitted()?;",
    "        on_admitted()?;\n        zeroclaw_api::dispatch_gate::check_work(&format!(\"SOP capability '{id}'\"))?;",
    f"{LIB} forge_comment execute_step_admitted admission_callback",
    "forge_comment_refused_by_the_stop_leaves_no_attempt_marker",
)
mutation(
    "sop-admission-callback-skipped",
    f"{RT}/sop/capability/registry.rs",
    "        on_admitted()?;\n        let result = capability.execute(ctx, input)?;",
    "        let _ = on_admitted;\n        let result = capability.execute(ctx, input)?;",
    f"{LIB} forge_comment execute_step_admitted admission_callback",
    "a_refused_admission_callback_stops_the_capability_before_it_runs",
)
mutation(
    "estop-salvage-disabled",
    f"{RT}/security/estop.rs",
    "                    state.revision = salvage_revision(&String::from_utf8_lossy(&raw));",
    "                    state.revision = 0;",
    f"{LIB} security::estop",
    "an_unparsable_state_file_keeps_its_revision_when_it_names_one",
)
mutation(
    "estop-recovery-does-not-advance-the-revision",
    f"{RT}/security/estop.rs",
    "        // Never reuse a revision that an earlier process may have handed out.\n        state.revision = state.revision.saturating_add(1);",
    "        // (mutation) the recovery revision is not advanced",
    f"{LIB} security::estop",
    "revision_is_monotonic_and_survives_restart",
)
mutation(
    "estop-startup-rewrites-the-state-file",
    f"{RT}/security/estop.rs",
    "        if fail_closed && let Err(error) = persist(&state_path, &state) {",
    "        if let Err(error) = persist(&state_path, &state) {",
    f"{LIB} security::estop",
    "restarts_that_change_nothing_hand_out_the_same_number_for_the_same_contents",
)
mutation(
    "cli-token-sent-with-the-first-handshake",
    f"{RT}/rpc/local.rs",
    "    let mut stream = match connect_initialized(path, None, otp_present, trusted).await {",
    "    let mut stream = match connect_initialized(path, credential.clone().as_ref(), true, trusted).await {",
    f"{LIB} rpc::local",
    "the_token_is_not_sent_when_the_first_handshake_is_admitted",
)
mutation(
    "cli-trust-check-removed",
    f"{RT}/rpc/local.rs",
    "    if verify_server {\n        match trusted(&stream) {",
    "    if false && verify_server {\n        match trusted(&stream) {",
    f"{LIB} rpc::local",
    "a_server_that_is_not_this_users_never_receives_the_token",
)
mutation(
    "cli-unidentified-server-trusted",
    f"{RT}/rpc/local.rs",
    "            Err(source) => {\n                return Err(LocalRpcCallError::ServerNotIdentified {\n                    path: path.to_path_buf(),\n                    source,\n                });\n            }",
    "            Err(_) => {}",
    f"{LIB} rpc::local",
    "a_server_that_cannot_be_identified_never_receives_the_token",
)
mutation(
    "cli-unidentified-reported-as-untrusted",
    f"{RT}/rpc/local.rs",
    "                return Err(LocalRpcCallError::ServerNotIdentified {\n                    path: path.to_path_buf(),\n                    source,\n                });",
    "                let _ = source;\n                return Err(LocalRpcCallError::UntrustedServer {\n                    path: path.to_path_buf(),\n                });",
    f"{LIB} rpc::local",
    "a_server_that_cannot_be_identified_never_receives_the_token",
)
mutation(
    "cli-otp-not-held-to-the-trust-check",
    f"{RT}/rpc/local.rs",
    "    let otp_present = params.get(\"otp\").is_some_and(|code| !code.is_null());",
    "    let otp_present = false;",
    f"{LIB} rpc::local",
    "an_otp_is_not_sent_to_a_server_that_is_not_this_users",
)
mutation(
    "daemon-dispatch-ignores-the-stop",
    f"{RT}/cron/scheduler.rs",
    "fn stop_refusal(job: &CronJob) -> Result<(), zeroclaw_api::dispatch_gate::DispatchDenied> {\n    match job.job_type {",
    "fn stop_refusal(job: &CronJob) -> Result<(), zeroclaw_api::dispatch_gate::DispatchDenied> {\n    if true {\n        return Ok(());\n    }\n    match job.job_type {",
    f"{COMPONENT} estop_daemon",
    "a_stop_the_cli_acknowledged_governs_the_daemons_own_dispatch_and_survives_restart",
)


mutation(
    "estop-engage-stays-not-durable-after-a-later-write",
    f"{RT}/security/estop.rs",
    "        let outcome = persist(&self.state_path, &next);\n        let mut inner = self.inner.write();\n        match outcome {\n            Ok(()) => {\n                inner.durable = true;",
    "        let outcome = persist(&self.state_path, &next);\n        let mut inner = self.inner.write();\n        match outcome {\n            Ok(()) => {\n                inner.durable = false;",
    f"{LIB} security::estop",
    "a_write_that_failed_is_covered_by_the_next_one_that_succeeds",
)
mutation(
    "estop-fail-closed-replacement-not-written",
    f"{RT}/security/estop.rs",
    "        if fail_closed && let Err(error) = persist(&state_path, &state) {",
    "        if false && fail_closed && let Err(error) = persist(&state_path, &state) {",
    f"{LIB} security::estop",
    "a_start_that_replaces_an_unparsable_file_is_followed_by_a_higher_number",
)
mutation(
    "estop-unreadable-file-continues-a-number",
    f"{RT}/security/estop.rs",
    "                fail_closed = true;\n                EstopState::fail_closed()\n",
    "                fail_closed = true;\n                let mut state = EstopState::fail_closed();\n                state.revision = 7;\n                state\n",
    f"{LIB} security::estop",
    "unreadable_state_path_fails_closed_not_open",
)
mutation(
    "estop-failed-resume-publishes-a-revision",
    f"{RT}/security/estop.rs",
    "            Err(error) => {\n                return Err(self.resume_not_saved(&error));\n            }",
    "            Err(error) => {\n                self.inner.write().state.revision = next.revision;\n                return Err(self.resume_not_saved(&error));\n            }",
    f"{LIB} security::estop",
    "failed_resume_persist_leaves_the_stop_in_place",
)
mutation(
    "estop-saturated-revision-wraps-on-resume",
    f"{RT}/security/estop.rs",
    "        next.revision = next.revision.saturating_add(1);\n        next.normalize();\n\n        // Persist before publishing",
    "        next.revision = next.revision.wrapping_add(1);\n        next.normalize();\n\n        // Persist before publishing",
    f"{LIB} security::estop",
    "a_saturated_revision_is_shared_by_the_states_after_it",
)
mutation(
    "estop-engage-directory-sync-failure-ignored",
    f"{RT}/security/estop.rs",
    "        Some(sync_error) => Err(anyhow::Error::msg(sync_error)),",
    "        Some(_) => Ok(()),",
    f"{LIB} security::estop",
    "an_engage_whose_directory_sync_fails_is_applied_and_reported_not_durable",
)


mutation(
    "rpc-estop-write-error-shown-to-everyone",
    f"{RT}/rpc/dispatch.rs",
    '            snapshot.persist_error.as_ref().map(|_| String::new())',
    '            snapshot.persist_error.clone()',
    f"{LIB} the_estop_snapshot_on_the_wire",
    "the_estop_snapshot_on_the_wire_carries_the_revision_and_whether_it_is_durable",
)
mutation(
    "rpc-estop-snapshot-always-durable",
    f"{RT}/rpc/dispatch.rs",
    '            "durable": snapshot.durable,\n            "persist_error": persist_error,',
    '            "durable": true,\n            "persist_error": persist_error,',
    f"{LIB} the_estop_snapshot_on_the_wire",
    "the_estop_snapshot_on_the_wire_carries_the_revision_and_whether_it_is_durable",
)
mutation(
    "cli-ignores-a-stop-that-was-not-saved",
    "src/main.rs",
    '    let durable = result["durable"].as_bool().unwrap_or(false);',
    '    let durable = true;',
    f"{COMPONENT} an_engage_the_daemon_could_not_save",
    "an_engage_the_daemon_could_not_save_is_live_and_acknowledged_as_not_durable",
)
mutation(
    "cli-skills-test-not-refused",
    "src/main.rs",
    '            SkillCommands::Test { .. } => Some("skills test"),',
    '            SkillCommands::Test { .. } => None,',
    "cargo test --locked --bin zeroclaw commands_that_run_tools_outside_the_daemon",
    "commands_that_run_tools_outside_the_daemon_are_the_ones_estop_refuses",
)
mutation(
    "estop-tool-name-accepts-a-colon",
    f"{RT}/security/estop.rs",
    "        .all(|ch| ch.is_ascii_alphanumeric() || ch == '_' || ch == '-')",
    "        .all(|ch| ch.is_ascii_alphanumeric() || ch == '_' || ch == '-' || ch == ':')",
    f"{LIB} security::estop",
    "a_tool_whose_name_has_other_characters_cannot_be_frozen_by_name",
)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "list":
        print(json.dumps([m["id"] for m in M]))
        return 0
    if cmd == "check":
        bad = 0
        for m in M:
            text = open(m["file"], encoding="utf-8", newline="").read()
            n = text.count(m["old"])
            if n != 1:
                print(f"{m['id']}: anchor occurs {n} times in {m['file']}")
                bad += 1
        print("anchors ok" if not bad else f"{bad} bad anchors")
        return 1 if bad else 0
    if cmd == "apply" and len(sys.argv) == 3:
        m = next(x for x in M if x["id"] == sys.argv[2])
        text = open(m["file"], encoding="utf-8", newline="").read()
        assert text.count(m["old"]) == 1, f"anchor of {m['id']} is not unique"
        open(m["file"], "w", encoding="utf-8", newline="").write(text.replace(m["old"], m["new"], 1))
        print(json.dumps({"cmd": m["cmd"], "expect": m["expect"]}))
        return 0
    print(__doc__)
    return 2


sys.exit(main())
