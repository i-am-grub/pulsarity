# Pulsarity Localization

Localization for the Pulsarity project.

-   **Workspace member:** Managed as a separate `uv` workspace package
    (`pulsarity-localization`) with intentionally unpinned dependencies in
    `localization/pyproject.toml` for compatibility across Pulsarity versions.
-   **Pack layout:** Locale files live in
    `src/pulsarity_localization/locals/<key>.json` and contain `messages` and
    `pluralization` string maps.
-   **Default/fallback locale (`en-us`):** `en-us.json` is the canonical
    default and fallback pack. Any time a new `messages` or `pluralization` key
    is introduced—whether in the frontend or in another locale file—an `en-us`
    entry must also be added to `en-us.json`.
-   **Versioning:** Managed via `localization-v*` git tags.
-   **License:** Licensed under the MIT License.