# Privacy

Applies to both editions of Forecast Studio: the desktop application (Windows package, Microsoft Store package, or
run from source) and the browser page <https://michelecedolin.com/forecast-studio>.

**No data collection.** Forecast Studio has no accounts, no telemetry, no analytics, no advertising and no crash
reporting. It sends nothing about you, your computer or your data to the author or to anyone else.

**Your data stays on your device.** Datasets you open (`.tsf`, Excel, CSV) and every result are processed on your
computer or phone. The desktop application serves its interface on `127.0.0.1`, reachable from this computer only,
and writes runs and uploads to its own folder (or `%LOCALAPPDATA%\ForecastStudio` for a Store installation). The
browser page computes with WebAssembly inside the browser; files you choose are never uploaded.

**Network requests happen only when you ask for them.** When you choose *Live data*, the application requests the
series you selected from that open source, and only from it:

| Source | Address |
|:--|:--|
| ECB reference exchange rates (via Frankfurter) | `api.frankfurter.dev` |
| CoinGecko | `api.coingecko.com` |
| World Bank | `api.worldbank.org` |
| Eurostat | `ec.europa.eu` |
| A CSV file from a web address | the address you type |

Those services receive the request as any website visit would (your IP address and the requested series) and handle
it under their own privacy policies. Links in the interface (dataset records on Zenodo, the project on GitHub) open
only when you click them.

**Contact.** Questions: open an issue at <https://github.com/MicheleCedolin/forecast-studio/issues>.
