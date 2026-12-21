# MahkamahJanthoATK

**Sistem Informasi Permintaan dan Pengelolaan Alat Tulis Kantor (ATK)** untuk Mahkamah Syar'iyah Jantho. Aplikasi berbasis **Python (Flask) + MySQL/MariaDB** dengan tiga portal utama: **Pegawai**, **Admin Perlengkapan**, dan **Pejabat / Penyetuju**, ditambah **Administrator Sistem**.

Tampilan memakai CSS kustom (tanpa CDN/Bootstrap) sehingga tetap berfungsi di jaringan lokal (LAN) tanpa koneksi internet. Identitas visual hijau–emas–putih, logo resmi, dan struktur halaman mengikuti desain awal `MahkamahJanthoATK_HTML_Daftar_Login.html`.

![Halaman login](docs/screenshots/01-login.png)
![Dashboard Admin Perlengkapan](docs/screenshots/02-admin-dashboard.png)
![Dashboard Pegawai](docs/screenshots/05-pegawai-dashboard.png)

Tangkapan layar lain tersedia di folder [`docs/screenshots/`](docs/screenshots/).

---

## 1. Fitur Utama

- **Autentikasi aman**: password di-hash (Werkzeug scrypt/pbkdf2), sesi cookie `HttpOnly` + `SameSite=Lax`, perlindungan CSRF, token formulir sekali pakai, pembatasan percobaan login, dan pemeriksaan izin di backend.
- **Katalog barang**: pencarian, filter kategori dan ketersediaan stok, detail barang dalam modal.
- **Permintaan multi-barang**: satu formulir untuk banyak jenis barang, ID unik `REQ-YYYYMMDD-NNNN`, status awal `Pending`, pencegahan pengajuan ganda, validasi stok, riwayat permintaan milik sendiri.
- **Persetujuan**: hanya pengguna dengan izin `approvals.decide` yang dapat menyetujui/menolak. Penolakan wajib beralasan. Keputusan tidak dapat diubah dan tidak mengurangi stok.
- **Pengelolaan ATK**: CRUD barang, kategori, pengguna, unit kerja, hak akses per peran, pengaturan aplikasi, dan unggah logo resmi.
- **Stok & transaksi**: barang masuk, saldo awal saat menambah barang, penyiapan permintaan (`Disetujui → Diproses`), dan penyerahan atomik di Barang Keluar (`Diproses → Selesai`). Stok hanya berubah melalui transaksi dan tidak pernah negatif.
- **Riwayat permanen**: transaksi stok menyimpan snapshot kode/nama barang, petugas, penerima, stok sebelum dan sesudah; riwayat tidak dapat dihapus dari aplikasi.
- **Laporan**: 7 jenis laporan (stok, barang masuk, barang keluar, permintaan, disetujui, ditolak, penggunaan per periode) dengan filter tanggal, kategori, unit kerja, dan barang. Dilengkapi ekspor **PDF**, **Excel**, dan **cetak**.
- **Log aktivitas**: mencatat login, login gagal, logout, perubahan data, transaksi, dan ekspor laporan.
- **Antarmuka responsif**: sidebar off-canvas di layar kecil, tabel dapat digulir horizontal bila diperlukan, dan gaya cetak khusus.

---

## 2. Peran dan Hak Akses

| Peran | Kode | Izin bawaan |
|---|---|---|
| Pegawai | `pegawai` | `catalog.view`, `request.create`, `request.view_own` |
| Admin Perlengkapan | `admin_perlengkapan` | `items.manage`, `categories.manage`, `requests.view_all`, `requests.process`, `stock.manage`, `stock.in`, `stock.out`, `stock.history`, `reports.view` |
| Pejabat / Penyetuju | `pejabat` | `requests.view_all`, `approvals.view`, `approvals.decide` |
| Administrator Sistem | `admin_sistem` | `users.manage`, `roles.manage`, `units.manage`, `settings.manage`, `logs.view` (izin inti tidak dapat dicabut) |

Catatan penting:

- Admin Perlengkapan **tidak otomatis** memiliki izin persetujuan. Izin dapat diberikan atau dicabut oleh Administrator Sistem melalui menu **Hak Akses**, dan langsung berlaku di backend.
- Pengguna baru yang mendaftar melalui halaman publik otomatis mendapat peran `pegawai`.
- Setiap halaman dan aksi POST memeriksa izin di server, bukan hanya menyembunyikan menu.

---

## 3. Teknologi

- Python 3.11+ (diuji pada Python 3.12)
- Flask 3, Waitress (server WSGI untuk produksi/LAN)
- MySQL 8.x atau MariaDB 10.6+ (InnoDB, `utf8mb4`)
- PyMySQL, python-dotenv
- ReportLab (PDF), openpyxl (Excel), Pillow (validasi dan konversi logo)
- HTML + CSS kustom + JavaScript tanpa framework/CDN
- pytest untuk pengujian integrasi

---

## 4. Struktur Proyek

```text
MahkamahJanthoATK/
├── app/
│   ├── __init__.py          # pabrik aplikasi, CSRF, header keamanan, error handler
│   ├── config.py            # konfigurasi dari .env / instance/secret.key
│   ├── db.py                # koneksi PyMySQL, transaksi, query helper
│   ├── decorators.py        # login_required, permission_required
│   ├── services.py          # logika transaksi: pengajuan, keputusan, proses, stok, penyerahan
│   ├── report_service.py    # laporan dan ekspor PDF/Excel
│   ├── utils.py             # izin, navigasi, format, token formulir, log aktivitas
│   ├── routes/              # blueprint: auth, employee, admin, approvals, stock, reports, system
│   ├── templates/           # seluruh halaman Jinja2
│   └── static/              # (aset statis berada di folder static/ di root)
├── static/
│   ├── css/app.css
│   ├── js/app.js
│   ├── img/logo.png, logo.webp
│   └── uploads/             # logo hasil unggahan (diabaikan Git)
├── database/
│   ├── schema.sql           # skema 11 tabel
│   └── seed.sql             # data awal peran, unit, kategori, pengaturan
├── docs/
│   ├── ERD.md               # diagram relasi dan kamus data
│   └── screenshots/         # tangkapan layar hasil pemeriksaan
├── tests/
│   ├── conftest.py          # fixture database uji terpisah
│   └── test_app.py          # 12 pengujian integrasi
├── api/
│   └── index.py             # titik masuk WSGI untuk Vercel (opsional)
├── manage.py                # init-db, seed-demo
├── run.py                   # menjalankan Waitress
├── vercel.json              # rewrite semua URL ke api/index.py
├── requirements.txt
├── .env.example
└── README.md
```

---

## 5. Kebutuhan Sistem

- Python 3.11 atau lebih baru, dengan `pip` dan `venv`.
- MySQL 8.x / MariaDB 10.6+ (XAMPP, Laragon, atau server MySQL mandiri).
- Browser modern (Chrome, Edge, Firefox).
- Untuk akses LAN: komputer server dan perangkat pengguna berada di jaringan yang sama, port aplikasi diizinkan di firewall.

---

## 6. Instalasi dan Konfigurasi

### 6.1 Siapkan database

**Opsi A – XAMPP/phpMyAdmin (Windows):**

1. Jalankan **Apache** dan **MySQL** dari XAMPP Control Panel.
2. Buka `http://localhost/phpmyadmin`.
3. Buat database `mahkamah_atk` dengan collation `utf8mb4_unicode_ci` (boleh juga dibiarkan dibuat otomatis oleh `init-db` bila pengguna MySQL memiliki hak `CREATE DATABASE`).
4. Pastikan akun MySQL yang dipakai di `.env` memiliki hak akses ke database tersebut.

**Opsi B – MySQL/MariaDB mandiri:**

```sql
CREATE DATABASE mahkamah_atk CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'mahkamah_atk'@'localhost' IDENTIFIED BY 'password-kuat-anda';
GRANT ALL PRIVILEGES ON mahkamah_atk.* TO 'mahkamah_atk'@'localhost';
FLUSH PRIVILEGES;
```

### 6.2 Siapkan aplikasi

```bash
# 1. Masuk ke folder proyek
cd MahkamahJanthoATK

# 2. Buat virtual environment (Linux/macOS)
python3 -m venv .venv
source .venv/bin/activate

# Windows (Command Prompt / PowerShell)
# py -m venv .venv
# .venv\Scripts\activate

# 3. Pasang dependensi
pip install -r requirements.txt

# 4. Salin konfigurasi
cp .env.example .env        # Windows: copy .env.example .env
```

Buat `SECRET_KEY` acak dan isi `.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 6.3 Variabel `.env`

| Variabel | Keterangan | Contoh |
|---|---|---|
| `SECRET_KEY` | Kunci rahasia sesi Flask. Wajib acak dan panjang. Bila kosong, aplikasi membuat `instance/secret.key`. | hasil `secrets.token_urlsafe(48)` |
| `DB_HOST` | Host MySQL | `127.0.0.1` atau `localhost` |
| `DB_PORT` | Port MySQL | `3306` (XAMPP) |
| `DB_USER` | Pengguna database | `mahkamah_atk` atau `root` |
| `DB_PASSWORD` | Password database | kosong untuk `root` XAMPP tanpa password |
| `DB_NAME` | Nama database | `mahkamah_atk` |
| `HOST` | Alamat bind server | `0.0.0.0` untuk LAN |
| `PORT` | Port aplikasi | `3000` atau `5000` |
| `SESSION_COOKIE_SECURE` | Isi `1` jika diakses lewat HTTPS | `0` untuk LAN HTTP |
| `ADMIN_USERNAME` | Username administrator pertama | `admin` |
| `ADMIN_PASSWORD` | Password administrator pertama (minimal 8 karakter). Bila kosong, `init-db` meminta input atau membuat password acak. | password kuat milik Anda |
| `DEMO_PASSWORD` | Password akun demo untuk `seed-demo` (minimal 8 karakter). Kosongkan agar dibuat acak. | password demo sementara |

> Jangan pernah mengunggah `.env` ke repositori. Berkas ini sudah tercantum di `.gitignore`.

### 6.4 Inisialisasi database

```bash
python manage.py init-db
```

Perintah ini bersifat **idempoten**: membuat database (bila memungkinkan), menjalankan `database/schema.sql`, mengisi data awal (`roles`, `units`, `categories`, `settings`), lalu membuat akun Administrator Sistem pertama dari `ADMIN_USERNAME`/`ADMIN_PASSWORD` (atau meminta masukan bila kosong). Akun admin yang sudah ada tidak diubah.

### 6.5 Data demo (opsional, bukan untuk produksi)

```bash
python manage.py seed-demo
```

Perintah ini menambahkan akun contoh (`pegawai`, `adminperlengkapan`, `pejabat`), 12 barang contoh, dan beberapa permintaan/transaksi contoh. Password akun demo diambil dari `DEMO_PASSWORD` (atau dibuat acak dan ditampilkan di terminal). **Jangan jalankan `seed-demo` di server produksi.**

> **Peringatan kredensial demo:** akun demo hanya untuk pelatihan/uji coba. Segera ganti password melalui menu **Profil Saya** atau **Manajemen Pengguna**, atau nonaktifkan akun demo sebelum aplikasi dipakai secara nyata. Kredensial demo bukan autentikasi permanen.

### 6.6 Menjalankan aplikasi

```bash
python run.py
```

Server berjalan dengan **Waitress** di `http://0.0.0.0:3000` (sesuai `HOST`/`PORT` di `.env`). Buka:

- Dari komputer server: `http://localhost:3000`
- Dari perangkat lain di LAN: `http://<IP-alamat-server>:3000`

Contoh mencari IP server di Windows: `ipconfig`; di Linux: `hostname -I`.

> Mode pengembangan Flask (`FLASK_DEBUG=1`) hanya untuk pengembangan lokal. Untuk pemakaian nyata di LAN, gunakan Waitress seperti perintah di atas.

---

## 7. Deployment LAN dengan Waitress

1. Atur `HOST=0.0.0.0`, `PORT=3000` (atau port lain), dan `DB_*` sesuai server MySQL di `.env`.
2. Buat aturan **Windows Defender Firewall / firewall Linux** untuk mengizinkan koneksi masuk TCP pada port aplikasi (misalnya 3000) dari jaringan lokal.
3. Jalankan `python run.py` di folder proyek. Untuk operasional jangka panjang, jalankan sebagai layanan (Windows Task Scheduler/NSSM atau `systemd` di Linux) dengan folder kerja proyek dan virtual environment yang sama.
4. Akses dari perangkat LAN melalui `http://<IP-server>:3000`. Pastikan perangkat berada di subnet yang diizinkan.
5. Disarankan memakai reverse proxy (misalnya Nginx/IIS) dengan sertifikat HTTPS. Bila HTTPS aktif, set `SESSION_COOKIE_SECURE=1`.
6. Cadangkan database secara berkala, misalnya:

```bash
mysqldump -u mahkamah_atk -p mahkamah_atk > backup_mahkamah_atk_$(date +%F).sql
```

### 7.1 Deploy opsional ke Vercel

> Hanya untuk uji coba. Untuk operasional kantor, gunakan server LAN dengan Waitress.

Aplikasi dapat dijalankan sebagai fungsi Python di Vercel melalui `api/index.py` dan `vercel.json`.

1. Siapkan database MySQL yang dapat diakses dari internet (misalnya MySQL di VPS atau layanan database terkelola). Izinkan koneksi dari luar, lalu buat database dan pengguna khusus.
2. Jalankan inisialisasi skema ke database tersebut dari komputer Anda:

```bash
DB_HOST=<host-remote> DB_PORT=<port> DB_USER=<user> DB_PASSWORD=<password> DB_NAME=<nama-db> python manage.py init-db
```

3. Impor repo di Vercel dengan Application Preset **Other** (root directory `./`).
4. Buka **Environment Variables**, lalu isi: `SECRET_KEY` (nilai acak panjang), `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `DB_SSL=1` (bila penyedia mewajibkan TLS), dan `SESSION_COOKIE_SECURE=1`.
5. Klik **Deploy**. Semua URL diteruskan ke Flask melalui aturan rewrite.

Batasan di Vercel:

- **Unggah logo tidak tersimpan** karena `static/uploads/` hanya-baca dan penyimpanan Vercel sementara. Aplikasi menampilkan pesan kesalahan dan logo bawaan tetap dipakai.
- **Sesi hilang** setiap fungsi dimulai ulang bila `SECRET_KEY` tidak diisi.
- **Fungsi PDF/Excel** bergantung pada batas ukuran dan waktu eksekusi paket Vercel.
- Jalankan `init-db`, bukan `seed-demo`, untuk database produksi.

---

## 8. Alur Permintaan dan Aturan Stok

```text
Pegawai mengajukan (multi-barang) ──► Pending
Pejabat menyetujui                ──► Disetujui     (stok TIDAK berubah)
Admin menandai "Siapkan Barang"   ──► Diproses      (stok TIDAK berubah)
Admin mencatat penyerahan         ──► Selesai       (stok berkurang otomatis)
Pejabat menolak (wajib catatan)   ──► Ditolak       (stok TIDAK berubah)
```

Aturan penting:

- **Stok hanya berubah lewat transaksi**: saldo awal saat barang baru ditambahkan, barang masuk, dan penyerahan permintaan. Formulir edit barang tidak mengubah stok.
- **Penyerahan bersifat atomik**: semua barang dalam satu permintaan dikunci dengan `SELECT ... FOR UPDATE` dalam satu transaksi database. Jika salah satu stok tidak mencukupi, seluruh penyerahan dibatalkan dan tidak ada stok yang berkurang.
- **Tidak ada stok negatif**: divalidasi di layanan bisnis dan dibatasi juga oleh `CHECK` constraint (`stock >= 0`, `stock_after >= 0`).
- **Pencegahan kirim ganda**: tombol submit dinonaktifkan di sisi klien dan token formulir sekali pakai diperiksa di server.
- **Riwayat permanen**: transaksi stok tidak diedit/dihapus. Penghapusan barang, kategori, pengguna, atau unit yang sudah memiliki riwayat ditolak; gunakan status nonaktif.
- **Kode permintaan** berformat `REQ-YYYYMMDD-NNNN` dan **kode transaksi** berformat `TRX-IN-...` / `TRX-OUT-...`.

---

## 9. Database dan ERD

Skema terdiri dari 11 tabel: `roles`, `units`, `users`, `categories`, `items`, `requests`, `request_details`, `approvals`, `stock_transactions`, `activity_logs`, `settings`.

Diagram relasi (Mermaid) dan kamus data lengkap ada di [`docs/ERD.md`](docs/ERD.md).

Ringkasan relasi:

- `users.role_id → roles.id`, `users.unit_id → units.id`
- `items.category_id → categories.id`
- `requests.applicant_id → users.id`, `requests.unit_id → units.id`
- `request_details.request_id → requests.id` (hapus ikut), `request_details.item_id → items.id` (dibatasi)
- `approvals.request_id → requests.id` (satu keputusan per permintaan)
- `stock_transactions.item_id → items.id`, `stock_transactions.request_id → requests.id`, `stock_transactions.unit_id → units.id`, `stock_transactions.officer_id → users.id`
- `activity_logs.user_id → users.id`

---

## 10. Keamanan dan Operasional

- **Password**: disimpan sebagai hash Werkzeug (`scrypt`/`pbkdf2`), tidak pernah disimpan sebagai teks biasa.
- **Sesi**: cookie `HttpOnly`, `SameSite=Lax`, masa berlaku 8 jam, `Secure` bila `SESSION_COOKIE_SECURE=1`.
- **CSRF**: seluruh POST memerlukan token CSRF yang cocok dengan sesi. Token formulir sekali pakai mencegah pengiriman ganda.
- **Otorisasi backend**: setiap route memakai `login_required` dan/atau `permission_required`. Data permintaan milik pegawai lain tidak dapat dibuka.
- **Rate limit login**: maksimal 8 percobaan gagal per username/IP dalam 15 menit. Pesan kesalahan login tidak membedakan username tidak ditemukan, password salah, atau akun nonaktif.
- **Header keamanan**: CSP, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` diatur di aplikasi.
- **Unggah logo**: hanya gambar PNG/JPG/WEBP valid, ukuran maksimal 2 MB, minimal 32×32 piksel, dinormalkan menjadi PNG maksimal 1000 px, disimpan di `static/uploads/`.
- **Audit**: aktivitas penting tercatat di `activity_logs` (termasuk IP).
- **Rahasia**: `SECRET_KEY`, password database, dan password admin hanya berada di `.env`/`instance/secret.key`, bukan di kode sumber.
- **Produksi**: ganti semua password bawaan/demo, nonaktifkan akun yang tidak dipakai, batasi akses jaringan, dan lakukan pencadangan rutin.

---

## 11. Pengujian

Pengujian integrasi tersedia di folder `tests/` dan memakai **database terpisah** `mahkamah_atk_test` yang dibuat otomatis (database ini akan dihapus dan dibuat ulang setiap menjalankan test). Pastikan server MySQL di `.env` berjalan dan pengguna database memiliki hak membuat/menghapus database uji.

```bash
pytest -q
# atau
python -m pytest -q
```

Cakupan 12 pengujian (semuanya lulus saat pemeriksaan terakhir):

1. Login salah/benar, redirect sesuai peran, cookie aman, logout, dan penolakan akses lintas peran (403).
2. Token CSRF wajib untuk POST.
3. Pendaftaran akun pegawai baru: password ter-hash, validasi password lemah, dan username ganda.
4. Alur lengkap pengajuan multi-barang → persetujuan → proses → penyerahan: stok tetap saat disetujui, berkurang tepat saat diserahkan, transaksi `OUT` tercatat, pengiriman ulang ditolak, isolasi data pegawai lain.
5. Penolakan wajib beralasan dan tidak mengubah stok; permintaan ditolak tidak dapat diproses.
6. Penyerahan atomik saat stok menjadi tidak cukup (rollback penuh) dan berhasil setelah stok ditambah.
7. Barang masuk: stok bertambah, transaksi `IN` tercatat, kirim ganda dan jumlah tidak valid ditolak.
8. CRUD barang dan kategori: validasi kode ganda, edit tidak mengubah stok, penghapusan terbatas bila ada riwayat.
9. Katalog dan formulir memblokir barang habis serta jumlah melebihi stok di backend.
10. Tujuh jenis laporan: halaman, PDF (`%PDF-`), Excel (dua sheet, dapat dibuka openpyxl), dan penolakan akses ekspor bagi peran tanpa izin.
11. Perubahan hak akses peran berlaku langsung di backend; izin inti Administrator Sistem tidak dapat dicabut.
12. Pengaturan aplikasi, unggah/kembalikan logo, pembuatan/nonaktifkan/hapus pengguna, perlindungan akun sendiri, dan log aktivitas.

Pemeriksaan antarmuka juga dilakukan langsung pada server Waitress melalui browser:

- Login keempat peran dan navigasi halaman utama.
- Modal detail katalog dan modal tambah pengguna dapat dibuka/ditutup.
- Formulir permintaan dinamis menambah baris barang; pengajuan multi-barang berhasil dibuat.
- Pejabat menolak permintaan baru dengan catatan melalui formulir keputusan; notifikasi toast tampil.
- Menu sidebar mobile (lebar 390 px) dapat dibuka/ditutup, dan halaman tidak meluber secara horizontal.
- Tangkapan layar hasil pemeriksaan disimpan di `docs/screenshots/` (desktop 1280 px dan mobile 390 px).

> Pengujian otomatis dan pemeriksaan browser bukan pengganti uji penerimaan pengguna (UAT) di lingkungan nyata. Lakukan UAT dengan data dan peran aktual sebelum go-live.

---

## 12. Pemecahan Masalah

| Gejala | Penyebab umum | Solusi |
|---|---|---|
| `Can't connect to MySQL server` / `Connection refused` | MySQL belum berjalan atau `DB_HOST`/`DB_PORT` salah | Jalankan MySQL (XAMPP/services), periksa `.env`, pastikan port 3306 (atau port lain) benar |
| `Access denied for user` | `DB_USER`/`DB_PASSWORD` salah atau hak kurang | Sesuaikan `.env`; beri izin database ke pengguna |
| `Unknown database` | Database belum dibuat | Jalankan `python manage.py init-db` atau buat database `mahkamah_atk` |
| `Token keamanan formulir tidak valid atau sesi telah berakhir` | Sesi habis atau halaman lama | Muat ulang halaman lalu coba lagi |
| Aplikasi tidak bisa dibuka dari perangkat LAN | `HOST=127.0.0.1` atau firewall menutup port | Set `HOST=0.0.0.0`, buka port di firewall, akses `http://IP-server:PORT` |
| Login gagal berkali-kali lalu muncul pesan "Terlalu banyak percobaan login" | Pembatasan percobaan | Tunggu 15 menit atau perbaiki kredensial |
| Test gagal tersambung database | MySQL tidak berjalan atau pengguna tidak boleh membuat/menghapus database uji | Jalankan MySQL; beri hak yang cukup untuk pengujian |

---

## 13. Lisensi dan Kredit

Aplikasi internal Mahkamah Syar'iyah Jantho. Desain antarmuka dan logo berasal dari berkas awal `MahkamahJanthoATK_HTML_Daftar_Login.html` yang disertakan dalam proyek.
