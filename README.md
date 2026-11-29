# SIERRA: Sistem Intervensi Ergonomi Real-Time & Risiko Aktivitas

Sistem intervensi ergonomi real-time berbasis **MediaPipe**, **Fuzzy Logic (Mamdani)**, dan **PyQt5 Desktop Overlay Non-Intrusif** yang dirancang untuk kenyamanan dan kesehatan postur saat aktivitas gaming maupun kerja di depan komputer (Windows).

---

## Fitur Utama Sistem

### 1. Inti Deteksi & Logika Keputusan
* **Real-Time Pose Tracking (`PoseDetector`)**: Ekstraksi 33 titik landmark kerangka tubuh menggunakan Google MediaPipe Pose (`pose_landmarker_lite.task` Tasks API dengan fallback `solutions.pose`) via webcam (`30 FPS` normal / `15 FPS` saat Game-Mode aktif, *CPU-only*). Menghitung sudut deviasi leher (kemiringan lateral, *head drop*, dan *nose-ear forward lean*), sudut bahu bertanda (*signed shoulder tilt*), serta jarak wajah/bahu ke kamera (*proximity tracking*) yang distabilkan dengan filter *median + EMA*.
* **Fuzzy Risk Scoring (`MamdaniFuzzyEngine`)**: Mesin kecerdasan berbasis **10 aturan kausal Mamdani** dengan defuzzifikasi *Centroid* (implementasi numerik NumPy, bebas *dead zone*), penalti kedekatan wajah ke layar (*proximity boost*), serta filter histeresis dan durasi di `CameraWorker` untuk mencegah kedipan peringatan palsu:
  * **Aman** (`< 30`)
  * **Waspada** (`30 – 64.9`)
  * **Bahaya** (`>= 65`)
* **Personalized Baseline Calibration (`BaselineCalibrator`)**: Kalibrasi awal 10 detik untuk mempelajari postur tegak natural pengguna (membuang 10% *outlier* atas/bawah, mengecek kualitas postur saat kalibrasi, serta menyimpan baseline jarak bahu & wajah ke `sierra.db`).

### 2. Antarmuka & Intervensi Non-Intrusif
* **Stealth & Click-Through Overlay (`DesktopOverlay`)**: Jendela layar penuh transparan (*always on top*, non-fokus) berbasis PyQt5 dan Windows Win32 API (`WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE`) untuk mode game *Borderless Windowed / Windowed*, sehingga klik mouse dan input gamer tetap menembus 100% ke aplikasi utama.
* **Adaptive 4-Edge Frame Dimming**: Intervensi visual implisit berupa bingkai peredupan halus dari 4 sisi tepi monitor (*top, bottom, left, right* menggunakan gradien linear *mitered*) yang menjaga area tengah layar tetap jernih 100%, disertai indikator kapsul kecil di pojok kanan atas (`SIERRA: WASPADA` / `SIERRA: BAHAYA`).
* **Customizable Intervention & Theme**: Pengaturan opasitas maksimal peredupan (`20% – 95%`), pilihan 3 skema warna dimming (*Dark Obsidian*, *Stealth Charcoal*, *Crimson Vignette*), serta tombol ganti tema **Dark Mode / Light Mode** pada dashboard.
* **Opt-In Pop-up & Sound Effect (`PostureAlertPopup`)**: Notifikasi pop-up melayang non-fokus dan efek suara *chime* asinkron (`winsound` sintesis WAV di memori pada Windows / `afplay` pada macOS) yang muncul tepat saat status beralih ke `Waspada` / `Bahaya`, berulang tiap 10 detik jika diabaikan, dan otomatis hilang saat postur kembali `Aman`.

### 3. Keamanan Privasi & Efisiensi Sumber Daya
* **Ephemeral Frame Dropper (`PrivacyResourceManager`)**: Seluruh buffer matriks frame webcam mentah maupun hasil pratinjau langsung ditimpa nol di RAM (`fill(0)`) dan dilepas referensinya segera setelah koordinat diekstrak. Tidak ada gambar atau video yang pernah direkam ke disk maupun dikirim ke internet (**0 Byte Storage Retention**).
* **Client-Side CPU Optimization**: OpenCL GPU offloading pada OpenCV dinonaktifkan (`cv2.ocl.setUseOpenCL(False)`), thread OpenCV dibatasi (`2` thread), prioritas proses Windows disetel ke `BELOW_NORMAL_PRIORITY_CLASS`, animasi UI berjalan *on-demand* (berhenti saat idle), serta rendering AR HUD otomatis dijeda ketika dashboard di-minimize atau berpindah ke tab selain *Live Monitor*.
* **Game-Mode Auto Detect (`GameModeDetector`)**: Mendeteksi jendela game/aplikasi layar penuh via Win32 API (*cached* tiap 0,5 detik) lalu menurunkan laju pelacakan otomatis ke `15 FPS`.

### 4. Pelaporan & Analitik Lokal
* **Local Session Analytics (`DatabaseManager`)**: Penyimpanan lokal **SQLite** mode WAL (`sierra.db`) mencatat riwayat durasi postur `Aman`, `Waspada`, `Bahaya`, rata-rata sudut, dan skor ergonomi per sesi.
* **Ringkasan Kondisi Postur**: Menampilkan rekap persentase & estimasi durasi proporsional untuk status `Aman`, `Waspada`, dan `Bahaya` beserta 1 paragraf narasi ringkas yang menyesuaikan data riwayat pengguna.
* **Manajemen Riwayat Fleksibel**: Tombol dropdown **Hapus Riwayat** mendukung penghapusan **Hapus Sesi Terpilih** maupun **Hapus Semua Riwayat**.

### 5. Visualisasi & Mode Simulasi
* **AR HUD Scanner & Circular Risk Gauge**: Visualisasi kerangka postur *real-time* pada tab *Live Monitor* dan meteran skor risiko melingkar dengan animasi *sweep arc*.
* **Mode Simulasi (Otomatis & Manual)**: Mendukung demonstrasi dan pengujian tanpa webcam fisik melalui siklus fase otomatis maupun kontrol geser kursor interaktif.

---

## Struktur Direktori Utama
```text
sierra/
├── main.py                        # Entrypoint aplikasi PyQt5
├── requirements.txt               # Daftar dependensi Python
├── pose_landmarker_lite.task      # Model MediaPipe Pose (lokal)
├── assets/
│   └── icons.py                   # Ikon vektor SVG
├── core/
│   ├── ar_renderer.py             # Rendering AR HUD & frame simulasi
│   ├── calibrator.py              # Kalibrasi baseline & rasio jarak
│   ├── camera_worker.py           # Thread pemrosesan kamera, histeresis & simulasi
│   ├── fuzzy_engine.py            # Mesin inferensi Fuzzy Mamdani (10 aturan)
│   ├── game_detector.py           # Deteksi aplikasi/game layar penuh (Win32)
│   ├── pose_detector.py           # Ekstraksi landmark MediaPipe & hitung sudut
│   └── privacy_resource_manager.py# Frame zeroing RAM, CPU-only & prioritas proses
├── database/
│   └── db_manager.py              # Manajemen SQLite WAL lokal (sierra.db)
├── ui/
│   ├── dashboard_window.py        # Dashboard utama, Analitik, Pengaturan & Pop-up
│   ├── overlay_window.py          # Desktop Overlay 4-edge click-through
│   └── components/
│       ├── gauge_widget.py        # Komponen Circular Risk Gauge
│       └── posture_avatar.py      # Komponen Wireframe Posture Avatar
└── tests/
    ├── test_core.py               # Unit test modul inti, fuzzy, DB & privasi
    └── test_ui.py                 # Unit test komponen UI, overlay, popup & analitik
```

---

## Cara Menjalankan Sistem

### 1. Prasyarat Lingkungan
* Python 3.10 – 3.13+ (64-bit)
* Sistem Operasi: Windows 10 / 11 *(kompatibilitas notifikasi sekunder tersedia juga untuk macOS)*

### 2. Instalasi Dependensi
Jalankan perintah berikut di terminal:
```bash
pip install -r requirements.txt
```

### 3. Menjalankan Aplikasi
```bash
python main.py
```

### 4. Menjalankan Pengujian Otomatis (Unit Tests)
```bash
python -m unittest discover -v tests
```
