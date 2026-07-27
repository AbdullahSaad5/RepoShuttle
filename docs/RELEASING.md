# Release process

This checklist is for RepoShuttle maintainers.

## 1. Prepare

1. Confirm `main` is clean and synchronized with GitHub.
2. Choose a semantic version based on user-visible impact.
3. Move relevant entries from `Unreleased` in `CHANGELOG.md` into a dated
   version section.
4. Update `VERSION` in `reposhuttle.py` and `version` in `pyproject.toml`.
5. Check that documentation and `.env.example` match current behavior.

## 2. Validate

Run:

```bash
python3 -m compileall -q reposhuttle.py tests
python3 -m unittest discover -s tests -v
python3 reposhuttle.py --help
./copy-github-repos.sh --help
```

Push the release-preparation pull request and require the complete Windows,
macOS, and Linux CI matrix to pass. Confirm the diff contains no credentials,
`.env`, temporary repositories, caches, or private data.

## 3. Publish

After merging the preparation pull request:

```bash
git switch main
git pull --ff-only
git tag -a vX.Y.Z -m "RepoShuttle vX.Y.Z"
git push origin vX.Y.Z
gh release create vX.Y.Z --verify-tag --generate-notes
```

Mark stable releases as latest. Do not move or reuse a published version tag;
publish a patch release if a correction is needed.

## 4. Verify

1. Confirm the release points at the intended commit.
2. Confirm the source archive includes executable Unix launcher modes.
3. Confirm the README badges and release links render.
4. Download the release archive and perform a smoke launch on at least one
   platform.
5. Leave a new empty `Unreleased` section in `CHANGELOG.md`.

If a release has a security problem, follow the private process in
`SECURITY.md` before publishing details.
