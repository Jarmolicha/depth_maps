# Depth Map Generation – Monocular Depth Estimation & 3D Reconstruction

Projekt realizowany w ramach przedmiotu akademickiego, obejmujący generowanie i ewaluację map głębi z pojedynczych obrazów (MDE – *Monocular Depth Estimation*) dla danych z mobilnego systemu SLAM oraz rekonstrukcję sceny 3D.

**Spis treści:** [Cel i zakres](#cel-i-zakres-projektu) · [Schemat](#schemat-przetwarzania) · [Wyniki](#wyniki-ewaluacji-względem-gt-258-klatek) · [Wizualizacje](#wizualizacje) · [Struktura repo](#struktura-repozytorium) · [Instalacja i uruchomienie](#instalacja-i-uruchomienie) · [Opis metod](#opis-metod) · [Ograniczenia](#ograniczenia-i-dalsze-kroki)

---

## Cel i zakres projektu

Porównujemy kilka metod estymacji głębi dla obrazów ze stereokamery i oceniamy je względem referencyjnych map głębi (GT):

* **4 sieci MDE** (modele ONNX, ONNX Runtime): UniDepth V2, Depth Pro, Depth Anything V2 (`vitl_indoor_dynamic`) oraz Metric3D (ConvNeXt large),
* **SGBM** (OpenCV) – głębia z pary stereo, używana jako referencja skali,
* **liniowa korekcja skali** map z sieci względem SGBM (bez użycia GT),
* **ewaluacja względem GT**: MAE, RMSE, mediana błędu, AbsRel, $\delta < 1.25$ oraz wykres ECDF błędu,
* **chmury punktów** generowane z map głębi oraz kolorowe wizualizacje porównawcze.

**Dane:** 4 sekwencje (`2026_04_07-14_05_46`, `2026_04_07-14_24_22`, `2026_04_07-14_24_55`, `2026_04_07-14_27_44`), łącznie **258 klatek** (61 / 51 / 62 / 84). Obrazy stereo po rektyfikacji mają rozmiar 1280×960 px (ogniskowa ok. 556,3 px, baza stereo ok. 0,304 m). Referencją są mapy głębi GT (float32, w metrach), dopasowywane do klatek po znaczniku czasu. Wszystkie metody liczone są w tym samym oknie ROI (`rows=[34, 918]`, `cols=[88, 1270]`), bo obrazy po rektyfikacji mają czarne marginesy.

---

## Schemat przetwarzania

```text
obrazy lewe  ──► 01_run_mde.py ──────────► mapy MDE: unidepth, depth_pro, depth_anything, metric3d
obrazy L + R ──► 03_sgbm.py ─────────────► mapa SGBM (półgęsta; referencja skali)
MDE + SGBM   ──► 04_scale_correction.py ─► mapy skorygowane: <metoda>_corr
mapy + GT    ──► 06_evaluate_depth.py ───► metryki i wykres ECDF (results/)
mapy         ──► 02_point_clouds.py ─────► chmury punktów .ply
mapy (+ GT)  ──► 07_compare_depth_maps.py► kolorowe plansze porównawcze
```

Wszystkie mapy zapisywane są jako 32-bitowe `.tiff` w metrach w `outputs/depth_maps/<metoda>/<sekwencja>/`.

---

## Wyniki ewaluacji względem GT (258 klatek)

Ewaluację przeprowadzono na pełnym zbiorze 4 sekwencji (**258 klatek**, **265 496 690** ważnych pikseli w ROI i zakresie głębi `0,4–7,0 m` z `config.yaml`). Pary „surowa sieć → po korekcji skali” są w kolejnych wierszach.

| Metoda | Klatki | Ważne piksele | MAE [m] | RMSE [m] | Mediana błędu [m] | AbsRel | $\delta < 1.25$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `unidepth` | 258 | 265 496 690 | 0,1800 | 0,2886 | 0,098 | 0,0709 | 93,76% |
| **`unidepth_corr`** | 258 | 265 496 690 | **0,0463** | **0,0770** | 0,031 | 0,0189 | **99,82%** |
| `depth_pro` | 258 | 265 496 690 | 0,3122 | 0,4438 | 0,214 | 0,1155 | 89,01% |
| **`depth_pro_corr`** | 258 | 265 496 690 | **0,0689** | **0,1275** | 0,042 | 0,0291 | **97,90%** |
| `depth_anything` | 258 | 265 496 690 | 2,1199 | 2,2171 | 1,987 | 0,8051 | 0,00% |
| **`depth_anything_corr`** | 258 | 265 496 690 | **0,0628** | **0,0926** | 0,044 | 0,0252 | **99,82%** |
| `sgbm` (część pikseli) | 258 | 102 905 124 | 0,0504 | 0,1173 | 0,018 | 0,0167 | 99,58% |

Pełne zestawienie: [`results/metrics_summary.csv`](results/metrics_summary.csv), współczynniki korekcji: [`results/scale_correction_coefficients.csv`](results/scale_correction_coefficients.csv).

> **Metric3D:** mapy Metric3D porównano na razie jakościowo (sekcja [Wizualizacje](#wizualizacje)). Metryki względem GT dla `metric3d` nie są jeszcze w tabeli (metoda nie jest włączona w `evaluation.methods`).
>
> **SGBM** ma głębię tylko w ok. 39% pikseli ocenianych dla sieci, więc jego metryki liczone są na mniejszym zbiorze i nie należy porównywać ich wprost z metrykami sieci.

![ECDF błędu głębi](results/figures/ecdf_depth_error.png)

**Najważniejsze wnioski:**

1. **Bez korekcji skali** najlepszy jest UniDepth (MAE `0,18 m`, $\delta < 1.25 = 93,76\%$), następnie Depth Pro (MAE `0,31 m`). Depth Anything systematycznie zawyża odległości (MAE `2,12 m`, $\delta < 1.25 = 0\%$).
2. **Liniowa korekcja skali względem SGBM bardzo poprawia wszystkie sieci:** MAE spada o ok. 74% (UniDepth), 78% (Depth Pro) i 97% (Depth Anything). Po korekcji wszystkie trzy sieci mają MAE poniżej 7 cm i $\delta < 1.25 \geq 97,9\%$; kolejność: `unidepth_corr` (4,6 cm), `depth_anything_corr` (6,3 cm), `depth_pro_corr` (6,9 cm).
3. **SGBM jest bardzo dokładny tam, gdzie ma dane** (mediana błędu `1,8 cm`), ale jest metodą półgęstą. Skorygowane sieci dają głębię w każdym pikselu.
4. Współczynniki korekcji liczone są **wyłącznie z SGBM**; GT służy tylko do oceny (bez wycieku danych).

Szczegółowe omówienie: [surowe modele MDE](#surowe-modele-mde--wnioski) oraz [SGBM i korekcja skali](#sgbm-i-liniowa-korekcja-skali).

---

## Wizualizacje

Skrypt `scripts/07_compare_depth_maps.py` rysuje obok siebie zdjęcie wejściowe, mapy głębi czterech sieci i GT we wspólnej skali kolorów. Ciemnoszare obszary to piksele poza zakresem skali (tu `0,5–7,0 m`) lub bez danych (np. brak GT przy lewej krawędzi obrazu).

![Porównanie map głębi](results/depth_comparison/2026_04_07-14_05_46/left_1775563549_591399846_4models.png)

Obserwacje dla pokazanej klatki (`2026_04_07-14_05_46`, `left_1775563549_591399846`):

* **UniDepth** i **Depth Pro** najwierniej odtwarzają strukturę sceny (regał, meble) i rozkład odległości z GT. Depth Pro lokalnie zawyża głębię przy lewej części regału (ciemny obszar powyżej 7 m).
* **Depth Anything** zawyża odległości: znaczna część ściany z regałem wypada poza skalą (powyżej 7 m), co zgadza się z systematycznym zawyżeniem opisanym w wynikach.
* **Metric3D** daje gładką mapę bez wyraźnych detali: regał i meble zlewają się w plamy.

Poniżej zrzuty z CloudCompare chmur punktów wygenerowanych z map poszczególnych sieci (`scripts/02_point_clouds.py`), pliki w `results/CC_screenshot/`:

| UniDepth | Depth Pro |
| :---: | :---: |
| ![UniDepth](results/CC_screenshot/unidepth.jpg) | ![Depth Pro](results/CC_screenshot/depth_pro.jpg) |
| **Depth Anything** | **Metric3D** |
| ![Depth Anything](results/CC_screenshot/depth_anything.jpg) | ![Metric3D](results/CC_screenshot/metric3d.jpg) |

* Chmury **UniDepth** i **Depth Pro** zachowują strukturę pomieszczenia: widać siatkę półek regału, meble i sufit z oprawami oświetleniowymi. W chmurze Depth Pro brakuje punktów w środkowej części tylnej ściany.
* W chmurze **Depth Anything** tylna ściana niemal nie występuje, zostaje „rama” ścian bocznych, podłogi i sufitu. Prawdopodobnie punkty te wypadają poza limit głębi `point_clouds.max_depth_m` (7 m) przez zawyżone odległości.
* Chmura **Metric3D** jest gładką, „wybrzuszoną” bryłą bez detali: regał i meble nie są rozróżnialne.

Przykładowe wywołanie (domyślnie zapisuje do `results/figures/depth_comparison/<sekwencja>/`; gotowe przykłady z repo leżą w `results/depth_comparison/`):
```bash
python scripts/07_compare_depth_maps.py --seq 2026_04_07-14_05_46 --limit 5 --with-gt
```
Przydatne flagi: `--models <m1> <m2> ...`, `--frame-step N`, `--cmap turbo`, `--vmin/--vmax` (stała skala w metrach), `--no-rgb`, `--crop-roi`.

---

## Struktura repozytorium

```text
depth_maps/
├── config.yaml                  # Centralna konfiguracja ścieżek, ROI, modeli i ewaluacji
├── requirements.txt             # Zależności Pythona (bazowo CPU ONNX Runtime)
├── src/
│   ├── io_utils.py              # Wczytywanie YAML, parowanie timestampów, zapis/odczyt TIFF float32
│   ├── geometry.py              # Parametry kamery, mapa głębi -> chmura punktów, zapis PLY
│   ├── stereo.py                # Parametry stereo (baza), SGBM (OpenCV), paralaksa -> głębia
│   └── scale.py                 # Odporne dopasowanie liniowe i korekcja skali map głębi
├── scripts/
│   ├── 01_run_mde.py            # Inferencja modeli ONNX (UniDepth, Depth Pro, Depth Anything V2, Metric3D)
│   ├── 02_point_clouds.py       # Generowanie chmur punktów (.ply) z map głębi
│   ├── 03_sgbm.py               # Mapy głębi metodą SGBM z pary stereo (referencja do korekcji)
│   ├── 04_scale_correction.py   # Liniowa korekcja skali map z sieci na podstawie SGBM
│   ├── 06_evaluate_depth.py     # Ewaluacja względem GT i generowanie wykresu ECDF
│   └── 07_compare_depth_maps.py # Kolorowe plansze porównawcze map głębi (sieci + GT)
├── tests/                       # Testy jednostkowe SGBM i korekcji skali (pytest)
├── results/
│   ├── metrics_summary.csv      # Zbiorcza tabela metryk
│   ├── scale_correction_coefficients.csv  # Współczynniki korekcji skali (slope, intercept) dla klatek
│   ├── figures/
│   │   └── ecdf_depth_error.png # Wykres ECDF błędu głębi
│   ├── depth_comparison/        # Przykładowe plansze porównawcze map głębi (07_compare_depth_maps.py)
│   └── CC_screenshot/           # Zrzuty chmur punktów z CloudCompare
├── data/                        # [poza Git] Obrazy stereo, pozy, GT depth, chmura GT, camera_params.yaml
├── models/                      # [poza Git] Pliki wag .onnx
└── outputs/                     # [poza Git] Mapy głębi (.tiff, float32 w metrach) i chmury punktów (.ply)
```

---

## Instalacja i uruchomienie

Przetestowane na Pythonie 3.10 (Linux) i 3.12 (Windows).

### 1. Środowisko wirtualne
```bash
python -m venv .venv
.venv\Scripts\activate          # Windows (cmd); Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Opcjonalne przyspieszenie GPU (ONNX Runtime)
Domyślny `requirements.txt` instaluje wersję CPU. Aby uruchomić inferencję na GPU, odinstaluj bazowe `onnxruntime`, zainstaluj odpowiedni pakiet i ustaw `use_gpu: true` w `config.yaml`:

* **NVIDIA (CUDA):**
  ```bash
  pip uninstall -y onnxruntime
  pip install "onnxruntime-gpu[cuda,cudnn]"
  ```
  Uwaga: pakiety z CUDA 13 nie obsługują starszych kart (np. NVIDIA Quadro P3200, architektura Pascal). Model Depth Pro (fp16) nie uruchomił się na takiej karcie ani z CUDA 13, ani z CUDA 12 + cuDNN 9 (błąd `CUDNN_STATUS_EXECUTION_FAILED`), więc tam należy liczyć na CPU.

### 3. Przygotowanie danych i modeli
Pliki danych oraz wagi `.onnx` są wykluczone z Gita (`.gitignore`). Umieść je lokalnie zgodnie ze ścieżkami z `config.yaml`:
* zdjęcia stereo (`left_` / `right_`), pozy (`poses.txt`, `02_transformations_to_ground_truth/`), chmura GT (`.las`) i `camera_params.yaml` → w folderze `data/`,
* mapy głębi GT (`.tif`) → `data/gt_depth_maps/<sekwencja>/`,
* pliki `.onnx` (`unidepthv2.onnx`, `depth_anything_v2_vitl_indoor_dynamic.onnx`, `model_fp16.onnx` dla Depth Pro, `metric3d_convnext_large.onnx`) → w folderze `models/`.

### 4. Uruchomienie skryptów
Inferencja wybranego modelu (opcjonalnie z flagami `--seq <nazwa>` i `--limit <N>` do szybkich testów):
```bash
python scripts/01_run_mde.py --model unidepth
python scripts/01_run_mde.py --model depth_pro
python scripts/01_run_mde.py --model depth_anything
python scripts/01_run_mde.py --model metric3d
```
Dodatkowe flagi `01_run_mde.py`: `--frame-step N` (licz co N-tą klatkę każdej sekwencji; stosowane przed pozostałymi filtrami), `--skip-existing` (pomiń klatki, dla których mapa już istnieje – wznawianie przerwanej pracy) oraz `--max-seconds S` (zakończ po S sekundach, po dokończeniu bieżącej klatki). Depth Pro jest najcięższą siecią: na CPU ok. 75 s na klatkę (ok. 11 GB RAM), dlatego do ewaluacji można go policzyć na podzbiorze klatek, np. `--frame-step 5`.

Generowanie chmur punktów z map głębi wybranej metody (wynik w `outputs/point_clouds/<metoda>/<sekwencja>/*.ply`):
```bash
python scripts/02_point_clouds.py --method unidepth
python scripts/02_point_clouds.py --method depth_pro --seq 2026_04_07-14_05_46 --limit 5
```
Przydatne flagi: `--frame-step N` (co N-ta klatka), `--pixel-step N` (rozrzedzenie chmury), `--no-color`. Parametry kamery są czytane z pliku wskazanego w `paths.camera_params`; w razie potrzeby można je podać ręcznie: `--fx --fy --cx --cy`.

Mapy głębi metodą SGBM z pary stereo (wynik w `outputs/depth_maps/sgbm/<sekwencja>/`):
```bash
python scripts/03_sgbm.py
python scripts/03_sgbm.py --seq 2026_04_07-14_05_46 --limit 5   # szybki test
```
Ogniskowa i baza stereo są czytane z pliku `paths.camera_params`; w razie potrzeby można je podać ręcznie: `--fx <piksele> --baseline <metry>`. Parametry SGBM są w sekcji `sgbm` w `config.yaml` (`--mode hh` włącza wolniejszy, dokładniejszy tryb).

Liniowa korekcja skali map z sieci na podstawie SGBM (wynik w `outputs/depth_maps/<metoda>_corr/`, współczynniki w `results/scale_correction_coefficients.csv`):
```bash
python scripts/04_scale_correction.py
python scripts/04_scale_correction.py --method depth_anything --scope sequence
```

Ewaluacja wszystkich metod włączonych w `config.yaml` i aktualizacja wykresu ECDF:
```bash
python scripts/06_evaluate_depth.py
```
Dodatkowe flagi: `--methods <m1> <m2> ...` (tylko wybrane metody) i `--cache-dir <folder>` (zapamiętuje wynik każdej metody, więc przerwaną ewaluację można wznowić; po zmianie map usuń zawartość folderu). Gdy któraś metoda (np. Depth Pro) ma mapy tylko dla podzbioru klatek, flaga `--common-frames` ocenia wszystkie metody wyłącznie na klatkach wspólnych dla wszystkich metod, które mają jakiekolwiek mapy, dzięki czemu porównanie jest uczciwe. Skrypt wypisuje wtedy liczbę klatek wspólnych i liczbę klatek każdej metody.

**Odtworzenie wyników krok po kroku:** `01_run_mde.py` dla każdego modelu → `03_sgbm.py` → `04_scale_correction.py` → `06_evaluate_depth.py` (opcjonalnie `02_point_clouds.py` i `07_compare_depth_maps.py`).

### 5. Testy
```bash
pip install pytest
python -m pytest tests
```
Testy jednostkowe obejmują sztuczną parę stereo (SGBM), odporne dopasowanie liniowe i odczyt parametrów kamery.

---

## Opis metod

### Surowe modele MDE – wnioski

1. **Wpływ przycinania ROI (`rows=[34, 918]`, `cols=[88, 1270]`):** Obrazy wejściowe po ortorektyfikacji zawierają czarne marginesy. Wycięcie aktywnego ROI przed inferencją i wklejenie wyniku z powrotem w tablicę zer o pełnym rozmiarze obrazu zredukowało błąd MAE dla UniDepth niemal trzykrotnie (na próbce testowej z `0,1963 m` do `0,0716 m`), zachowując zgodność 1:1 z pikselami map GT.
2. **Skala metryczna bez korekcji:**
   * **UniDepth V2** osiąga najlepszą dokładność metryczną bez żadnej kalibracji zewnętrznej (połowa pikseli poniżej `9,8 cm` błędu, ponad 82% poniżej `30 cm`), ponieważ wewnętrznie estymuje parametry kamery.
   * **Depth Pro** poprawnie zachowuje skalę metryczną (ok. 66% pikseli poniżej `30 cm`, $\delta < 1.25 = 89,01\%$), wykazując jedynie niewielkie systematyczne przesunięcie skali względem kamery szerokokątnej SLAM.
   * **Depth Anything V2 (`vitl_indoor`)** bardzo dokładnie odwzorowuje geometrię sceny (korelacja liniowa z GT na poziomie `r > 0,995`), ale z uwagi na różnicę kąta widzenia (FOV) kamery SLAM względem zbioru treningowego systematycznie zawyża odległości (~1,77×). Wstępne testy dopasowania liniowego potwierdzają, że po korekcji skali (`slope * depth + intercept`) zarówno Depth Pro, jak i Depth Anything osiągają błędy rzędu kilku centymetrów — co bezpośrednio uzasadnia wdrożenie liniowej korekcji skali za pomocą SGBM.

**Metric3D** uruchamiany jest tym samym skryptem (`--model metric3d`) ze specjalnym przetwarzaniem: obraz po przycięciu do ROI jest skalowany z zachowaniem proporcji i dopełniany do rozmiaru wejścia sieci (domyślnie 544×1216), a wynikowa głębia jest mnożona przez `fx · skala / 1000`, czyli przeliczana z „kanonicznej” ogniskowej 1000 px na rzeczywistą ogniskową kamery.

### SGBM i liniowa korekcja skali

**SGBM** (`scripts/03_sgbm.py`) liczy mapę paralaks z pary zdjęć stereo (`cv2.StereoSGBM`, typowe parametry z sekcji `sgbm` w `config.yaml`, do dostrojenia) w tym samym oknie ROI co sieci MDE. Paralaksę $p$ (w pikselach) przeliczamy na głębię wzorem z prezentacji:

$$d = \frac{f \cdot B}{p}$$

gdzie $f$ to ogniskowa [px], a $B$ to baza stereo [m] z pliku `camera_params`. Liczba przeszukiwanych paralaks wynika z `f·B / min_depth` (zaokrąglona do 16), a piksele bez dopasowania lub spoza zakresu `min_depth_m`–`max_depth_m` dostają głębię 0. SGBM jest więc metodą **półgęstą**: ma głębię tylko tam, gdzie dopasowanie jest pewne.

**Korekcja skali** (`scripts/04_scale_correction.py`) używa SGBM jako głębi referencyjnej. Dla każdej sieci i klatki dopasowujemy model liniowy do pikseli, w których są obie głębie:

$$d_{skoryg} = slope \cdot d_{MDE} + intercept$$

* Dopasowanie jest odporne: start od stosunku median, potem odrzucanie punktów odstających (`|reszta| > inlier_k · σ`, σ z MAD) i regresja na reszcie punktów, więc błędne dopasowania SGBM nie psują współczynników.
* Współczynniki liczone są **wyłącznie z SGBM**. Ground truth służy tylko do ewaluacji, bez wycieku danych.
* Tryb `frame` (domyślny) liczy osobne współczynniki dla każdej klatki. Gdy klatka ma za mało wspólnych pikseli (`min_pixels`) albo za mały rozrzut głębi (`min_depth_spread_m`), używane są współczynniki całej sekwencji. Tryb `sequence` stosuje jedne współczynniki na sekwencję.
* Wynik trafia do nowych metod `<metoda>_corr` (`unidepth_corr`, `depth_pro_corr`, `depth_anything_corr`), które `06_evaluate_depth.py` porównuje z surowymi sieciami na wspólnym wykresie ECDF.

Uwaga do interpretacji wyników: SGBM ma głębię tylko w części pikseli, więc jego metryki w `metrics_summary.csv` liczone są na mniejszym zbiorze pikseli niż metryki sieci i nie należy porównywać ich wprost.

Szczegółowe wnioski z korekcji:

1. **Liniowa korekcja skali względem SGBM bardzo poprawia sieci.** MAE UniDepth spada z `0,180 m` do `0,046 m` (ok. 74%), Depth Pro z `0,312 m` do `0,069 m` (ok. 78%; mediana błędu z `21,4 cm` do `4,2 cm`, a $\delta < 1.25$ rośnie z 89,01% do 97,90%), a Depth Anything z `2,12 m` do `0,063 m` (ok. 97%); mediana błędu Depth Anything z `1,99 m` do `4,4 cm`, a $\delta < 1.25$ rośnie z 0% do 99,8%. To potwierdza, że błąd Depth Anything wynika głównie ze skali (typowe `slope` ≈ 0,58–0,62, czyli zawyżenie ok. 1,7×), a nie z geometrii sceny. Dla UniDepth `slope` jest bliski 1 (0,86–1,00 w zależności od sekwencji), więc poprawa jest mniejsza, ale nadal wyraźna. Dla Depth Pro mediany `slope` w sekwencjach wynoszą 0,86–1,03, a w pojedynczych klatkach 0,64–1,21.
2. **SGBM jest bardzo dokładny tam, gdzie ma dane** (mediana błędu `1,8 cm`), ale pokrywa tylko ok. 39% pikseli ocenianych dla sieci (brak dopasowania na teksturach jednorodnych i w lewym pasie obrazu bez odpowiednika w prawym zdjęciu). Skorygowane sieci dają głębię w każdym pikselu. `unidepth_corr` i `depth_anything_corr` mają niższe RMSE niż SGBM (`0,077 m` i `0,093 m` wobec `0,117 m`), a ich ogon rozkładu błędu jest lżejszy; `depth_pro_corr` ma RMSE nieco wyższe (`0,128 m`). SGBM jest lepszy w zakresie najmniejszych błędów (krzywe ECDF przecinają się przy ok. 6–7 cm dla `unidepth_corr`).
3. **Uwaga do porównań:** metryki `sgbm` liczone są na mniejszym zbiorze pikseli niż metryki sieci, więc nie należy porównywać ich wprost. Skorygowane sieci są oceniane także w pikselach, w których SGBM nie ma głębi (tam korekcja jest ekstrapolacją dopasowanego modelu liniowego).
4. **Kolejność po korekcji:** `unidepth_corr` (MAE `4,6 cm`) jest najlepszy, następnie `depth_anything_corr` (`6,3 cm`) i `depth_pro_corr` (`6,9 cm`). Po korekcji wszystkie trzy sieci mają MAE poniżej 7 cm i $\delta < 1.25$ co najmniej 97,9%, więc różnice między nimi są znacznie mniejsze niż przed korekcją (MAE od `0,18 m` do `2,12 m`).

### Chmury punktów

Skrypt `scripts/02_point_clouds.py` przelicza każdą mapę głębi na chmurę punktów w układzie kamery (X w prawo, Y w dół, Z wzdłuż osi optycznej), zgodnie z zależnościami z prezentacji:

$$X = \frac{x \cdot d}{f_x}, \quad Y = \frac{y \cdot d}{f_y}, \quad Z = d, \qquad x = c - c_x, \quad y = r - c_y$$

gdzie `(r, c)` to wiersz i kolumna piksela, `d` to głębia w metrach, a `f`, `c_x`, `c_y` pochodzą z pliku parametrów kamery (gdy brak punktu głównego, przyjmowany jest środek obrazu: `x = c − W/2 + 0.5`).

* Pomijane są piksele poza zakresem głębi `point_clouds.min_depth_m`–`max_depth_m` oraz czarne marginesy poza ROI (głębia 0).
* Punkty są kolorowane wartościami RGB z lewego zdjęcia, a wynik zapisywany jest jako binarny `.ply` (do otwarcia np. w CloudCompare).
* Domyślnie brany jest co 2. piksel (`pixel_step: 2`), co daje ok. 260 tys. punktów na klatkę.

---

## Ograniczenia i dalsze kroki

* **Jedna scena i niewielki zbiór:** dane to 4 sekwencje (258 klatek) z jednego wnętrza, więc wyniki nie muszą uogólniać się na inne środowiska.
* **Zakres oceny:** metryki liczone są w oknie ROI i w zakresie głębi `0,4–7,0 m` (`config.yaml`).
* **SGBM jest półgęsty** (ok. 39% pikseli), a korekcja skali jest liniowa, więc nie modeluje błędów nieliniowych (np. zależnych od odległości).
* **Depth Pro** jest bardzo wolny na CPU (ok. 75 s na klatkę), a na starszych kartach NVIDIA (Pascal) nie uruchomił się na GPU.
* **Niezrealizowane lub niedokończone:** metryki Metric3D względem GT (brak w tabeli wyników), rekonstrukcja TSDF (sekcja `tsdf` w `config.yaml` jest przygotowana, ale nie ma skryptu) oraz porównanie chmur punktów (C2C).

---

## Dodatkowe uwagi

* Wszystkie ścieżki, nazwy sekwencji oraz współrzędne ROI należy pobierać z `config.yaml` (za pomocą funkcji z `src/io_utils.py`).
* Każda nowa metoda generująca mapy głębi (np. `sgbm`, `depth_anything_corr`, `depth_pro_corr`) powinna zapisywać 32-bitowe mapy `.tiff` w metrach według schematu:
  ```text
  outputs/depth_maps/<nazwa_metody>/<sekwencja>/left_<timestamp>.tiff
  ```
* Po dodaniu `<nazwa_metody>` do listy `evaluation.methods` w `config.yaml` skrypt `scripts/06_evaluate_depth.py` automatycznie przeliczy metryki i dorysuje nową krzywą na wspólnym wykresie ECDF.
