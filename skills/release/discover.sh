#!/usr/bin/env bash
# Phase 1 Discovery script for the /release skill.
# Gathers all discovery information from the current repo in one invocation.
# With --checked, gate one publishing command instead of gathering data.
set -euo pipefail

# Discovery scans without --action: a hit is reported, never approved, so it
# stops before commit subjects can be shown. A published command (--checked)
# scans again on the final checkout with the action it is about to take: a hit
# then asks the owner's fingerprint on a pad (Jevons step-up) and passes only
# on that approval of this commit. Run it before the push, in the checkout of
# the commit to publish, and push that commit; never from a pre-push hook.
if [[ ${1:-} != --checked ]]; then
    "$HOME/.local/bin/confidential-check" >&2
else
    shift
    if [[ $# -eq 0 ]]; then
        echo "release: --checked requires a command" >&2
        exit 2
    fi
    action=push
    if [[ $(basename -- "$1") == gh ]]; then
        for word in "$@"; do
            if [[ $word == release ]]; then
                action=release
            fi
        done
    else
        for word in "$@"; do
            if [[ $word == tag ]]; then
                action=tag
                break
            fi
        done
    fi
    "$HOME/.local/bin/confidential-check" --action "$action" >&2
    if ! git diff --quiet HEAD --; then
        echo "release: cannot publish with unverified tracked changes" >&2
        exit 1
    fi
    exec "$@"
fi

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

has_cmd() { command -v "$1" &>/dev/null; }

# Try to get repo owner/name from git remote, fall back to directory name.
repo_name() {
    local url
    url=$(git remote get-url origin 2>/dev/null) || { basename "$(pwd)"; return; }
    # Strip .git suffix, then extract owner/repo from any URL format.
    url="${url%.git}"
    if [[ "$url" == *github.com* ]]; then
        echo "$url" | sed -E 's|.*github\.com[:/]||'
    else
        basename "$url"
    fi
}

# Detect licence type from a licence file by scanning first ~30 lines.
detect_licence() {
    local f="$1"
    [[ -f "$f" ]] || { echo "unknown"; return; }
    local head
    head=$(head -40 "$f" 2>/dev/null) || { echo "unknown"; return; }
    # An explicit SPDX-License-Identifier tag is unambiguous and takes
    # precedence over prose-scanning — the latter misfires when a file
    # *cites* another project's licence (e.g. doctest.h naming Catch2's
    # Boost licence) or when the licence file lacks a canonical title.
    local spdx
    spdx=$(echo "$head" | sed -nE 's@.*SPDX-License-Identifier:[[:space:]]*([A-Za-z0-9.+-]+).*@\1@p' | head -1)
    if [[ -n "$spdx" ]]; then
        echo "$spdx"
        return
    fi
    # "Apache License" and "Version 2.0" sit on separate lines in the canonical
    # text, so match either phrase on its own line (grep is line-oriented).
    if echo "$head" | grep -qi "Apache License\|Apache-2\.0"; then
        echo "Apache-2.0"
    elif echo "$head" | grep -qi "Boost Software License\|BSL-1\.0"; then
        echo "BSL-1.0"
    elif echo "$head" | grep -qi "MIT License\|Permission is hereby granted.*MIT"; then
        echo "MIT"
    elif echo "$head" | grep -qi "BSD 3-Clause\|Redistribution and use.*three conditions\|3-Clause"; then
        echo "BSD-3-Clause"
    elif echo "$head" | grep -qi "BSD 2-Clause\|Simplified BSD\|2-Clause"; then
        echo "BSD-2-Clause"
    elif echo "$head" | grep -qi "ISC License\|ISC"; then
        echo "ISC"
    elif echo "$head" | grep -qi "GNU General Public License\|GPL"; then
        if echo "$head" | grep -qi "Version 3\|GPLv3\|GPL-3"; then
            echo "GPL-3.0"
        elif echo "$head" | grep -qi "Version 2\|GPLv2\|GPL-2"; then
            echo "GPL-2.0"
        else
            echo "GPL"
        fi
    elif echo "$head" | grep -qi "GNU Lesser General Public\|LGPL"; then
        echo "LGPL"
    elif echo "$head" | grep -qi "Mozilla Public License\|MPL"; then
        echo "MPL-2.0"
    elif echo "$head" | grep -qi "Unlicense\|unlicense"; then
        echo "Unlicense"
    elif echo "$head" | grep -qi "Creative Commons\|CC0\|CC-BY"; then
        echo "CC"
    elif echo "$head" | grep -qi "Public Domain\|public domain"; then
        echo "Public-Domain"
    elif echo "$head" | grep -qi "zlib\|zlib/libpng"; then
        echo "Zlib"
    else
        echo "unknown"
    fi
}

# ---------------------------------------------------------------------------
# 1. Repo
# ---------------------------------------------------------------------------
echo "# repo"
repo_name

# ---------------------------------------------------------------------------
# 1a. Release freeze (project-level kill switch)
# ---------------------------------------------------------------------------
# A `release_freeze: "<reason>"` directive in CLAUDE.md halts /release
# in Phase A unconditionally. Mirrors the `homebrew_tap: disabled`
# pattern but blocks the whole release rather than the tap step. Use
# for ports/rewrites/migration phases where shipping the existing
# product is explicitly off the table.
#
# Format: a single line in CLAUDE.md matching
#   release_freeze: "<reason>"     (double-quoted)
#   release_freeze: '<reason>'     (single-quoted)
#   release_freeze: <reason>       (bare value, runs to end of line)
#
# We emit the bare reason (without quotes) so the skill can quote it
# in messages without double-quoting artefacts.
echo "# release_freeze"
freeze_reason=""
if [[ -f CLAUDE.md ]]; then
    freeze_reason=$(sed -n -E 's/^[[:space:]]*release_freeze:[[:space:]]*"(.*)"[[:space:]]*$/\1/p; s/^[[:space:]]*release_freeze:[[:space:]]*'\''(.*)'\''[[:space:]]*$/\1/p; s/^[[:space:]]*release_freeze:[[:space:]]*([^"'\''].*)$/\1/p' CLAUDE.md 2>/dev/null | head -1)
fi
if [[ -n "$freeze_reason" ]]; then
    echo "$freeze_reason"
else
    echo "(none)"
fi

# ---------------------------------------------------------------------------
# 1a2. Shipping path — gated-push (default) vs pr-fallback (exclude set)
# ---------------------------------------------------------------------------
# Owner-solo repos ship by local gate + push to default. PR is the
# exception: shared orgs, forks, and the Homebrew tap (action-written).
# Override: AGENTS.md / CLAUDE.md `release_shipping: pr` forces pr-fallback;
# `release_shipping: gated-push` forces gated-push.
#
# Below that, the repo's `## Gates` block may declare the posture with the
# same key `/push` reads in its step 1a: `- pr-workflow: skip` under
# `override:`. It is the only declaration site for shipping posture; it
# ranks under an explicit `release_shipping:` and over the owner/exclude-set
# heuristic. A fork or a `*/homebrew-tap` repo stays pr-fallback regardless,
# because the owner does not own the upstream.
echo "# shipping_path"
_ship_override=""
_gates_pr_skip=""
for _f in AGENTS.md CLAUDE.md; do
    if [[ -f "$_f" ]]; then
        _ship_override=$(sed -nE 's/^[[:space:]]*release_shipping:[[:space:]]*"?([a-z-]+)"?.*/\1/p' "$_f" | head -1)
        [[ -n "$_ship_override" ]] && break
    fi
done
for _f in AGENTS.md CLAUDE.md; do
    if [[ -f "$_f" ]] && grep -qE '^[[:space:]]*-?[[:space:]]*pr-workflow:[[:space:]]*"?skip"?[[:space:]]*$' "$_f"; then
        _gates_pr_skip=yes
        break
    fi
done
if [[ "$_ship_override" == "pr" || "$_ship_override" == "pr-fallback" ]]; then
    echo "pr-fallback"
elif [[ "$_ship_override" == "gated-push" ]]; then
    echo "gated-push"
else
    _repo=$(repo_name)
    _owner="${_repo%%/*}"
    case "$_owner" in
        Health-Management-Systems|minicadesmobile|arr-ai)
            # Shared org: PR by default, unless the repo declares otherwise.
            if [[ -n "$_gates_pr_skip" ]]; then
                echo "gated-push"
            else
                echo "pr-fallback"
            fi
            ;;
        *)
            if [[ "$_repo" == */homebrew-tap ]]; then
                echo "pr-fallback"
            elif has_cmd gh && [[ "$_repo" == */* ]]; then
                _fork=$(gh api "repos/$_repo" --jq '.fork' 2>/dev/null || echo false)
                if [[ "$_fork" == "true" ]]; then
                    echo "pr-fallback"
                else
                    echo "gated-push"
                fi
            else
                echo "gated-push"
            fi
            ;;
    esac
fi
unset _ship_override _gates_pr_skip _repo _owner _fork _f

# ---------------------------------------------------------------------------
# 1b. Release ref — the branch the release is cut FROM
# ---------------------------------------------------------------------------
# A release always ships the repo's DEFAULT branch, which may not be the
# branch currently checked out. Diffing the tag delta against HEAD is
# misleading when the working tree sits on a feature branch (e.g. a
# long-lived design branch 40 commits ahead of master): discover.sh would
# report the feature branch's commits as "since the last tag" when the
# default branch may have nothing new to release. Resolve the default
# branch and a concrete ref to diff the release deltas against,
# independent of HEAD.
default_branch=""
if has_cmd gh; then
    default_branch=$(gh repo view --json defaultBranchRef -q '.defaultBranchRef.name' 2>/dev/null) || default_branch=""
fi
# Fall back to the global convention (master) when gh can't tell us.
[[ -n "$default_branch" ]] || default_branch="master"

# Freshen the default branch and tags so the deltas below are accurate
# regardless of how stale the checked-out branch is. Best-effort: offline
# or non-GitHub repos fall back to whatever local refs exist.
git fetch --quiet origin "$default_branch" --tags 2>/dev/null || true

# Most authoritative available ref for the default branch. When the local
# default branch is strictly ahead of origin (gated-push: release commits
# land locally and are pushed in Phase C), the local branch is what will
# ship — diffing against origin would report no commits since the tag.
if git rev-parse --verify --quiet "origin/$default_branch" >/dev/null 2>&1 &&
    git rev-parse --verify --quiet "refs/heads/$default_branch" >/dev/null 2>&1 &&
    [[ "$(git rev-parse "refs/heads/$default_branch")" != "$(git rev-parse "origin/$default_branch")" ]] &&
    git merge-base --is-ancestor "origin/$default_branch" "refs/heads/$default_branch" 2>/dev/null; then
    release_ref="$default_branch"
elif git rev-parse --verify --quiet "origin/$default_branch" >/dev/null 2>&1; then
    release_ref="origin/$default_branch"
elif git rev-parse --verify --quiet "$default_branch" >/dev/null 2>&1; then
    release_ref="$default_branch"
else
    release_ref="HEAD"
fi
current_branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")

echo "# default_branch"
echo "$default_branch"

echo "# release_ref"
if [[ -n "$current_branch" && "$current_branch" != "$default_branch" && "$release_ref" != "HEAD" ]]; then
    echo "$release_ref  (NOTE: HEAD is on '$current_branch', not the default branch '$default_branch' — # commits_since_last_tag below is computed against $release_ref, NOT your checkout)"
else
    echo "$release_ref"
fi

# ---------------------------------------------------------------------------
# 2. Tags
# ---------------------------------------------------------------------------
echo "# tags"
all_tags=$(git tag --sort=-v:refname 2>/dev/null || true)
if [[ -n "$all_tags" ]]; then
    echo "$all_tags"
else
    echo "(no tags)"
fi

# ---------------------------------------------------------------------------
# 2a. Latest semver tag
# ---------------------------------------------------------------------------
echo "# latest_tag"
latest_tag=$(echo "$all_tags" | grep -E '^v?[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)
if [[ -n "$latest_tag" ]]; then
    echo "$latest_tag"
else
    echo "(none)"
fi

# ---------------------------------------------------------------------------
# 2b. Commits since last tag (or all commits if no tags)
# ---------------------------------------------------------------------------
echo "# commits_since_last_tag"
# Diffed against the default-branch release ref (section 1b), NOT HEAD, so a
# feature-branch checkout doesn't misreport its own commits as releasable.
if [[ -n "$latest_tag" ]]; then
    git log --oneline "$latest_tag..$release_ref" 2>/dev/null || echo "(git log failed)"
else
    git log --oneline "$release_ref" 2>/dev/null | head -50 || echo "(no commits)"
fi

# ---------------------------------------------------------------------------
# 2c. Version era (pre-1.0 vs post-1.0) — routes Phase 1.5 vs 1.6
# ---------------------------------------------------------------------------
echo "# version_era"
if [[ -z "$latest_tag" ]]; then
    echo "pre-1.0"
else
    major=$(echo "${latest_tag#v}" | cut -d. -f1)
    if [[ "$major" =~ ^[0-9]+$ ]] && (( major >= 1 )); then
        echo "post-1.0"
    else
        echo "pre-1.0"
    fi
fi

# ---------------------------------------------------------------------------
# 3. Releases (requires gh)
# ---------------------------------------------------------------------------
echo "# releases"
if has_cmd gh; then
    gh release list --limit 20 2>/dev/null || echo "(no releases or gh auth issue)"
else
    echo "(gh not installed)"
fi

# ---------------------------------------------------------------------------
# 3a. Default-branch CI status (requires gh)
# ---------------------------------------------------------------------------
# A red default-branch run means the next merge will inherit the same
# failures unless the release-prep PR happens to fix them. Surface this
# early so the skill can decide whether to pause and triage. The PR
# created later in Phase 5 will hit the same gates the default-branch
# run is hitting now, so a red signal here is a near-certain
# pre-release block.
#
# We probe only the *latest completed* run on the default branch (push
# event), not in-progress runs — an in-progress run tells us nothing
# until it finishes. The conclusion field is one of: success, failure,
# cancelled, skipped, action_required, neutral, timed_out.
echo "# default_branch_ci_status"
if has_cmd gh; then
    default_branch=$(gh repo view --json defaultBranchRef -q '.defaultBranchRef.name' 2>/dev/null) || default_branch=""
    if [[ -z "$default_branch" ]]; then
        echo "(unknown — gh repo view failed)"
    else
        # Take the latest completed push run on the default branch.
        ci_line=$(gh run list \
                    --branch "$default_branch" \
                    --event push \
                    --status completed \
                    --limit 1 \
                    --json databaseId,conclusion,workflowName,createdAt,url \
                    --jq '.[0] | "\(.conclusion)\t\(.workflowName)\t\(.databaseId)\t\(.url)"' \
                  2>/dev/null) || ci_line=""
        if [[ -z "$ci_line" ]]; then
            echo "(no completed CI runs on $default_branch)"
        else
            echo "$ci_line"
        fi
    fi
else
    echo "(gh not installed)"
fi

# ---------------------------------------------------------------------------
# 4. Description (requires gh) — reports "null" if unset, else the description
# ---------------------------------------------------------------------------
echo "# description"
if has_cmd gh; then
    desc=$(gh repo view --json description -q '.description' 2>/dev/null) || desc=""
    if [[ -z "$desc" || "$desc" == "null" ]]; then
        echo "null"
    else
        echo "$desc"
    fi
else
    echo "(gh not installed)"
fi

# ---------------------------------------------------------------------------
# 5. Build system
# ---------------------------------------------------------------------------
echo "# build_system"
for f in Makefile makefile GNUmakefile cvfile mkfile CMakeLists.txt Cargo.toml go.mod meson.build build.gradle build.gradle.kts pom.xml package.json pyproject.toml setup.py SConstruct Justfile Taskfile.yml; do
    [[ -f "$f" ]] && echo "$f"
done

# ---------------------------------------------------------------------------
# 6. Dist target
# ---------------------------------------------------------------------------
echo "# dist_target"
found_dist=false
for f in cvfile mkfile; do
    if [[ -f "$f" ]] && grep -qE '^dist[[:space:]]*:' "$f" 2>/dev/null; then
        echo "$f: dist target found"
        found_dist=true
        break
    fi
done
if [[ -f Makefile ]]; then
    if grep -qE '^dist[[:space:]]*:' Makefile 2>/dev/null; then
        echo "Makefile: dist target found"
        found_dist=true
    fi
fi
if [[ -f GNUmakefile ]]; then
    if grep -qE '^dist[[:space:]]*:' GNUmakefile 2>/dev/null; then
        echo "GNUmakefile: dist target found"
        found_dist=true
    fi
fi
if [[ "$found_dist" == false ]]; then
    echo "(no dist target found)"
fi

# ---------------------------------------------------------------------------
# 7. Project type heuristic
# ---------------------------------------------------------------------------
echo "# project_type"
is_binary=false
# Go: distinguish three cases.
#   (a) cmd/<repo-name>/main.go — the project's primary deliverable is the
#       binary that shares its name with the repo. A non-main root package
#       can coexist (e.g. doit's doit.go is a go:embed scaffold so the
#       binary can ship its own agents-guide.md), but does not override the
#       binary classification.
#   (b) Root main.go declaring package main — single-file binary at the
#       module root.
#   (c) Otherwise: if a non-main root package exists, classify as library
#       (the importable surface consumers depend on). cmd/<other>/main.go
#       under (c) is treated as ancillary diagnostic tooling
#       (e.g. claudia's cmd/probe-ready), not the primary deliverable.
if [[ -f go.mod ]]; then
    # Derive the repo name from go.mod's module line (last path segment).
    module_path=$(grep -E '^module[[:space:]]+' go.mod 2>/dev/null | head -1 | awk '{print $2}')
    repo_name=${module_path##*/}

    has_repo_named_cmd=false
    if [[ -n "$repo_name" && -f "cmd/$repo_name/main.go" ]]; then
        if grep -qE '^package[[:space:]]+main\b' "cmd/$repo_name/main.go" 2>/dev/null; then
            has_repo_named_cmd=true
        fi
    fi

    has_root_main=false
    if [[ -f main.go ]] && grep -qE '^package[[:space:]]+main\b' main.go 2>/dev/null; then
        has_root_main=true
    fi

    root_has_library=false
    shopt -s nullglob
    for f in *.go; do
        [[ "$f" == *_test.go ]] && continue
        pkg=$(grep -E '^package[[:space:]]+[A-Za-z_][A-Za-z0-9_]*' "$f" 2>/dev/null | head -1 | awk '{print $2}')
        if [[ -n "$pkg" && "$pkg" != "main" ]]; then
            root_has_library=true
            break
        fi
    done
    shopt -u nullglob

    if [[ "$has_repo_named_cmd" == true || "$has_root_main" == true ]]; then
        # Cases (a) and (b): primary deliverable is the binary.
        is_binary=true
    elif [[ "$root_has_library" == false ]] && [[ -d cmd ]]; then
        # Has cmd/ but no cmd/<repo-name>/main.go and no library root —
        # treat as binary (single-binary project where the cmd dir is named
        # something other than the repo).
        is_binary=true
    fi
elif [[ -d cmd ]] || [[ -f main.go ]]; then
    # Non-Go project with cmd/ or main.go — probably a binary.
    is_binary=true
fi
# Rust: check for [[bin]] in Cargo.toml or src/main.rs
if [[ -f Cargo.toml ]]; then
    if grep -qE '^\[\[bin\]\]' Cargo.toml 2>/dev/null || [[ -f src/main.rs ]]; then
        is_binary=true
    fi
fi
# C/C++: check Makefile for binary targets (heuristic: look for -o <name> or BIN)
if [[ -f Makefile ]]; then
    if grep -qE '^\s*BIN\s*[:?]?=' Makefile 2>/dev/null || grep -qE '^\s*TARGET\s*[:?]?=\s*\S' Makefile 2>/dev/null; then
        is_binary=true
    fi
fi
# Python: check for entry_points/scripts in pyproject.toml
if [[ -f pyproject.toml ]]; then
    if grep -qE '\[project\.scripts\]|\[tool\.poetry\.scripts\]' pyproject.toml 2>/dev/null; then
        is_binary=true
    fi
fi
# CMake: any add_executable(...) call means the project ships at least
# one binary. This is a loose signal — a CMakeLists.txt that only has
# test executables would also match — but for the common case where
# `add_executable(<project>)` produces the release binary, it's
# correct. Projects that are genuinely library-only will not declare
# add_executable in their top-level CMakeLists.txt.
if [[ -f CMakeLists.txt ]]; then
    if grep -qE '^[[:space:]]*add_executable[[:space:]]*\(' CMakeLists.txt 2>/dev/null; then
        is_binary=true
    fi
fi
if [[ "$is_binary" == true ]]; then
    echo "binary"
else
    echo "library"
fi

# ---------------------------------------------------------------------------
# 8. Workflows
# ---------------------------------------------------------------------------
# Collect the workflow files ONCE, with nullglob so an unmatched pattern
# disappears instead of being passed through literally. A literal
# ".github/workflows/*.yaml" reaching grep as a filename makes grep exit 2;
# pipefail promotes that to the pipeline's status and set -e kills the script
# mid-run. That silently truncated everything from "# homebrew_tap_repo"
# onwards on any repo that has *.yml workflows but no *.yaml — i.e. most of
# them — and only when the homebrew-releaser branch below was taken, which is
# why it went unnoticed on tapper projects.
#
# Expansion is written as ${arr[@]+"${arr[@]}"} throughout: bash 3.2 (what
# macOS ships, and what #!/usr/bin/env bash resolves to when Homebrew's bash
# is not first on PATH) treats "${arr[@]}" on an empty array as an unbound
# variable under set -u.
shopt -s nullglob
_workflow_files=(.github/workflows/*.yml .github/workflows/*.yaml)
shopt -u nullglob

echo "# workflows"
if [[ ${#_workflow_files[@]} -gt 0 ]]; then
    printf '%s\n' "${_workflow_files[@]}"
else
    echo "(none)"
fi

# How tarballs are produced. `local` (scripts/release-package.sh, make
# release-dist, or cv !release-dist) is the tapper-era path and must win
# over a leftover release.yml so /release does not recreate .github.
echo "# artifact_builder"
if [[ -f scripts/release-package.sh ]] ||
    { [[ -f Makefile ]] && grep -qE '^release-dist:' Makefile; } ||
    { [[ -f cvfile ]] && grep -qE '^!release-dist:' cvfile; }; then
    echo "local"
elif [[ -f .github/workflows/release.yml || -f .github/workflows/release.yaml ]]; then
    echo "gha"
else
    echo "none"
fi

# ---------------------------------------------------------------------------
# 9. Homebrew tap (requires gh)
# ---------------------------------------------------------------------------
# Some projects deliberately opt out of the tap — e.g., a package
# manager that replaces Homebrew can't coherently ship via a tap.
# The opt-out signal lives in the project's CLAUDE.md as a
# `homebrew_tap: disabled` directive (mirroring existing directives
# like `delivery:` and `profile:`). When set, both tap sections
# below emit sentinel values and the skill knows to skip tap-related
# phases instead of flagging missing secrets and an absent formula.
homebrew_tap_disabled=false
if [[ -f CLAUDE.md ]] && grep -qE '^[[:space:]]*homebrew_tap:[[:space:]]*disabled[[:space:]]*$' CLAUDE.md 2>/dev/null; then
    homebrew_tap_disabled=true
fi

# Which tap, and who publishes to it. tapper.yaml (github.com/marcelocantos/tapper)
# names the tap per project; without it the personal tap is assumed. The
# publisher is `tapper` when tapper.yaml exists (formula pushed locally
# after the release), `homebrew-releaser` when a workflow runs the action
# in CI, else `none`.
homebrew_tap_repo="marcelocantos/homebrew-tap"
homebrew_publisher="none"
if [[ -f tapper.yaml ]]; then
    _tap_owner=$(awk '/^tap:/{f=1;next} f&&/^[^ ]/{f=0} f&&/^[[:space:]]+owner:/{sub(/.*owner:[[:space:]]*/,"");gsub(/["'"'"']/,"");print;exit}' tapper.yaml)
    _tap_name=$(awk '/^tap:/{f=1;next} f&&/^[^ ]/{f=0} f&&/^[[:space:]]+name:/{sub(/.*name:[[:space:]]*/,"");gsub(/["'"'"']/,"");print;exit}' tapper.yaml)
    if [[ -n "$_tap_owner" && -n "$_tap_name" ]]; then
        homebrew_tap_repo="$_tap_owner/$_tap_name"
    fi
    homebrew_publisher="tapper"
elif [[ ${#_workflow_files[@]} -gt 0 ]] && grep -qsl 'homebrew-releaser' ${_workflow_files[@]+"${_workflow_files[@]}"} 2>/dev/null; then
    homebrew_publisher="homebrew-releaser"
    # `|| true` on each pipeline: grep exits 1 when the key is simply absent,
    # which is a normal outcome here, not an error.
    _wf_owner=$(grep -hE '^[[:space:]]+homebrew_owner:' ${_workflow_files[@]+"${_workflow_files[@]}"} 2>/dev/null | head -1 | sed -E 's/.*homebrew_owner:[[:space:]]*//' || true)
    _wf_tap=$(grep -hE '^[[:space:]]+homebrew_tap:' ${_workflow_files[@]+"${_workflow_files[@]}"} 2>/dev/null | head -1 | sed -E 's/.*homebrew_tap:[[:space:]]*//' || true)
    if [[ -n "$_wf_owner" && -n "$_wf_tap" ]]; then
        homebrew_tap_repo="$_wf_owner/$_wf_tap"
    fi
fi
echo "# homebrew_tap_repo"
if [[ "$homebrew_tap_disabled" == true ]]; then echo "(disabled)"; else echo "$homebrew_tap_repo"; fi
echo "# homebrew_publisher"
if [[ "$homebrew_tap_disabled" == true ]]; then echo "(disabled)"; else echo "$homebrew_publisher"; fi

echo "# homebrew_tap"
if [[ "$homebrew_tap_disabled" == true ]]; then
    echo "(disabled — project declares homebrew_tap: disabled)"
elif has_cmd gh; then
    gh api "repos/$homebrew_tap_repo/contents/Formula" --jq '.[].name' 2>/dev/null || echo "(no tap or no Formula/ directory)"
else
    echo "(gh not installed)"
fi

# ---------------------------------------------------------------------------
# 9b. Homebrew tap token secret (needed by homebrew-releaser)
# ---------------------------------------------------------------------------
# homebrew-releaser reads HOMEBREW_TAP_TOKEN from the repo's action
# secrets to authenticate its push to the tap (homebrew_tap_repo). A
# new repo won't have it set, and the error when it's missing is
# opaque ("You must provide all necessary environment variables").
# Catching it in Phase 1 saves a failed release-workflow run after
# the tag has already been created and the homebrew-releaser job
# has to be re-run by hand.
#
# Tap-disabled projects don't need this secret at all; skip the
# lookup so the skill doesn't raise a false alarm.
echo "# homebrew_tap_token_secret"
if [[ "$homebrew_tap_disabled" == true ]]; then
    echo "(n/a — tap disabled)"
elif [[ "$homebrew_publisher" == "tapper" ]]; then
    echo "(n/a — tapper publishes from the dev Mac; token lives in the keychain, see tapper token verify)"
elif has_cmd gh; then
    if gh secret list 2>/dev/null | awk '{print $1}' | grep -qx 'HOMEBREW_TAP_TOKEN'; then
        echo "set"
    else
        echo "missing"
    fi
else
    echo "(gh not installed)"
fi

# Do NOT probe the 1Password source PAT here. Action secrets are write-only,
# so existence (`set` / `missing`) is all we can know without Touch ID, and a
# proactive `op read` on every discover/release defeats the point of storing
# the token as a CI secret. Stale-secret recovery is failure-driven: only
# after the homebrew job 401s (or reports a missing env var) does the skill
# refresh from 1Password and re-run the failed job.

# ---------------------------------------------------------------------------
# 10. Version macros
# ---------------------------------------------------------------------------
echo "# version_macros"
# Search for VERSION defines/constants in source files, excluding vendor/
grep -rn --include='*.h' --include='*.hpp' --include='*.cc' --include='*.cpp' \
    --include='*.c' --include='*.go' --include='*.rs' --include='*.py' \
    --include='*.toml' --include='*.json' \
    -E '(#define\s+\w*VERSION|version\s*=\s*"|const.*[Vv]ersion\s*=)' \
    --exclude-dir=vendor --exclude-dir=third_party --exclude-dir=extern \
    --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=build \
    . 2>/dev/null || echo "(none found)"

# ---------------------------------------------------------------------------
# 12. Vendor dependencies + licence detection
# ---------------------------------------------------------------------------
echo "# vendor_deps"
found_vendor=false
for vdir in vendor third_party extern; do
    [[ -d "$vdir" ]] || continue
    found_vendor=true

    # Submodule-style directories (e.g., vendor/github.com/org/repo)
    if [[ -d "$vdir/github.com" ]] || [[ -d "$vdir/bitbucket.com" ]] || [[ -d "$vdir/gitlab.com" ]]; then
        for host_dir in "$vdir"/github.com "$vdir"/bitbucket.com "$vdir"/gitlab.com; do
            [[ -d "$host_dir" ]] || continue
            for org_dir in "$host_dir"/*/; do
                [[ -d "$org_dir" ]] || continue
                for repo_dir in "$org_dir"*/; do
                    [[ -d "$repo_dir" ]] || continue
                    dep_name="${repo_dir#$vdir/}"
                    dep_name="${dep_name%/}"
                    licence="none"
                    for lf in "$repo_dir"LICENSE* "$repo_dir"LICENCE* "$repo_dir"COPYING* "$repo_dir"license* "$repo_dir"licence*; do
                        if [[ -f "$lf" ]]; then
                            licence=$(detect_licence "$lf")
                            break
                        fi
                    done
                    echo "$dep_name: $licence"
                done
            done
        done
    fi

    # Header-only libs in vendor/include
    if [[ -d "$vdir/include" ]]; then
        for item in "$vdir/include"/*/; do
            [[ -d "$item" ]] || continue
            dep_name="include/$(basename "$item")"
            licence="none"
            # Match a top-level LICENSE/COPYING as well as sidecar licence
            # files prefixed by the header stem (e.g. fkYAML/node.LICENSE).
            for lf in "$item"LICENSE* "$item"LICENCE* "$item"COPYING* "$item"license* \
                      "$item"*.LICENSE "$item"*.LICENCE "$item"*.license "$item"*.licence; do
                if [[ -f "$lf" ]]; then
                    licence=$(detect_licence "$lf")
                    break
                fi
            done
            # Fall back to an SPDX tag in any header in the dir.
            if [[ "$licence" == "none" ]]; then
                spdx=$(grep -rhoE 'SPDX-License-Identifier:[[:space:]]*[A-Za-z0-9.+-]+' "$item" 2>/dev/null \
                       | head -1 | sed -E 's/.*:[[:space:]]*//')
                [[ -n "$spdx" ]] && licence="$spdx"
            fi
            echo "$dep_name: $licence"
        done
        # Standalone headers
        for item in "$vdir/include"/*.h "$vdir/include"/*.hpp; do
            [[ -f "$item" ]] || continue
            dep_name="include/$(basename "$item")"
            licence="check-header"
            # Prefer a sibling licence file (e.g. doctest.h + doctest.LICENSE)
            # over scanning the header comment — the comment may cite other
            # projects' licences (doctest names Catch2's Boost licence) and
            # mislead the prose scanner.
            stem="${item%.*}"
            for lf in "$stem".LICENSE "$stem".LICENCE "$stem".txt "$stem"-LICENSE "$stem"_LICENSE; do
                if [[ -f "$lf" ]]; then
                    licence=$(detect_licence "$lf")
                    break
                fi
            done
            # Fall back to scanning the header comment itself (detect_licence
            # honours an SPDX tag first, then prose).
            if [[ "$licence" == "check-header" ]] \
               && head -40 "$item" 2>/dev/null | grep -qi "SPDX-License\|MIT\|BSD\|Apache\|Boost\|BSL\|ISC\|Public.Domain\|Zlib"; then
                licence=$(detect_licence "$item")
            fi
            echo "$dep_name: $licence"
        done
    fi

    # Standalone source files in vendor/src
    if [[ -d "$vdir/src" ]]; then
        for item in "$vdir/src"/*.c "$vdir/src"/*.cc "$vdir/src"/*.cpp; do
            [[ -f "$item" ]] || continue
            echo "src/$(basename "$item"): check-header"
        done
    fi
done
if [[ "$found_vendor" == false ]]; then
    echo "(no vendor directory)"
fi

# ---------------------------------------------------------------------------
# 13. Notices file
# ---------------------------------------------------------------------------
# The canonical name is a bare singular NOTICE at the repo root — the form
# Apache-2.0 section 4(d) names, and the fleet convention (~/think 🎯T2).
# Every other spelling is drift and is reported as a named finding rather
# than silently accepted, so the convention cannot rot back.
echo "# notices_file"
if [[ -f NOTICE ]]; then
    echo "exists: NOTICE"
else
    echo "missing"
fi
# A fixed list of spellings only catches the variants someone thought of;
# NOTICE.rst and THIRD-PARTY-LICENSES.md slipped through the old one. Scan
# every root file instead and flag anything attribution-shaped that is not
# the bare canonical name. Matching is case-insensitive (nocasematch is
# saved and restored so the rest of the script is unaffected), and the
# comparison against the canonical name is case-SENSITIVE, so `notice` on a
# case-insensitive macOS volume is still reported as drift.
# `shopt -p` exits non-zero when the option is unset, so capture it with a
# guard: under `set -e` a bare assignment from it would abort the script.
_nocase_was_set=$(shopt -p nocasematch || true)
shopt -s nocasematch
for f in *; do
    if [[ ! -f "$f" ]]; then
        continue
    fi
    # `[` `=` is a literal comparison, so nocasematch does not relax it.
    # Written as a full `if` because `test && continue` yields a non-zero
    # status on the common path, which `set -e` would treat as a failure.
    if [ "$f" = "NOTICE" ]; then
        continue
    fi
    case "$f" in
        *NOTICE*|*ATTRIBUTION*|*THIRD?PARTY*|*THIRDPARTY*)
            echo "drift: $f is a non-canonical attribution filename; rename to NOTICE (git mv) and update every reference"
            ;;
    esac
done
eval "$_nocase_was_set"
unset _nocase_was_set f

# ---------------------------------------------------------------------------
# 13b. Project's own root licence file + declared SPDX (for the own-licence gate)
# ---------------------------------------------------------------------------
echo "# root_licence"
root_lic_file=""
for f in LICENSE LICENSE.txt LICENSE.md LICENCE LICENCE.txt LICENCE.md COPYING COPYING.txt; do
    if [[ -f "$f" ]]; then
        root_lic_file="$f"
        break
    fi
done
if [[ -n "$root_lic_file" ]]; then
    echo "file: $root_lic_file"
    echo "detected_type: $(detect_licence "$root_lic_file")"
else
    echo "file: missing"
fi

# Declared SPDX from common manifests (first hit wins).
declared_spdx=""
if [[ -f Cargo.toml ]]; then
    declared_spdx=$(grep -m1 -E '^[[:space:]]*license[[:space:]]*=' Cargo.toml | sed -E 's/.*=[[:space:]]*"?([^"]*)"?.*/\1/' | tr -d ' ')
fi
if [[ -z "$declared_spdx" && -f package.json ]]; then
    declared_spdx=$(grep -m1 -E '"license"\s*:' package.json | sed -E 's/.*:\s*"([^"]*)".*/\1/')
fi
if [[ -z "$declared_spdx" && -f pyproject.toml ]]; then
    declared_spdx=$(grep -m1 -E '^[[:space:]]*license[[:space:]]*=' pyproject.toml | sed -E 's/.*=[[:space:]]*"?([^"]*)"?.*/\1/' | tr -d ' ')
fi
echo "declared_spdx: ${declared_spdx:-none}"

# README link to a licence file that doesn't resolve (dead link tell).
if [[ -f README.md ]] && grep -qiE '\]\(\.?/?(LICENSE|LICENCE|COPYING)' README.md 2>/dev/null && [[ -z "$root_lic_file" ]]; then
    echo "readme_licence_link: dead (README links to a licence file that does not exist)"
fi

# ---------------------------------------------------------------------------
# 14. Agent guide
# ---------------------------------------------------------------------------
echo "# agent_guide"
found_agent_guide=false
for f in agents-guide.md AGENTS-GUIDE.md docs/agents-guide.md docs/AGENTS-GUIDE.md dist/agents-guide.md; do
    if [[ -f "$f" ]]; then
        echo "exists: $f"
        found_agent_guide=true
        break
    fi
done
# Fall back to a glob for project-prefixed or co-located guides
# (e.g. dist/sqldeep-agents-guide.md, AGENTS-FOO.md). Libraries that ship
# as dist/ legitimately keep the guide beside the dist files rather than
# at the repo root.
if [[ "$found_agent_guide" == false ]]; then
    shopt -s nullglob nocaseglob
    for f in *agents-guide.md *agent-guide.md AGENTS*.md \
             dist/*agents-guide.md dist/*agent-guide.md \
             docs/*agents-guide.md docs/*agent-guide.md; do
        if [[ -f "$f" ]]; then
            echo "exists: $f"
            found_agent_guide=true
            break
        fi
    done
    shopt -u nullglob nocaseglob
fi
if [[ "$found_agent_guide" == false ]]; then
    echo "missing"
fi

# Check if README mentions agent guide
echo "# agent_guide_in_readme"
if [[ -f README.md ]] && grep -qi 'agents-guide\|agent.guide' README.md 2>/dev/null; then
    echo "mentioned"
else
    echo "not mentioned"
fi

# ---------------------------------------------------------------------------
# 15. README
# ---------------------------------------------------------------------------
echo "# readme"
if [[ -f README.md ]]; then
    echo "exists: README.md"
elif [[ -f README ]]; then
    echo "exists: README"
elif [[ -f readme.md ]]; then
    echo "exists: readme.md"
else
    echo "missing"
fi

# ---------------------------------------------------------------------------
# 16. Language bindings / wrappers
# ---------------------------------------------------------------------------
echo "# bindings"
found_bindings=false
for d in go python py wasm ffi bindings csharp java ruby swift kotlin; do
    if [[ -d "$d" ]]; then
        echo "$d/"
        found_bindings=true
    fi
done
if [[ "$found_bindings" == false ]]; then
    echo "(none)"
fi

# ---------------------------------------------------------------------------
# 17. Working tree
# ---------------------------------------------------------------------------
echo "# working_tree"
git status --short --branch 2>/dev/null || echo "(not a git repo)"

# ---------------------------------------------------------------------------
# 18. Unpushed commits
# ---------------------------------------------------------------------------
# Emit both the count and the one-line log so the skill can reason about
# unpushed commits on the default branch. On shipping_path=gated-push they
# land as-is via push (history preserved). On pr-fallback they may be
# bundled into the release-prep PR.
echo "# unpushed"
tracking=$(git rev-parse --abbrev-ref '@{upstream}' 2>/dev/null) || true
if [[ -n "$tracking" ]]; then
    count=$(git rev-list --count "$tracking..HEAD" 2>/dev/null) || count=0
    echo "$count"
else
    echo "(no upstream tracking branch)"
fi

echo "# unpushed_log"
if [[ -n "$tracking" ]]; then
    git log --oneline "$tracking..HEAD" 2>/dev/null | head -20 || echo "(git log failed)"
else
    echo "(no upstream tracking branch)"
fi

# ---------------------------------------------------------------------------
# 18a. Merge strategy
# ---------------------------------------------------------------------------
# Informational for pr-fallback Ahead-N handling only. On gated-push the
# merge strategy does not matter — unpushed commits push to default as-is.
echo "# merge_strategy"
repo=$(repo_name)
if has_cmd gh && [[ "$repo" == */* ]]; then
    gh api "repos/$repo" --jq '
        if .allow_merge_commit then "merge-commit-allowed"
        elif .allow_rebase_merge then "rebase-allowed"
        else "squash-only"
        end
    ' 2>/dev/null || echo "(gh api failed)"
else
    echo "(gh not available or non-github repo)"
fi

# ---------------------------------------------------------------------------
# Open PRs carrying post-tag work
#
# An open PR whose head branch contains commits not in $latest_tag is a
# scope-clarification trigger: those commits are likely either (a) the
# substantive work that should ship as this release, in which case the
# release-prep work needs to ride that PR rather than open a sibling, or
# (b) unrelated parallel work, in which case the user needs to decide
# whether to wait or release independently. Either way, the release skill
# can't proceed unattended without naming the choice.
#
# Output format:
#   # open_prs_with_release_work
#   <count>
#   #<PR#>\t<ahead-count>\t<title>      (one per line, only if count > 0)
# ---------------------------------------------------------------------------

echo "# open_prs_with_release_work"
if ! command -v gh >/dev/null 2>&1; then
    echo "(gh not available)"
elif [[ -z "${latest_tag:-}" ]]; then
    echo "0 (no prior tag to diff against)"
else
    # One fetch covers all open-PR head refs.
    git fetch --quiet origin 2>/dev/null || true

    # gh pr list emits one record per open PR. We don't paginate beyond
    # the default page (30) — projects with >30 open PRs have bigger
    # problems than release-prep scope ambiguity.
    pr_records=$(gh pr list --state open --json number,title,headRefName --jq \
        '.[] | "\(.number)\t\(.headRefName)\t\(.title)"' 2>/dev/null) || pr_records=""

    relevant_prs=()
    while IFS=$'\t' read -r pr_num head_ref pr_title; do
        [[ -z "$pr_num" ]] && continue
        # ahead-of-tag count on the PR's head branch. Use origin/<head>
        # because the PR's head lives on the remote.
        ahead=$(git rev-list --count "$latest_tag..origin/$head_ref" 2>/dev/null || echo 0)
        if [[ "$ahead" -gt 0 ]]; then
            relevant_prs+=("#$pr_num	$ahead	$pr_title")
        fi
    done <<<"$pr_records"

    echo "${#relevant_prs[@]}"
    if [[ ${#relevant_prs[@]} -gt 0 ]]; then
        printf '%s\n' "${relevant_prs[@]}"
    fi
fi
