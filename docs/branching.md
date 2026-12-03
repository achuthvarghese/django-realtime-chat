# Branches and releases

Work flows up through three levels: role branches, a feature branch, then
`dev`. A release moves `dev` into `master`, and the tag on `master` builds
the image.

```mermaid
flowchart BT
    role["dev-#lt;feature#gt;-#lt;role#gt;<br/>backend · frontend · devops · docs"]
    feat["dev-#lt;feature#gt;"]
    dev["dev<br/>integration"]
    master["master<br/>released"]
    tag(["tag vX.Y.Z"])
    role -- merge --> feat
    feat -- pull request --> dev
    dev -- release pull request --> master
    master --> tag
```

| Branch | What it holds | Comes from | Goes into |
| --- | --- | --- | --- |
| `master` | Released code. Every release is a `vX.Y.Z` tag here. Protected. | `dev`, by a release pull request | Nothing |
| `dev` | Finished work waiting for the next release | Feature branches, by pull request | `master`, at a release |
| `dev-<feature>` | One feature, phase or fix, with a descriptive name (`dev-start-chats`, not counters) | Off the latest `dev` | `dev`, by one pull request |
| `dev-<feature>-<role>` | One builder's part of a team phase (`-backend`, `-frontend`, `-devops`, `-docs`) | Off its `dev-<feature>` | Its `dev-<feature>`, merged by the lead |
| `claude-memory` | Claude Code session records only. Orphan, no code. | Nothing (updated by Claude after every merged PR) | Never merged, never a pull request |

## Day to day

1. Branch off the latest `dev`: `git checkout -b dev-<feature> origin/dev`.
2. For a team phase, each builder works on `dev-<feature>-<role>`, and the
   lead merges those into `dev-<feature>`.
3. Open **one pull request per feature or fix, into `dev`**. Docs and the
   CHANGELOG phase heading go in the same pull request.
4. When `dev` moves on while the pull request is open, merge `origin/dev`
   into the feature branch (not `master`).

## Releasing

1. On a branch off `dev` (`dev-release-vX.Y.Z`), add the release heading at
   the top of `CHANGELOG.md` and open a pull request into `dev`. Merge it.
2. Open the **release pull request from `dev` into `master`**, titled
   `Release vX.Y.Z`. CI must pass. Merge it with a merge commit.
3. Tag the merge commit on `master` and push the tag. The release workflow
   builds the image and the GitHub Release. See
   [deploy.md](./deploy.md#5-release-a-version).
4. Bring `dev` level with `master`: fast-forward it
   (`git push origin origin/master:dev`), or merge `master` into `dev` if
   `dev` has moved on since the release pull request.

## Hotfixes

A fix that can't wait for the next release branches off `master`
(`dev-hotfix-<what>`), goes into `master` by pull request and gets a patch
tag. Then merge `master` into `dev` so the fix isn't lost at the next
release. This is the only pull request into `master` that doesn't come
from `dev`.

## History

Until v1.2.0, feature branches went straight into `master` by pull request
and `dev` was fast-forwarded to `master` afterwards. This flow replaces
that from December 2026.
