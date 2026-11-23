# Contributing

Use Python 3.11 or later and install the checkout in a virtual environment.

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
python benchmark.py benchmark-data
book-index benchmark-data --no-ocr --output-dir index-output/native
python benchmark.py benchmark-data --score index-output/native/index.csv --require native
```

With Tesseract and English language data installed, run the visual regression.

```sh
book-index benchmark-data --ocr --output-dir index-output/hybrid
python benchmark.py benchmark-data --score index-output/hybrid/index.csv --require all
```

Include the command, Python version, platform, and a synthetic reproducer when reporting an issue. Keep source books, derived index files, caches, and credentials out of the repository and issue tracker.

## Releasing

Update the package version and changelog together. Confirm CI on the commit, then push an annotated tag matching the package version, such as `v0.1.0`. The release workflow reruns CI, checks the source and wheel distributions, and publishes them with SHA-256 checksums on GitHub.

```sh
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
python scripts/check_release.py dist v0.1.0
```

Use a clean `dist` directory for the local release check. Keep previous release tags and artifacts intact when publishing corrections.
