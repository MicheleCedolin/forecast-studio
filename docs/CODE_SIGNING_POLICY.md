# Code signing policy

**Status (30 November 2026):** an application to the SignPath Foundation's free code signing programme for open source
projects is in preparation. Until it is approved, the Windows packages (releases up to v0.1.1) are unsigned and
Windows SmartScreen may warn when they are first started. Once signing is set up, this page applies to every release.

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by
[SignPath Foundation](https://signpath.org/).

## What is signed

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
