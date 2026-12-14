# Third-party components

The MIT license in this repository applies to original Nymrel bootstrap, tooling,
tests and documentation. It does not relicense an upstream engine or its assets.

| Component | Role | Upstream license/source |
| --- | --- | --- |
| Forgejo 15.0.13 | Independently downloaded Git/collaboration engine | GPL-3.0-or-later; [source](https://codeberg.org/forgejo/forgejo), [license information](https://forgejo.org/faq/#is-forgejo-licensed-under-the-gpl) |
| Git | Installed system dependency | GPL-2.0-only; [source and licensing](https://git-scm.com/about/free-and-open-source) |
| Woodpecker | Planned independent CI integration; not bundled | [Upstream source and license](https://github.com/woodpecker-ci/woodpecker) |

No Forgejo binary, third-party container filesystem, private runtime configuration,
or generated credential is committed to this repository. The downloader verifies
upstream artifacts and records their identity. Preserve applicable source, license
and attribution requirements when distributing upstream components separately or
building derivative packages.
