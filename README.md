# Depth Map Generation – Monocular Depth Estimation & 3D Reconstruction

Projekt realizowany w ramach przedmiotu akademickiego, obejmujący generowanie i ewaluację map głębi z pojedynczych obrazów (MDE – *Monocular Depth Estimation*) dla danych z mobilnego systemu SLAM oraz rekonstrukcję sceny 3D.


## Struktura repozytorium

```text
depth_maps/
├── config.yaml                  # Centralna konfiguracja ścieżek, ROI, modeli i ewaluacji
├── requirements.txt             # Zależności Pythona (bazowo CPU ONNX Runtime)
├── src/
│   ├── io_utils.py              # Wczytywanie YAML, parowanie timestampów, zapis/odczyt TIFF float32
│   └── geometry.py              # Parametry kamery, mapa głębi -> chmura punktów, zapis PLY
├── scripts/
│   ├── 01_run_mde.py            # Inferencja modeli ONNX (UniDepth, Depth Pro, Depth Anything V2)
│   ├── 02_point_clouds.py       # Generowanie chmur punktów (.ply) z map głębi
│   └── 06_evaluate_depth.py     # Ewaluacja względem GT i generowanie wykresu ECDF
├── results/
│   ├── metrics_summary.csv      # Zbiorcza tabela metryk
│   └── figures/
│       └── ecdf_depth_error.png # Wykres ECDF błędu głębi
├── data/                        # [poza Git] Obrazy stereo, pozy, GT depth, chmura GT, camera_params.yaml
├── models/                      # [poza Git] Pliki wag .onnx
└── outputs/                     # [poza Git] Mapy głębi (.tiff, float32 w metrach) i chmury punktów (.ply)
```

---

## Instalacja i uruchomienie

Wymagany **Python 3.11** (przetestowane na Windows).

### 1. Środowisko wirtualne
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Opcjonalne przyspieszenie GPU (ONNX Runtime)
Domyślny `requirements.txt` instaluje wersję CPU. Aby uruchomić inferencję na GPU, odinstaluj bazowe `onnxruntime`, zainstaluj odpowiedni pakiet i ustaw `use_gpu: true` w `config.yaml`:

* **NVIDIA (CUDA):**
  ```bash
  pip uninstall -y onnxruntime
  pip install "onnxruntime-gpu[cuda,cudnn]"
  ```

### 3. Przygotowanie danych i modeli
Pliki danych oraz wagi `.onnx` są wykluczone z Gita (`.gitignore`). Umieść je lokalnie zgodnie ze ścieżkami z `config.yaml`:
* zdjęcia stereo (`left_` / `right_`), mapy głębi GT, pozy (`poses.txt`, `02_transformations_to_ground_truth/`), chmura GT (`.las`) i `camera_params.yaml` → w folderze `data/`,
* pliki `.onnx` (`unidepthv2.onnx`, `depth_anything_v2_vitl_indoor_dynamic.onnx`, model Depth Pro) → w folderze `models/`.

### 4. Uruchomienie skryptów
Inferencja wybranego modelu (opcjonalnie z flagami `--seq <nazwa>` i `--limit <N>` do szybkich testów):
```bash
python scripts/01_run_mde.py --model unidepth
python scripts/01_run_mde.py --model depth_pro
python scripts/01_run_mde.py --model depth_anything
```

Generowanie chmur punktów z map głębi wybranej metody (wynik w `outputs/point_clouds/<metoda>/<sekwencja>/*.ply`):
```bash
python scripts/02_point_clouds.py --method unidepth
python scripts/02_point_clouds.py --method depth_pro --seq 2026_04_07-14_05_46 --limit 5
```
Przydatne flagi: `--frame-step N` (co N-ta klatka), `--pixel-step N` (rozrzedzenie chmury), `--no-color`. Parametry kamery są czytane z pliku wskazanego w `paths.camera_params`; w razie potrzeby można je podać ręcznie: `--fx --fy --cx --cy`.

Ewaluacja wszystkich metod włączonych w `config.yaml` i aktualizacja wykresu ECDF:
```bash
python scripts/06_evaluate_depth.py
```

---

## Wyniki ewaluacji (surowe modele MDE, 258 klatek)

Ewaluację przeprowadzono na pełnym zbiorze 4 sekwencji (**258 klatek**, łącznie **265 496 690** ważnych pikseli w obszarze ROI i zakresie głębi z `config.yaml`).

| Metoda | Klatki | Ważne piksele | MAE [m] | RMSE [m] | Mediana błędu [m] | AbsRel | $\delta < 1.25$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`unidepth`** | 258 | 265 496 690 | **0,1800** | **0,2886** | **0,098** | **0,0709** | **93,76%** |
| **`depth_pro`** | 258 | 265 496 690 | 0,3122 | 0,4438 | 0,214 | 0,1155 | 89,01% |
| **`depth_anything`** | 258 | 265 496 690 | 2,1199 | 2,2171 | 1,987 | 0,8051 | 0,00% |

Pełne zestawienie znajduje się w pliku [`results/metrics_summary.csv`](results/metrics_summary.csv).

![ECDF błędu głębi](results/figures/ecdf_depth_error.png)

### Kluczowe wnioski z etapu MDE

1. **Wpływ przycinania ROI (`rows=[34, 918]`, `cols=[88, 1270]`):** Obrazy wejściowe po ortorektyfikacji zawierają czarne marginesy. Wycięcie aktywnego ROI przed inferencją i wklejenie wyniku z powrotem w tablicę zer o pełnym rozmiarze obrazu zredukowało błąd MAE dla UniDepth niemal trzykrotnie (na próbce testowej z `0,1963 m` do `0,0716 m`), zachowując zgodność 1:1 z pikselami map GT.
2. **Skala metryczna bez korekcji:**
   * **UniDepth V2** osiąga najlepszą dokładność metryczną bez żadnej kalibracji zewnętrznej (połowa pikseli poniżej `9,8 cm` błędu, ponad 82% poniżej `30 cm`), ponieważ wewnętrznie estymuje parametry kamery.
   * **Depth Pro** poprawnie zachowuje skalę metryczną (ok. 66% pikseli poniżej `30 cm`, $\delta < 1.25 = 89,01\%$), wykazując jedynie niewielkie systematyczne przesunięcie skali względem kamery szerokokątnej SLAM.
   * **Depth Anything V2 (`vitl_indoor`)** bardzo dokładnie odwzorowuje geometrię sceny (korelacja liniowa z GT na poziomie `r > 0,995`), ale z uwagi na różnicę kąta widzenia (FOV) kamery SLAM względem zbioru treningowego systematycznie zawyża odległości (~1,77×). Wstępne testy dopasowania liniowego potwierdzają, że po korekcji skali (`slope * depth + intercept`) zarówno Depth Pro, jak i Depth Anything osiągają błędy rzędu kilku centymetrów — co bezpośrednio uzasadnia wdrożenie liniowej korekcji skali za pomocą SGBM.

---

## Chmury punktów

Skrypt `scripts/02_point_clouds.py` przelicza każdą mapę głębi na chmurę punktów w układzie kamery (X w prawo, Y w dół, Z wzdłuż osi optycznej), zgodnie z zależnościami z prezentacji:

$$X = \frac{x \cdot d}{f_x}, \quad Y = \frac{y \cdot d}{f_y}, \quad Z = d, \qquad x = c - c_x, \quad y = r - c_y$$

gdzie `(r, c)` to wiersz i kolumna piksela, `d` to głębia w metrach, a `f`, `c_x`, `c_y` pochodzą z pliku parametrów kamery (gdy brak punktu głównego, przyjmowany jest środek obrazu: `x = c − W/2 + 0.5`).

* Pomijane są piksele poza zakresem głębi `point_clouds.min_depth_m`–`max_depth_m` oraz czarne marginesy poza ROI (głębia 0).
* Punkty są kolorowane wartościami RGB z lewego zdjęcia, a wynik zapisywany jest jako binarny `.ply` (do otwarcia np. w CloudCompare).
* Domyślnie brany jest co 2. piksel (`pixel_step: 2`), co daje ok. 260 tys. punktów na klatkę.

---

## Dodatkowe uwagi

* Wszystkie ścieżki, nazwy sekwencji oraz współrzędne ROI należy pobierać z `config.yaml` (za pomocą funkcji z `src/io_utils.py`).
* Każda nowa metoda generująca mapy głębi (np. `sgbm`, `depth_anything_corr`, `depth_pro_corr`) powinna zapisywać 32-bitowe mapy `.tiff` w metrach według schematu:
  ```text
  outputs/depth_maps/<nazwa_metody>/<sekwencja>/left_<timestamp>.tiff
  ```
* Po dodaniu `<nazwa_metody>` do listy `evaluation.methods` w `config.yaml` skrypt `scripts/06_evaluate_depth.py` automatycznie przeliczy metryki i dorysuje nową krzywą na wspólnym wykresie ECDF.