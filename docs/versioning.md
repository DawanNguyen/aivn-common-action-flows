# Versioning & Release Policy

Consumer repositories should pin a major version tag (e.g. `@v1`) rather than `@main` so breaking changes never disrupt other repos unexpectedly.

## Creating a Release

1. Ensure `CI` passes on `main`:
   ```bash
   python -m unittest discover -s tests -v
   ```
2. Update `CHANGELOG.md`.
3. Create an immutable semver tag and move the floating major tag:
   ```bash
   git tag -a v1.0.0 -m "Release v1.0.0"
   git tag -f v1 v1.0.0
   git push origin main
   git push origin v1.0.0
   git push -f origin v1
   ```

## Breaking Changes

When making breaking changes to workflow inputs, outputs, or required permissions:
- Update internal `uses:` refs inside `.github/workflows/*.yml` to `@v2`.
- Release `v2.0.0` and floating tag `v2` so existing `@v1` callers stay unaffected.
