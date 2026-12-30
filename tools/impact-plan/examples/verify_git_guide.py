#!/usr/bin/env python3
"""Check the exact documented POSIX shell example with a synthetic Git repo.

Requires git and sh. Creates only a disposable local repository with fictional
files and commits; no remotes, real project files, or external accounts.
"""
import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path, help="trusted built impact-plan binary")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    here = Path(__file__).resolve().parent
    guide = (here.parent / "GUIDE.md").read_text(encoding="utf-8")
    match = re.search(r"```sh\n(#!/bin/sh[\s\S]+?)\n```", guide)
    require(match is not None, "documented POSIX example not found")
    script = match.group(1)
    syntax = subprocess.run(["sh", "-n"], input=script.encode(), capture_output=True)
    require(syntax.returncode == 0, "documented script has a shell syntax error")

    with tempfile.TemporaryDirectory(prefix="impact-guide-test-") as temp:
        root = Path(temp)
        repo = root / "repo"
        repo.mkdir()
        scratch = root / "tmp"
        scratch.mkdir()
        # Never carry through GIT_DIR, GIT_WORK_TREE, global config injection,
        # external diff helpers, or other Git-specific caller environment.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.pop("TRUSTED_GRAPH_REVIEW", None)
        env.update(
            TMPDIR=str(scratch),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_SYSTEM=os.devnull,
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_AUTHOR_NAME="Synthetic Guide Test",
            GIT_AUTHOR_EMAIL="synthetic@example.invalid",
            GIT_COMMITTER_NAME="Synthetic Guide Test",
            GIT_COMMITTER_EMAIL="synthetic@example.invalid",
            GIT_TERMINAL_PROMPT="0",
            IMPACT_PLAN=str(binary),
        )

        def git(*argv, input=None):
            return subprocess.run(
                ["git", "-C", str(repo), *argv],
                env=env, input=input, capture_output=True, check=True, timeout=15,
            ).stdout.decode().strip()

        def put(name, body):
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")

        def commit(label):
            git("add", "--", ".")
            git("commit", "--no-gpg-sign", "-m", label)
            return git("rev-parse", "HEAD")

        def run_case(label, base, head, review, apps=None, reasons=None, records=None):
            case_env = {**env, "BASE_REV": base, "HEAD_REV": head}
            if review:
                case_env["TRUSTED_GRAPH_REVIEW"] = "stable"
            result = subprocess.run(
                ["sh", "-c", script], cwd=repo, env=case_env,
                capture_output=True, timeout=15,
            )
            if apps is None:
                require(
                    result.returncode != 0 and not result.stdout,
                    f"{label}: an invalid comparison did not fail closed",
                )
                print(f"PASS {label}: failed closed, exit {result.returncode}")
            else:
                require(result.returncode == 0, f"{label}: script failed")
                out = json.loads(result.stdout)
                require(
                    out["selected_apps"] == apps and out["fallback_reasons"] == reasons
                    and out["change_records"] == records and out["executed"] is False,
                    f"{label}: invalid plan",
                )
                print(f"PASS {label}: apps={apps}, fallback={reasons}, records={records}")

        config = (here / "impact-config.json").read_text(encoding="utf-8")
        all_apps = ["habit-flutter", "puzzle-godot", "tasks-expo"]
        git("init", "--template=", "--initial-branch=main")
        put("README.txt", "synthetic only\n")
        missing = commit("no configuration yet")
        put("ci/impact-config.json", config)
        put("shared/design-tokens/colors.json", '{"color":"red"}\n')
        base = commit("trusted base")

        git("switch", "-c", "feature")
        put("shared/design-tokens/colors.json", '{"color":"blue"}\n')
        feature = commit("shared token update")
        run_case("trusted stable graph", base, feature, True, ["habit-flutter", "tasks-expo"], [], 1)
        run_case("default incomplete", base, feature, False, all_apps, ["incomplete_diff"], 1)
        run_case("empty complete comparison", base, base, True, [], [], 0)
        run_case("nonexact HEAD name", base, "HEAD", True)
        run_case("missing trusted configuration", missing, feature, True)

        untrusted = json.loads(config)
        untrusted["apps"] = [untrusted["apps"][0]]
        put("ci/impact-config.json", json.dumps(untrusted))
        changed = commit("untrusted config narrows inventory")
        run_case("PR-modified config ignored", base, changed, True,
                 all_apps, ["global_path", "incomplete_diff"], 2)

        git("switch", "main")
        put("ci/impact-config.json", config + "\n")
        advanced = commit("reviewed base changes config")
        run_case("base-advanced policy guard", advanced, feature, True, all_apps, ["incomplete_diff"], 1)

        tree = git("rev-parse", base + "^{tree}")
        merge1 = git("commit-tree", tree, "-p", advanced, "-p", feature, input=b"Synthetic merge one\n")
        merge2 = git("commit-tree", tree, "-p", feature, "-p", advanced, input=b"Synthetic merge two\n")
        require(len(git("merge-base", "--all", merge1, merge2).splitlines()) == 2,
                "crisscross fixture did not create two merge bases")
        run_case("ambiguous merge bases", merge1, merge2, True)
        run_case("missing head object", base, "0" * len(base), True)

        # Mark only this disposable fixture as shallow; no clone or remote needed.
        (repo / ".git/shallow").write_text(advanced + "\n", encoding="ascii")
        require(git("rev-parse", "--is-shallow-repository") == "true", "shallow fixture inactive")
        run_case("shallow checkout", advanced, advanced, True)
        require(not list(scratch.iterdir()), "documented script leaked generated temp files")

    print("10/10 actual Git guide-script scenarios passed (synthetic only, no remotes)")


if __name__ == "__main__":
    main()
