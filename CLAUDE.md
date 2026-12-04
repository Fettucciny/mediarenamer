# mediarenamer

Windows desktop app (PySide6) + CLI that renames movies, TV, anime and CJK dramas to
Plex-friendly names; the owner's replacement for FileBot. **Read
[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) before changing anything**: it explains the
parse → match → plan → apply pipeline, naming and folder rules, providers, GUI, installer
and OTA updates.

## Rules
- Never print or log the TMDb API key (report its length only).
- Run tests headless: `QT_QPA_PLATFORM=offscreen`, `QT_QPA_FONTDIR=C:/Windows/Fonts`,
  then `python -m unittest discover -s tests`.
- Releases: bump the version in both `pyproject.toml` and `src/mediarenamer/__init__.py`,
  run `python tools/build_installer.py`, push, then `gh release create` only after the
  owner explicitly approves publishing.
