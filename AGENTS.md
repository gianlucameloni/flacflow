# Working on FlacFlow

## Before you propose a change

For a bug report, reproduce the failure yourself on the unchanged code. Record the steps, inputs, expected result and what actually happened. Use disposable copies of audio files. If you can't reproduce the bug, explain what you tried and ask for the missing details before attempting a fix.

Before proposing or implementing a feature or changing a workflow, read [PRODUCT.md](docs/PRODUCT.md). Check the current flow, code, tests and guide. Identify the collector's task, where it belongs and the smallest useful change. Consider the cost to first-time users, what happens to files and what data leaves the device. Recommend leaving the flow alone when that serves collectors better.

Keep routine checks brief. Surface trade-offs and changes to product boundaries in the plan. Document agreed exceptions in PRODUCT.md. Use `$flacflow-product-review` for a product audit or a proposal that needs closer review.

For every implementation request, including documentation and maintenance, summarize your findings and propose a plan. Describe the scope, the steps and how you'll verify the result. Wait for the user's confirmation before creating a branch or making changes. If the scope changes materially, get approval for the revised plan.

## Work in a dedicated directory

Keep the primary checkout on `main`. Resolve all paths below from that checkout, even when working in a linked worktree. End each new folder name with the local date you created it, in `YYYY-MM-DD` format. For example, use `.local/reviews/album-quality-2026-12-23/`.

- After approval, create a dedicated branch from the latest `main` in a new Git worktree at `.local/worktree/<task>-YYYY-MM-DD/`. Make all changes and run checks there. Leave other people's work untouched.
- For a UI/UX prototype, use a separate folder at `.local/prototypes/<prototype>-YYYY-MM-DD/`. Keep the prototype local and tell the user how to open it. If the user wants to ship the design, plan the implementation separately and use a worktree.
- Save review and audit reports, screenshots and other supporting files together in `.local/reviews/<review>-YYYY-MM-DD/`. Keep them out of Git and tell the user where to find them.

## Write for the reader

Use [Humanizer](https://github.com/blader/humanizer/blob/main/SKILL.md) whenever you write or edit prose, including this file, the README, UI text, commit messages and pull requests. If the skill isn't installed, read the linked instructions and apply them directly. Preserve technical meaning, commands, paths and required formats.

## Verify and merge the change

Once the user approves the plan, handle implementation, review follow-up, merge and release monitoring without asking for approval at each step.

1. Implement the agreed change and run the relevant checks. For a bug fix, repeat the original reproduction with the same inputs and confirm the expected result. Add a regression test where practical.
2. Follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) for commits and the PR title. Choose the type that describes the change.
3. Push the branch and open a pull request against `main`. Include the reason for the change, how you verified it and any remaining limitations. Share the PR link.
4. Monitor CI for the latest commit. Investigate failures, fix those within scope and check the new run. Report blockers that need someone else's help.
5. Once all applicable checks pass, squash-merge the PR automatically if there are no conflicts, pending review requests, outstanding change requests or unresolved review threads. Use `gh pr merge <number> --squash --match-head-commit <tested-sha>`. If the PR head changes, verify the new commit before retrying.
6. Confirm that GitHub merged the tested revision. From the primary checkout, remove the task worktree and then delete its local branch. First verify that the worktree is clean and the branch still points to the tested commit. If either check fails, preserve the work and explain what remains.

## Follow Edge after a merge

Follow **Docker Edge** (`edge.yml`) on `main`. If no image inputs changed, report the skip and the existing Edge revision. Otherwise check the image verification summary for both Linux architectures and report the revision tag, digest and run link. If a newer merge supersedes the run, verify the replacement includes the tested revision before reporting it. Notify the user as soon as both Docker architectures are verified. Flag failures and say what remains unverified if you lose access.

## Publish Stable on explicit request

A normal merge ends with Edge. Only publish Stable when the user requests it. Follow the [release guide](docs/guide/development.md#releases). Preview **Publish stable release** (`release.yml`) on `main` with the full verified Edge commit in `expected_sha`, then use that same commit for publication. If the candidate changes, verify the new Edge build before retrying.

If semantic-release skips publication, report that no new version was released. Otherwise check the GitHub release tag, both container architectures and any **Desktop release** runs (`desktop.yml`) it dispatches. Report the version, release link and any missing, pending or failed uploads.

For macOS, let GitHub try first. Once the Mac workflow starts queuing, run `make release-macos VERSION=X.Y.Z` from the Mac checkout and follow it to completion. The monitor waits five minutes for a runner, confirms cancellation of the isolated Mac run before local recovery and stops on build or signing errors. If local recovery is unavailable, report the missing requirements and release files. Notify the user as soon as both Docker architectures are verified, even if desktop jobs are still running.
