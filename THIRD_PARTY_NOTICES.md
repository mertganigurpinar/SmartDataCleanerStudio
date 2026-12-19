# Third-party notices / Üçüncü taraf bildirimleri

The application code is licensed under GPL-3.0-only. The bundled libraries retain their respective licenses. Windows builds include license, copyright, and notice files supplied by the installed packages in `licenses/`. The same texts accompany the executable in the matching source ZIP. The dependency versions used for the build are recorded in [requirements.txt](requirements.txt) and [requirements-build.txt](requirements-build.txt).

Uygulama kodu GPL-3.0-only lisansıyla sunulur. Paketlenen kütüphanelerin kendi lisansları geçerlidir. Windows derlemesi, kurulu paketlerin lisans ve telif metinlerini `licenses/` altında içerir. Aynı metinler EXE ile birlikte paylaşılan kaynak ZIP’inde de bulunur. Kullanılan paket sürümleri [requirements.txt](requirements.txt) ve [requirements-build.txt](requirements-build.txt) dosyalarında kayıtlıdır.

## Source downloads / Kaynak indirmeleri

| Component / Bileşen | Version / Sürüm | Source and license information / Kaynak ve lisans |
| --- | --- | --- |
| Smart Data Cleaner Studio | Matching release / Aynı sürüm | `SmartDataCleanerStudio-Source.zip` in **Assets** · [GPL-3.0-only](LICENSE) |
| PyQt6 | 6.12.0 | [Source tarball](https://files.pythonhosted.org/packages/8b/77/73ae0fd2ce7915ce87269743fd11f14f009b8db60a58759afc1c402327f2/pyqt6-6.12.0.tar.gz) · [Riverbank GPL information](https://www.riverbankcomputing.com/software/pyqt) |
| Qt from PyQt6-Qt6 | 6.12.0 | [Qt source tarball](https://download.qt.io/archive/qt/6.12/6.12.0/single/qt-everywhere-src-6.12.0.tar.xz) · [Qt licenses and obligations](https://www.qt.io/development/open-source-lgpl-obligations) |
| PyQt6-sip | 13.13.0 | [PyPI source distribution](https://pypi.org/project/PyQt6-sip/13.13.0/#files) |
| CPython in the Windows release | 3.12.6 | [Python source distribution](https://www.python.org/downloads/release/python-3126/#files) |
| PyInstaller | 6.22.3 | [Source distribution](https://pypi.org/project/pyinstaller/6.22.3/#files) · [Bootloader exception](https://pyinstaller.org/en/stable/license.html) |
| NumPy | 2.5.5 | [Source distribution](https://pypi.org/project/numpy/2.5.5/#files) · [OpenBLAS build package](https://pypi.org/project/scipy-openblas64/0.3.34.237.2/) |
| SciPy | 1.18.1 | [Source distribution](https://pypi.org/project/scipy/1.18.1/#files) · [OpenBLAS wheel build sources](https://github.com/MacPython/openblas-libs) · [GCC 15.2 runtime sources](https://gcc.gnu.org/releases.html) |

The license texts supplied with the NumPy and SciPy wheels include their bundled OpenBLAS and GCC runtime notices. For other pinned dependencies, use their exact version on PyPI and the copyright and notice files included in `licenses/`.

NumPy ve SciPy paketlerinden alınan lisans metinleri, bu paketlerdeki OpenBLAS ve GCC çalışma zamanı bildirimlerini de içerir. Diğer bağımlılıkların kaynakları için PyPI’de ilgili sürümü ve `licenses/` altındaki telif bildirimlerini kullanın.

## Rebuilding the Windows executable / Windows EXE’sini yeniden derleme

From the extracted source archive on Windows x64 with Python 3.12, run `.uild.ps1 -Portable` in PowerShell. The script installs the pinned packages, runs the tests, and writes `disteleaseSmartDataCleanerStudio-Portable.exe`. Build switches and the packaging inputs are in [build.ps1](build.ps1) and [SmartDataCleanerStudio.spec](SmartDataCleanerStudio.spec).

Windows x64 ve Python 3.12 kullanarak kaynak arşivinin açıldığı klasörde PowerShell ile `.uild.ps1 -Portable` çalıştırın. Betik sabitlenmiş bağımlılıkları kurar, testleri çalıştırır ve `disteleaseSmartDataCleanerStudio-Portable.exe` dosyasını üretir.

To rebuild with modified Qt libraries, use a compatible x64 Windows build of Qt 6.12.0 and the [Qt Windows source-build instructions](https://doc.qt.io/qt-6/windows-building.html). Install the project dependencies into a separate Python environment, replace the relevant Qt libraries and plugins under its `Lib/site-packages/PyQt6/Qt6` directory, and rebuild using `.uild.ps1 -Portable -UseCurrentEnvironment -Python <path-to-that-python.exe>`. Maintain the same Qt ABI for the PyQt6 bindings or rebuild the bindings from the matching PyQt6 source distribution. The app has no code-signature check that prevents running a rebuilt package.

Değiştirilmiş Qt kitaplıklarıyla paket oluşturmak için Qt 6.12.0’ı [Windows kaynak derleme kılavuzuyla](https://doc.qt.io/qt-6/windows-building.html) uyumlu x64 olarak derleyin. Bağımlılıkları ayrı bir Python ortamına kurun. O ortamdaki `Lib/site-packages/PyQt6/Qt6` altında ilgili Qt kitaplıklarını ve eklentilerini değiştirip `.uild.ps1 -Portable -UseCurrentEnvironment -Python <python.exe-yolu>` ile yeniden paketleyin. PyQt6 için aynı Qt ABI’sini kullanın veya PyQt6 bağlayıcılarını eşleşen kaynak sürümünden yeniden oluşturun. Uygulama, yeniden derlenen paketi engelleyen bir kod imzası denetimi uygulamaz.
