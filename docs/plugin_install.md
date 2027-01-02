# Plugin Installation

External Pulsarity plugins are standard Python packages exposing a
`pulsarity.plugins` entry point.

## Installing Plugins

Install plugins into the same Python environment as `pulsarity` from PyPI, a
GitHub repository, or a local checkout using `pip` (or `uv pip`):

```bash
# From PyPI
pip install pulsarity-some-plugin

# Directly from a GitHub repository
pip install git+https://github.com/<org>/<repo>.git

# Local editable checkout
pip install -e /path/to/plugin
```

Verify discovered plugins and compatibility from the CLI:

```bash
pulsarity plugin list
```

## Safe Mode & Recovery

If a newly installed plugin prevents startup or causes issues, start Pulsarity
in safe mode without loading any external plugins:

```bash
pulsarity --no-plugins
```

> [!NOTE]
> An in-app community plugin browser and installer (supporting one-click PyPI
> and GitHub installs plus UI enable/disable toggles) is planned for a follow-up
> release.

## See also

-   [External Plugins & Lifecycle](plugin_dev/plugin.md)
-   [Plugin Development](plugin_dev/index.md)
