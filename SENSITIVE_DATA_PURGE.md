# Sensitive data history purge

This runbook removes these private exports from every Git ref:

- `lp-exports-2026-03-12.csv`
- `lp-3-shortlist.csv`

Rewriting history changes commit hashes. Coordinate a short push freeze with every
collaborator and merge or close open pull requests before starting. Existing clones
must not merge the old history back after the rewrite.

## 1. Commit the prevention changes

From the normal working clone, review and commit `.gitignore` and this runbook. Do
not commit either private CSV again.

```powershell
git add .gitignore SENSITIVE_DATA_PURGE.md
git commit -m "Ignore private LP contact exports"
git push origin main
```

Confirm `main` has not moved before starting the rewrite. If it has, stop and fetch
the new work before continuing.

## 2. Create a secured backup and a separate rewrite clone

Use directories outside the normal working clone. The backup still contains the
private data: keep it access-restricted, never upload it, and securely remove it
after GitHub cleanup is confirmed.

```powershell
git clone --mirror https://github.com/tomascoello/lp_enrichment.git lp_enrichment-private-backup.git
git clone https://github.com/tomascoello/lp_enrichment.git lp_enrichment-sanitized
Set-Location lp_enrichment-sanitized
```

Install `git-filter-repo` 2.47 or newer before proceeding. Version 2.47 introduced
the `--sensitive-data-removal` mode used below. On this Windows machine, `uv` is
already available, so the simplest installation and capability check are:

```powershell
uv tool install git-filter-repo
git filter-repo -h | Select-String -Pattern 'sensitive-data-removal'
```

## 3. Rewrite every branch, tag, and ref

```powershell
git filter-repo --sensitive-data-removal --invert-paths `
  --path lp-exports-2026-03-12.csv `
  --path lp-3-shortlist.csv
```

Save the command output, especially `First Changed Commit(s)` and any note about
orphaned LFS objects; GitHub Support may request them.

## 4. Verify before publishing

The first two commands below must produce no matches for either private path.

```powershell
git log --all --name-only --format= | Select-String -Pattern '^(lp-exports-2026-03-12\.csv|lp-3-shortlist\.csv)$'
git rev-list --objects --all | Select-String -Pattern ' (lp-exports-2026-03-12\.csv|lp-3-shortlist\.csv)$'
```

If a private file ever existed under another name or path, add that path to the
filter command and repeat the rewrite in a fresh sanitized clone.

Review `.git/filter-repo/changed-refs` and count affected pull-request refs:

```powershell
Select-String -Path .git/filter-repo/changed-refs -Pattern '^refs/pull/.*/head$'
```

## 5. Replace GitHub history

Temporarily allow force pushes if repository rules block the operation, then run:

```powershell
if (-not (git remote | Where-Object { $_ -eq 'origin' })) {
  git remote add origin https://github.com/tomascoello/lp_enrichment.git
}
git push --force --mirror origin
```

Restore branch protection/rules immediately afterward. Push failures for GitHub's
read-only `refs/pull/*` are expected; investigate any other failed ref.

## 6. Finish the cleanup

1. Contact GitHub Support and provide the repository name, affected pull-request
   count, `First Changed Commit(s)`, and any orphaned-LFS report. Ask Support to
   remove cached views and dereference affected pull requests.
2. Check every fork and coordinate deletion or an equivalent rewrite with its owner.
3. Have collaborators discard and re-clone, or follow `git-filter-repo`'s cleanup
   instructions. They must rebase retained work and must not merge the old history.
4. Treat the contact data as already exposed; history rewriting cannot remove copies
   held by prior viewers, crawlers, forks, or clones. Follow the applicable incident
   and notification process with Third Sphere and the affected contacts.
5. After verification and any required retention period, securely delete the local
   private backup.

GitHub's current procedure is documented at:
https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository
