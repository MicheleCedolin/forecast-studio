# Code signing policy

**Status (3 December 2026):** the Windows packages on the releases page are not code-signed, and no application for a
signing certificate is planned at present. Windows SmartScreen may therefore warn when a package is first started
("More info" → "Run anyway"). The edition in the
[Microsoft Store](https://apps.microsoft.com/detail/9MZMK7995VGT) is signed by Microsoft and installs without a warning.

The rest of this page describes the signing set-up that the build workflow supports. It is not in use: it applies only
if signing through the [SignPath Foundation](https://signpath.org/) is enabled later.

## What would be signed

- `ForecastStudio.exe` and `_internal\tsfstudio\native\tsfcore.dll` of the Windows package
  (`ForecastStudio-<version>-win64.zip` on the [releases page](https://github.com/MicheleCedolin/forecast-studio/releases)).
  Both are built from this repository by the GitHub Actions workflow `.github/workflows/windows-package.yml`, on
  GitHub's own Windows machines; nothing is built or signed on a personal computer.
- The signing request is made by that workflow only for a published release (signing policy `release-signing`);
  manual test builds use the `test-signing` policy, whose certificate is not trusted by Windows.
- Third-party files in the package (the Python runtime, NumPy, SciPy, pandas, LightGBM's `lib_lightgbm.dll`, the
  Microsoft C/C++ runtime) are not signed by this project; they keep the signature of their publisher or none. Every
  package lists all its executable files and their signatures in `BINARIES.txt`.
- The Microsoft Store package (MSIX) is signed by Microsoft when it is published in the Store, not by SignPath.

## Team roles

| Role | Members |
|:--|:--|
| Author, committer and reviewer | [Michele Cedolin](https://github.com/MicheleCedolin) |
| Approver (each signing request of a release) | [Michele Cedolin](https://github.com/MicheleCedolin) |

All members use multi-factor authentication for GitHub and SignPath. Changes reach the `main` branch through pull
requests whose tests (`.github/workflows/tests.yml`) must pass.

## Privacy

This program will not transfer any information to other networked systems unless specifically requested by the user
or the person installing or operating it. See [PRIVACY.md](PRIVACY.md) for the details: the only network requests
are the live-data sources a user chooses in the interface.

## Licence

Forecast Studio is free software under the GNU General Public License v3.0 (`LICENSE`); the licences of the code it
translates or includes are listed in `NOTICE`.
