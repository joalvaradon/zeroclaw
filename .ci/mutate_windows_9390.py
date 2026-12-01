#!/usr/bin/env python3
"""Windows-only mutations of the estop phase-1 branch, for the fork's workflow.

Each mutation neutralizes one correction in the Windows code and names the text
the negative-path script must then print. Usage:
  mutate_windows_9390.py list          print the ids, one per line
  mutate_windows_9390.py check         assert every anchor occurs exactly once
  mutate_windows_9390.py apply <id>    apply one mutation, print the expected text
"""
import sys

FILE = "crates/zeroclaw-runtime/src/rpc/local.rs"

M = [
    dict(
        id="win-sid-comparison-always-true",
        old="        Ok(server_sid == own_sid)",
        new="        let _ = (&server_sid, &own_sid);\n        Ok(true)",
        expect="THE ENDPOINT RECEIVED THE CREDENTIAL",
    ),
    dict(
        id="win-trust-check-removed",
        old="    if verify_server {\n        match trusted(&stream) {",
        new="    if false && verify_server {\n        match trusted(&stream) {",
        expect="THE ENDPOINT RECEIVED THE CREDENTIAL",
    ),
    dict(
        id="win-impersonation-level-allowed",
        old="            .security_qos_flags(0x0010_0000 | 0x0001_0000)\n            .open(name.as_ref())",
        new="            .security_qos_flags(0x0010_0000 | 0x0002_0000)\n            .open(name.as_ref())",
        expect="the client did not limit the server to identification",
    ),
]


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "list":
        print("\n".join(m["id"] for m in M))
        return 0
    text = open(FILE, encoding="utf-8", newline="").read()
    if cmd == "check":
        bad = [m["id"] for m in M if text.count(m["old"]) != 1]
        print("anchors ok" if not bad else f"bad anchors: {bad}")
        return 1 if bad else 0
    if cmd == "apply" and len(sys.argv) == 3:
        m = next(x for x in M if x["id"] == sys.argv[2])
        assert text.count(m["old"]) == 1, f"anchor of {m['id']} is not unique"
        open(FILE, "w", encoding="utf-8", newline="").write(text.replace(m["old"], m["new"], 1))
        print(m["expect"])
        return 0
    print(__doc__)
    return 2


sys.exit(main())
