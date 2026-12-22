# UV Package Manager Migration Design

- [Scope](#scope)
- [Decision](#decision)
- [Validation](#validation)

## Scope

Make `pyproject.toml` and `uv.lock` the source of truth for Python dependencies.
Keep the existing `dev` and `release` extras so package metadata and consumer
behavior remain stable. Put PyInstaller in a uv dependency group because it is a
build tool, not a package extra.

## Decision

Use `uv sync --locked` for development, CI, and release setup. Generate the lock
against public PyPI and pass that index explicitly to lock and sync commands.
Remove committed requirements files and the workflow that regenerates them.
For native release-bundle jobs, export the locked runtime dependencies to a
temporary hashed requirements file. Use pip only to fetch the locked binary
wheel artifacts because uv has no wheel-download command and the existing
bundle consumer requires wheel files. Keep release asset names, supported
Python ABIs, and runtime behavior unchanged.

Update the Dev Container, version-bump workflow, Dependabot configuration,
developer guide, and packaging tests. Do not change the standard wheel metadata
or remove compatibility with pip-based consumers.

## Validation

Check the lock with `uv lock --check`, run the Python test suite, validate
changed shell scripts, and run `prek` on changed files. Build/test workflows
must use locked dependencies and fail if the project metadata and lock diverge.
