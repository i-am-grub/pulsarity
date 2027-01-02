# Plugin Development

Pulsarity allows for the ability to add features through plugins. The detailed
documentation of the submodules forming the API can be found here:

Import plugin APIs from `pulsarity.api.database`, `pulsarity.api.events`,
`pulsarity.api.fields`, `pulsarity.api.localization`, `pulsarity.api.mdns`,
`pulsarity.api.permissions`, `pulsarity.api.plugin`, `pulsarity.api.ruleset`,
`pulsarity.api.testing`, `pulsarity.api.timing`, `pulsarity.api.ui`, and
`pulsarity.api.utils`.

```{eval-rst}
.. autosummary::
   :toctree: _autosummary
   :template: custom-mod-template.rst
   :recursive:

   pulsarity
```

Examples for how to use each of the API submodules can be found here:

```{toctree}
:maxdepth: 1
:glob:

*
```

## Offline CLI Docs & Agent Skill

Clean Markdown versions of these plugin guides and a version-matched Agent
Skill (`pulsarity-plugin-dev`) ship inside the `pulsarity` package:

```bash
pulsarity docs
pulsarity docs <topic>
pulsarity docs --all
pulsarity skill show
pulsarity skill install
pulsarity skill check
```
