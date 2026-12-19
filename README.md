# Smart Data Cleaner Studio

[English](#english) · [Türkçe](#türkçe)

[GPL-3.0-only](LICENSE)

## English

Smart Data Cleaner Studio is a Windows desktop application for preparing and exploring data. Import files and database tables, inspect missing values and distributions, clean datasets with a reviewable history, and combine tables using SQL. Export cleaned data, charts, and analysis reports or reuse your cleaning workflow on other datasets.

### Download for Windows

Open the latest release in the repository’s **Releases** section and download `SmartDataCleanerStudio-Portable.exe` from **Assets**. Run it directly on 64-bit Windows without installing Python or the application. The first launch may take a moment while the app extracts its bundled files to a temporary folder.

### What you can do

Choose **Türkçe** or **English** in the top bar to switch the interface immediately. Open tables and cleaning history stay in place. Your preference is saved for the next launch.

| Task | How the app helps |
| --- | --- |
| Import from multiple sources | Preview CSV, Excel, JSON, JSON Lines, Parquet, and SQLite data. Choose the delimiter and encoding for CSV files or the worksheet for Excel files. Import codes such as `00123`, `NA`, `NULL`, and `N/A` as text to preserve them as written. |
| Select data with SQL | Open SQLite and MySQL dumps. Use `JOIN` to combine workspace tables or query the active dataset as `veri`. |
| Inspect data quality | Search and sort the table. Use column profiles to inspect missing values, summary statistics, and distributions. Compare numeric columns with Pearson and Spearman correlations. |
| Review cleaning changes | Handle duplicates, extra whitespace, constant columns, missing values, and outliers. The constant-column rule removes a column only when every cell is filled and has the same value. Preview the impact before removing rows or columns. |
| Reuse your workflow | Undo the latest step, save steps as a JSON recipe, or generate a standalone Python script. Choose which feature columns KNN imputation uses. |
| Share your results | Export cleaned data as CSV or XLSX, analysis reports as HTML, and charts as PNG. XLSX exports write integers with 16 or more digits as text to preserve every digit. |

To try the workflow, choose **Data → Open sample data**. This opens [sample_data.csv](sample_data.csv).

- In **Data**, search the table, click a column heading to sort it, or choose **Clean** to apply a cleaning step. Use **Undo** to undo the latest step. Open **History** to review steps, save or apply a JSON recipe, or generate a Python script.
- In **Analysis**, read a short interpretation of the table and selected column. The app counts equivalent dates written in different formats as one value. Double-click a column to open its distribution chart and commentary. Hover over a label or a correlation cell to see the full names. The HTML analysis report includes table and column commentary and a Pearson correlation summary.
- In **Tables and SQL**, switch between open tables, run SQL queries, and inspect results. Choose **Open in Data** to edit the selected table.

### Working with SQL

- **SQLite files** (`.db`, `.sqlite`, `.sqlite3`) let you select a table or view or preview the result of a single read-only query.
- **SQL files** (`.sql`) automatically detect SQLite and MySQL data dumps. MySQL support covers UTF-8 dumps with `CREATE TABLE` and literal `INSERT INTO … VALUES` statements. If the dump contains routines, export only the table structure and data. For a SQLite query file, choose the database it should run against.
- For **MySQL dumps with multiple tables**, check the tables you want to open or click **Select all** in the import dialog. Once you have checked tables, you can use **Table to preview** to inspect another table and keep your selection. The app opens the checked tables in separate tabs in one operation. To add tables later, choose **More → Open a table from this file**.
- **Query the open dataset** from **Tables and SQL → Query this table**. Try `SELECT * FROM veri LIMIT 100;`. The result is an undoable step that can be replayed from a JSON recipe or a generated Python script.
- **Join multiple tables** by opening them together from a dump or separately with **Add file**. Choose **Tables and SQL → Query across tables** and reference the tab names shown in the SQL editor sidebar. The result opens in a new tab, and the source tables keep their data and cleaning history. This page shows the first 50 rows. Choose **Open in Data** to view the full table.

#### Join tables from a MySQL dump

1. Open [mysql_sales.sql](workspace_examples/mysql_sales.sql). Click **Select all** and **Open 2 tables**.
2. Open **Tables and SQL → Query across tables** and paste the query below.
3. Choose **Preview** to check the result. Select **Run query** to open it in a new tab named `sorgu_sonucu`.

```sql
SELECT m.ad, s.siparis_id, s.tutar
FROM musteriler AS m
LEFT JOIN siparisler AS s ON s.musteri_id = m.musteri_id
ORDER BY m.musteri_id, s.siparis_id;
```

The `LEFT JOIN` returns four rows, including Ece, who has no order. Her order fields are empty. Large integer IDs retain their exact values in result columns with missing entries. Replacing `LEFT JOIN` with `INNER JOIN` returns only the three matching rows. Workspace queries use SQLite syntax for tables imported from MySQL data dumps.

After running **Preview**, open **JOIN summary** to see unmatched source rows on each side and keys with more than one match per source row. In this example, customer `3` has no order and customer `1` matches two orders. Counts use all source rows before `WHERE` and `LIMIT`, and up to 20 keys are listed per side. The summary supports one JOIN between two open tables using `USING` or `ON` with column equalities joined by `AND`.

With no tables open, choose **Tables and SQL → Open multi-table sample** to load [customers.csv](workspace_examples/customers.csv) and [orders.csv](workspace_examples/orders.csv). Run the prepared query in **Query across tables** to see order counts and totals by customer. You can clean the result and save it as CSV or Excel.

In the SQL editor, choose **Preview** to inspect the first 50 result rows. Double-click a table or column in the sidebar to insert its SQL name. **Save SQL…** saves the query for later use. **Run query** applies the full result to the current workflow.

JSON files may contain a single record object or an array of records. JSON Lines is supported through `.jsonl` and `.ndjson` files.

### Run from source

Use Windows and Python 3.12. Run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

### Test and build

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\build.ps1 -Portable
```

The build script uses pinned package versions, runs the tests, and writes the single-file Windows app to `dist\release\SmartDataCleanerStudio-Portable.exe`. Use `-Both` to also create the app folder at `dist\release\SmartDataCleanerStudio\`. GitHub Actions publishes the portable EXE as the **SmartDataCleanerStudio-Windows** build artifact. Attach the EXE to a GitHub release under **Assets** to distribute it.

Run `benchmark.py` on generated data to measure table search, correlation, and export times.

### License and Windows distribution

Smart Data Cleaner Studio source code is licensed under **GPL-3.0-only**. See [LICENSE](LICENSE) for the complete license text. PyQt6, Qt, and other dependencies in the Windows package retain their own terms. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for their notices and source links.

The Windows release includes `SmartDataCleanerStudio-Portable.exe` and the corresponding `SmartDataCleanerStudio-Source.zip` in its Assets list. The source archive includes the app code, build scripts, bundled license texts, and the PyQt6 source archive. See [RELEASE_NOTES.md](RELEASE_NOTES.md) for the release details. When redistributing the executable, keep the corresponding sources accessible for the duration of distribution. [GPL v3, section 6](LICENSE) · [Riverbank PyQt licensing](https://riverbankcomputing.com/commercial/pyqt)

## Türkçe

Smart Data Cleaner Studio, verileri hazırlamak ve keşfetmek için kullanılan bir Windows masaüstü uygulamasıdır. Dosyaları ve veritabanı tablolarını açabilir, eksik değerleri ve dağılımları inceleyebilir, temizleme adımlarını geçmişten takip edebilir ve tabloları SQL ile birleştirebilirsiniz. Temizlenmiş verileri, grafikleri ve analiz raporlarını dışa aktarabilir veya temizleme adımlarınızı başka veri setlerinde tekrar kullanabilirsiniz.

### Windows için indir

Deponun **Releases** bölümünde son sürümü açın ve **Assets** listesinden `SmartDataCleanerStudio-Portable.exe` dosyasını indirin. Dosyayı 64 bit Windows üzerinde Python veya uygulama kurulumu yapmadan doğrudan çalıştırabilirsiniz. İlk açılışta uygulama dosyalarını geçici bir klasöre çıkardığı için açılış biraz sürebilir.

### Neler yapabilirsiniz?

Üst çubuktan **Türkçe** veya **English** seçerek arayüz dilini anında değiştirebilirsiniz. Açık tablolar ve temizleme geçmişi korunur. Seçiminiz bir sonraki açılış için kaydedilir.

| İşlem | Uygulamadaki karşılığı |
| --- | --- |
| Farklı kaynakları açma | CSV, Excel, JSON, JSON Lines, Parquet ve SQLite verilerini önizleyin. CSV için ayraç ve kodlamayı, Excel için çalışma sayfasını seçin. `00123`, `NA`, `NULL` ve `N/A` gibi kodları korumak için ilgili sütunu **Metin** olarak işaretleyin. |
| SQL ile veri seçme | SQLite ve MySQL dökümlerini açın. Çalışma alanındaki tabloları `JOIN` ile birleştirin veya tek tabloya `veri` adıyla sorgu uygulayın. |
| Veri kalitesini inceleme | Tabloda arayın ve sıralayın. Sütun profillerinde eksik değerleri, özet istatistikleri ve dağılımları inceleyin. Sayısal sütunları Pearson ve Spearman korelasyonlarıyla karşılaştırın. |
| Veriyi kontrollü biçimde temizleme | Tekrar eden satırları, gereksiz boşlukları, sabit sütunları, eksik değerleri ve aykırı değerleri işleyin. Sabit sütun temizliği ancak bütün hücreler dolu ve birbiriyle aynı olduğunda sütunu kaldırır. Satır veya sütun kaldırmadan önce işlemin etkisini görün. |
| İşlemleri tekrarlama | İşlem geçmişinden son adımı geri alın, adımları JSON şablonu olarak kaydedin veya bağımsız bir Python betiği oluşturun. KNN ile doldurmada kullanılacak özellik sütunlarını seçebilirsiniz. |
| Sonucu paylaşma | Temiz veriyi CSV veya XLSX olarak kaydedin. XLSX çıktısında 16 ve üzeri basamaklı tam sayılar, rakamlarını korumak için metin olarak yazılır. Analiz raporunu HTML, grafikleri PNG olarak dışa aktarın. |

İlk deneme için **Veri → Örnek veriyi aç** yolunu izleyin. Bu düğme [sample_data.csv](sample_data.csv) dosyasını açar.

- **Veri** sayfasında tabloda arayın, sütun başlıklarına tıklayarak sıralayın ve **Temizle** ile işlem seçin. **Geri al** son işlemi geri alır. **Geçmiş** bölümünden temizleme adımlarını görebilir, JSON şablonu kaydedip uygulayabilir veya Python betiği oluşturabilirsiniz.
- **Analiz** sayfasında tablonun ve seçili sütunun kısa yorumunu okuyun. Farklı biçimlerde yazılmış aynı tarih değerleri analizde bir kez sayılır. Bir sütuna çift tıklayarak yorumlu dağılım grafiğini açın. Uzun etiketlerin tam adını görmek için etikete veya korelasyon hücresine fareyle gelin. HTML analiz raporu tablo ve sütun yorumlarıyla Pearson korelasyon özetini içerir.
- **Tablolar ve SQL** sayfasında açık tablolar arasında geçiş yapın, SQL sorgusu çalıştırın ve sonuçları inceleyin. **Veri sayfasında aç** düğmesiyle seçili tabloyu düzenlemeye geçin.

### SQL ile çalışma

- **SQLite dosyası** (`.db`, `.sqlite`, `.sqlite3`) açıldığında bir tablo veya görünüm seçin. SQL alanına tek bir salt okunur sorgu yazarak sonucu önizleyebilirsiniz.
- **SQL dosyası** (`.sql`) açıldığında SQLite veya MySQL veri dökümü otomatik algılanır. MySQL desteği UTF-8 kodlu `CREATE TABLE` ve sabit değerli `INSERT INTO … VALUES` dökümlerini kapsar. Dosya çalıştırılabilir yordamlar içeriyorsa dışa aktarırken yalnızca tablo yapısını ve veriyi seçin. Bir SQLite sorgu dosyası için **SQLite veritabanı seç…** ile kaynak veritabanını belirtin.
- **Çok tablolu MySQL dökümlerinde** içe aktarma ekranından açmak istediğiniz tabloları işaretleyin veya **Tümünü seç** düğmesini kullanın. Tabloları işaretledikten sonra **Önizlenecek tablo** alanından seçiminizi kaybetmeden başka bir tabloya bakabilirsiniz. Seçilen tablolar tek işlemde ayrı sekmelere eklenir. Sonradan tablo eklemek için **Diğer → Bu dosyadan tablo aç** seçeneğini kullanın.
- **Açık tabloda sorgu** için **Tablolar ve SQL → Bu tabloda SQL** yolunu kullanın. Örneğin `SELECT * FROM veri LIMIT 100;` yazın. Sonuç geri alınabilir bir işlem olarak kaydedilir ve JSON şablonunda veya üretilen Python betiğinde tekrar çalıştırılabilir.
- **Birden fazla tabloyu birleştirmek** için tabloları tek dosyadan topluca veya **Dosya ekle** ile ayrı ayrı açın. **Tablolar ve SQL → Tablolar arası SQL** yolunu izleyin ve sorguda SQL editörünün solunda gösterilen sekme adlarını kullanın. Sonuç yeni bir sekmede açılır ve kaynak tablolar kendi veri ve işlem geçmişlerini korur. Sayfada seçili tablonun ilk 50 satırı gösterilir. Tümüne **Veri sayfasında aç** düğmesiyle ulaşabilirsiniz.

#### MySQL tablolarıyla JOIN örneği

1. [mysql_sales.sql](workspace_examples/mysql_sales.sql) dosyasını açın. **Tümünü seç** ve **2 tablo aç** düğmelerine basın.
2. **Tablolar ve SQL → Tablolar arası SQL** ekranına aşağıdaki sorguyu yapıştırın.
3. **Önizle** ile sonucu kontrol edin. **Sorguyu çalıştır** ile sonucu `sorgu_sonucu` sekmesinde açın.

```sql
SELECT m.ad, s.siparis_id, s.tutar
FROM musteriler AS m
LEFT JOIN siparisler AS s ON s.musteri_id = m.musteri_id
ORDER BY m.musteri_id, s.siparis_id;
```

Bu sorgu dört satır döndürür. Siparişi olmayan Ece de görünür ve sipariş alanları boş kalır. Boş değer de içeren sütunlarda büyük tam sayı kimlikleri bütün basamaklarını korur. Aynı sorguyu `INNER JOIN` ile çalıştırdığınızda siparişi olan müşterilere ait üç satır gelir. MySQL dökümlerinden açılan tablolar üzerindeki çalışma alanı sorguları SQLite SQL sözdizimini kullanır.

**Önizle → JOIN özeti** sekmesinde iki taraftaki eşleşmeyen kaynak satırları ve satır başına birden çok eşleşme üreten anahtarları görebilirsiniz. Bu örnekte müşteri `3` eşleşmez ve müşteri `1` iki siparişle eşleşir. Sayılar tüm kaynak tablolar üzerinden, `WHERE` ve `LIMIT` öncesinde hesaplanır. Liste her taraf için en fazla 20 anahtar gösterir. Özet, iki açık tablo arasındaki tek bir JOIN’i destekler. Koşul için `USING` veya `AND` ile bağlanmış sütun eşitlikleri içeren `ON` kullanılabilir.

Açık tablo yokken **Tablolar ve SQL → Çok tablolu örneği aç** yoluyla [customers.csv](workspace_examples/customers.csv) ve [orders.csv](workspace_examples/orders.csv) dosyalarını yükleyin. **Tablolar arası SQL** ekranındaki hazır sorguyu çalıştırarak müşteriye göre sipariş sayısını ve toplam tutarı görebilirsiniz. Sonuç tablosunu temizleyebilir ve CSV ya da Excel olarak kaydedebilirsiniz.

SQL editöründe **Önizle** ile sorgu sonucunun ilk 50 satırını görün. Sol panelden tablo veya sütun adına çift tıklayarak SQL metnine ekleyin. **SQL kaydet…** sorguyu yeniden kullanmak üzere dosyaya yazar. **Sorguyu çalıştır** sorgunun tamamını mevcut iş akışına uygular.

JSON dosyaları bir kayıt nesnesi veya kayıt dizisi içerebilir. JSON Lines için `.jsonl` ve `.ndjson` uzantıları desteklenir.

### Kaynaktan çalıştırma

Windows ve Python 3.12 gerekir. Aşağıdaki komutları deponun kökünde PowerShell ile çalıştırın.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

### Test ve paket oluşturma

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\build.ps1 -Portable
```

Derleme betiği sabitlenmiş paket sürümlerini kullanır, testleri çalıştırır ve tek dosyalık Windows uygulamasını `dist\release\SmartDataCleanerStudio-Portable.exe` konumuna yazar. `-Both` seçeneği ayrıca `dist\release\SmartDataCleanerStudio\` klasör paketini oluşturur. GitHub Actions, taşınabilir EXE’yi **SmartDataCleanerStudio-Windows** derleme çıktısı olarak üretir. Paylaşmak için bu EXE’yi GitHub sürümünün **Assets** listesine ekleyin.

Arama, korelasyon ve dışa aktarma sürelerini ölçmek için `benchmark.py` betiğini çalıştırabilirsiniz. Betik test verisini kendisi üretir.

### Lisans ve Windows dağıtımı

Smart Data Cleaner Studio’nun kaynak kodu **GPL-3.0-only** lisansıyla sunulur. Tam lisans metni [LICENSE](LICENSE) dosyasındadır. Windows paketindeki PyQt6, Qt ve diğer bağımlılıkların kendi lisansları ve kaynak bağlantıları [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) dosyasında belirtilir.

Windows sürümünün Assets bölümünde `SmartDataCleanerStudio-Portable.exe` ile aynı derlemeye ait `SmartDataCleanerStudio-Source.zip` dosyası birlikte sunulur. Kaynak arşivi uygulama kodunu, derleme betiklerini, lisans metinlerini ve PyQt6 kaynak arşivini içerir. Sürüm ayrıntıları için [RELEASE_NOTES.md](RELEASE_NOTES.md) dosyasına bakabilirsiniz. EXE’yi yeniden dağıtırken dağıtım süresi boyunca ilgili kaynaklara erişimi koruyun. [GPL v3, bölüm 6](LICENSE) · [Riverbank PyQt lisans bilgileri](https://riverbankcomputing.com/commercial/pyqt)
