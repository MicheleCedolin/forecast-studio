Forecast Studio {version} (Windows, 64-bit)
=========================================

[TR] Python kurmadan calisir.
  1. Bu klasoru OneDrive disinda bir yere acin (ornek: C:\ForecastStudio).
  2. ForecastStudio.exe dosyasina cift tiklayin. Bir konsol penceresi ve tarayicida arayuz acilir.
     Ilk acilis 10-20 saniye surebilir.
  3. data\tsf klasorunde 10 MB'a kadar olan 28 veri kumesi hazirdir (M1, M3, M4 saatlik/haftalik/yillik, NN5,
     tourism, hospital, car parts, COVID deaths, FRED-MD, KDD Cup ...). Daha buyuk olanlar arayuzde "More datasets
     from the Monash archive" altinda kaynak baglantisiyla listelenir: .zip dosyasini indirip icindeki .tsf dosyasini
     data\tsf klasorune acin ve Refresh'e basin. Kendi dosyalarinizi arayuzden de yukleyebilirsiniz (Excel de olur).
  4. Sonuclar runs\ klasorune yazilir (tahminler, metrics.xlsx, manifest.json).
  5. Kapatmak icin arayuzdeki "Quit application" dugmesi ya da konsolda Ctrl+C.
  Windows "bilinmeyen yayimci" uyarisi verirse: "Daha fazla bilgi" -> "Yine de calistir".

[EN] Runs without installing Python.
  1. Unzip this folder outside OneDrive (for example C:\ForecastStudio).
  2. Double-click ForecastStudio.exe. A console window opens and the interface opens in your browser.
     The first start can take 10-20 seconds.
  3. The 28 catalogue datasets of at most 10 MB are ready in data\tsf (M1, M3, M4 hourly/weekly/yearly, NN5,
     tourism, hospital, car parts, COVID deaths, FRED-MD, KDD Cup, ...). The larger ones are listed in the interface
     under "More datasets from the Monash archive", each with a link to its source (Zenodo record, or this
     project's GitHub release for M5): download, unzip the .tsf into data\tsf and press Refresh.
     You can also upload your own .tsf (or Excel) file in the interface.
  4. Results are written to runs\ (forecasts, metrics.xlsx, manifest.json).
  5. To stop: the "Quit application" button in the interface, or Ctrl+C in the console.
  If Windows SmartScreen warns about an unknown publisher: "More info" -> "Run anyway".

Command line (same commands as `python -m tsfstudio`):
  ForecastStudio.exe run --dataset nn5_weekly --method theta
  ForecastStudio.exe run --file data\tsf\m1_monthly_dataset.tsf --method ets
  ForecastStudio.exe engines

Engines: this package contains the C++ engine only (all its local methods, pooled regression and LightGBM;
CatBoost is left out to keep the package small); the interface lists only the models it can run. The Python engine (statsforecast, deep learning) and the R engine work from a source installation:
see the README on GitHub (Installation). The R engine is also used here if R is installed on this computer
(Rscript on PATH).
[TR] Bu paket yalnizca C++ motorunu icerir. Python ve R motorlari icin kaynak kurulumu gerekir (GitHub README).
Licence: GNU GPL version 3 or later (LICENSE). Third-party code, data and fonts: NOTICE and licenses\.
[TR] Lisans: GNU GPL surum 3 veya sonrasi (LICENSE). Ucuncu taraf kod, veri ve yazi tipleri: NOTICE ve licenses\.
Source code and documentation: https://github.com/MicheleCedolin/forecast-studio
