#!/usr/bin/env bash
# Refuse pushes to a protected branch (main, master, develop), and pushes made
# while one is checked out. Invoked by lefthook pre-push.
#
# Reads git's pre-push lines on stdin ("<local ref> <local sha> <remote ref>
# <remote sha>"), so `git push origin HEAD:main` from a feature branch is
# refused too. lefthook.yml must set `use_stdin: true` (without it stdin is empty
# and only the checked-out branch is looked at) and the `files` line (without it
# lefthook skips this hook once the branch is pushed). GitHub's branch protection
# is the second line, but not for an account its ruleset lets through.
#
# Creating a protected branch the remote doesn't have yet is allowed: that is a
# new project's first push.
set -u

is_protected() { [[ "$1" =~ ^(main|master|develop)$ ]]; }

updates=""      # protected branches this push would change or delete
creates=0       # protected branches it would create
others=0        # everything else
if [[ ! -t 0 ]]; then
  while read -r _ _ remote_ref remote_sha; do
    [[ -z "${remote_ref:-}" ]] && continue
    name="${remote_ref#refs/heads/}"
    if ! is_protected "$name"; then
      others=1
    elif [[ "$remote_sha" =~ ^0+$ ]]; then
      creates=1
    else
      updates="${updates:+$updates, }$name"
    fi
  done
fi

branch=$(git symbolic-ref --short HEAD 2>/dev/null || echo "")

if is_protected "$branch"; then
  [[ $creates -eq 1 && $others -eq 0 && -z "$updates" ]] && exit 0
  echo "Refusing push: current branch is protected ($branch)." >&2
  echo "" >&2
  echo "You shouldn't have local commits on $branch. If you do, the usual fix:" >&2
  echo "  git checkout -b fix/recover-branch  # move work onto a feature branch" >&2
  echo "  git checkout $branch" >&2
  echo "  git reset --hard origin/$branch     # resync with remote" >&2
  echo "" >&2
  echo "Then push the feature branch and open a PR:" >&2
  echo "  gh pr create --base $branch --fill" >&2
  exit 1
fi

if [[ -n "$updates" ]]; then
  echo "Refusing push: it changes a protected branch on the remote ($updates)." >&2
  echo "" >&2
  echo "Push your branch under its own name and open a PR instead:" >&2
  echo "  git push -u origin HEAD" >&2
  echo "  gh pr create --fill" >&2
  exit 1
fi

exit 0
