# Pull requests

Use [$fretline-pr](.agents/skills/fretline-pr/SKILL.md) for every Fretline
pull request, including updates. Work in a linked Git worktree, run tests
and staged verification, and attach reviewed verification screenshots and
a PNG diagram explaining the change to the PR description. For architecture
changes, also attach a separate before-and-after architecture PNG. Verify
the images render on GitHub.

# Before committing

Run [$fretline-verify](.agents/skills/fretline-verify/SKILL.md) before every
Codex commit, including amendments and direct commits without a pull request.
Verify the staged snapshot and exercise the behavior changed by the diff in
the real app. If verification fails or is blocked, leave the commit pending
and report the reason. Rerun after changing what will be committed.
