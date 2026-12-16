---
name: republish-skills
description: Sync ~/.claude/skills/ to the marcelocantos/skills GitHub repo.
user-invocable: true
---

# Republish Skills

Syncs the owner's skills from `~/.claude/skills/` to the `marcelocantos/skills` GitHub repo and pushes.

What is published is decided by provenance, not by whatever happens to be in the folder. yadm does not track every owner skill, so the copy rule excludes every directory named `synced` (vendor skills installed beside the owner's). `guard.sh` runs after the copy and before any push. It refuses the publish if a `synced` directory is in the tree, or if a licence file reserves all rights to someone other than the owner. Hidden directories such as `.trash` stay excluded by the existing `.*` rule; the same licence check would refuse them if they were ever copied.

## Gate check

Before publishing, enforce the `skill` gate profile:

1. Read `~/.claude/gates/base.yaml` and `~/.claude/gates/skill.yaml`.
2. Merge them (skill profile skips ci-green, tests-exist, pr-workflow).
3. Check each `pre-publish` gate:
   - **republish-clean**: This is satisfied by the publish step itself
     succeeding — if the script fails, the gate fails.
4. If the skill changes affect other skills that have their own gate
   profiles, note it but don't block — skill publishing is about syncing
   the definitions, not enforcing downstream project gates.

## Workflow

Execute `~/.claude/skills/republish-skills/publish.sh` directly (it is already
`chmod +x` — do **not** wrap it in `bash`, just invoke the path as the command).
