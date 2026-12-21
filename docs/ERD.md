# ERD dan Kamus Data MahkamahJanthoATK

Skema database: `mahkamah_atk` (MySQL 8.x / MariaDB 10.6+, InnoDB, `utf8mb4`).
Implementasi lengkap: [`database/schema.sql`](../database/schema.sql).

## Diagram Relasi (Mermaid)

```mermaid
erDiagram
    roles ||--o{ users : "role_id"
    units |o--o{ users : "unit_id"
    units |o--o{ requests : "unit_id"
    units |o--o{ stock_transactions : "unit_id"
    categories ||--o{ items : "category_id"
    items ||--o{ request_details : "item_id"
    items ||--o{ stock_transactions : "item_id"
    users ||--o{ requests : "applicant_id"
    requests ||--|{ request_details : "request_id"
    requests ||--o| approvals : "request_id"
    users ||--o{ approvals : "approver_id"
    requests |o--o{ stock_transactions : "request_id"
    users ||--o{ stock_transactions : "officer_id"
    users |o--o{ activity_logs : "user_id"

    roles {
        BIGINT id PK
        VARCHAR code UK
        VARCHAR name
        VARCHAR description
        JSON permissions
        DATETIME created_at
        DATETIME updated_at
    }
    units {
        BIGINT id PK
        VARCHAR name UK
        DATETIME created_at
        DATETIME updated_at
    }
    users {
        BIGINT id PK
        VARCHAR username UK
        VARCHAR password_hash
        VARCHAR full_name
        VARCHAR nip
        BIGINT unit_id FK
        BIGINT role_id FK
        TINYINT is_active
        DATETIME last_login_at
        DATETIME created_at
        DATETIME updated_at
    }
    categories {
        BIGINT id PK
        VARCHAR name UK
        VARCHAR description
        DATETIME created_at
        DATETIME updated_at
    }
    items {
        BIGINT id PK
        VARCHAR code UK
        VARCHAR name
        BIGINT category_id FK
        VARCHAR unit
        INT stock
        INT min_stock
        TEXT description
        TINYINT is_active
        DATETIME created_at
        DATETIME updated_at
    }
    requests {
        BIGINT id PK
        VARCHAR code UK
        BIGINT applicant_id FK
        VARCHAR applicant_name
        VARCHAR applicant_nip
        BIGINT unit_id FK
        VARCHAR unit_name
        DATE request_date
        TEXT purpose
        TEXT notes
        ENUM status "Pending, Disetujui, Ditolak, Diproses, Selesai"
        TEXT decision_note
        DATETIME approved_at
        DATETIME processed_at
        DATETIME completed_at
        DATETIME created_at
        DATETIME updated_at
    }
    request_details {
        BIGINT id PK
        BIGINT request_id FK
        BIGINT item_id FK
        VARCHAR item_code
        VARCHAR item_name
        VARCHAR unit
        INT quantity
        DATETIME created_at
    }
    approvals {
        BIGINT id PK
        BIGINT request_id FK "UNIQUE"
        BIGINT approver_id FK
        VARCHAR approver_name
        ENUM decision "Disetujui, Ditolak"
        TEXT note
        DATETIME created_at
    }
    stock_transactions {
        BIGINT id PK
        VARCHAR trx_code UK
        ENUM type "IN, OUT"
        BIGINT item_id FK
        VARCHAR item_code
        VARCHAR item_name
        VARCHAR unit
        INT quantity
        INT stock_before
        INT stock_after
        DATE trx_date
        DATETIME trx_at
        VARCHAR source
        TEXT notes
        BIGINT request_id FK
        VARCHAR request_code
        VARCHAR recipient
        BIGINT unit_id FK
        VARCHAR unit_name
        BIGINT officer_id FK
        VARCHAR officer_name
        DATETIME created_at
    }
    activity_logs {
        BIGINT id PK
        BIGINT user_id FK
        VARCHAR username
        VARCHAR role_code
        VARCHAR action
        VARCHAR description
        VARCHAR ip_address
        DATETIME created_at
    }
    settings {
        VARCHAR setting_key PK
        TEXT setting_value
        DATETIME updated_at
    }
```

## Kamus Data Ringkas

### `roles`

Menyimpan peran dan daftar izin dalam format JSON array, misalnya `["items.manage", "stock.in"]`.
Kode peran bawaan: `pegawai`, `admin_perlengkapan`, `pejabat`, `admin_sistem`.

### `units`

Unit kerja / bagian instansi. Dirujuk oleh pengguna, permintaan, dan transaksi stok.
Penghapusan unit ditolak bila masih dipakai; relasi permintaan/transaksi memakai `ON DELETE SET NULL` untuk menjaga riwayat.

### `users`

Akun pengguna. `password_hash` berisi hash Werkzeug (bukan password asli). `role_id` wajib; `unit_id` opsional.
`is_active = 0` mencegah login tanpa menghapus riwayat.

### `categories` dan `items`

Master barang ATK. `items.code` unik. `stock` tidak boleh negatif dan hanya diubah melalui layanan transaksi:
saldo awal (`record_stock_in` dengan sumber "Saldo awal"), barang masuk, dan penyerahan permintaan.
`min_stock` menentukan status ketersediaan (`Habis`, `Menipis`, `Tersedia`).

### `requests`

Header permintaan pegawai. Kode unik `REQ-YYYYMMDD-NNNN`.
Kolom `applicant_name`, `applicant_nip`, `unit_name` disimpan sebagai snapshot saat pengajuan.
Kolom waktu: `approved_at`, `processed_at`, `completed_at`, dan `decision_note`.
Status: `Pending → Disetujui/Ditolak`; `Disetujui → Diproses`; `Diproses → Selesai`.

### `request_details`

Baris barang per permintaan. Satu barang hanya muncul sekali per permintaan (`UNIQUE(request_id, item_id)`).
Menyimpan snapshot `item_code`, `item_name`, `unit`, dan `quantity`.
Baris ikut terhapus bila permintaan dihapus (hanya untuk kebutuhan administratif), tetapi penghapusan permintaan tidak disediakan di aplikasi.

### `approvals`

Keputusan resmi pejabat. Satu permintaan hanya memiliki satu keputusan (`UNIQUE(request_id)`).
`note` wajib untuk keputusan `Ditolak` (divalidasi di layanan bisnis).

### `stock_transactions`

Buku besar persediaan yang bersifat permanen. Setiap baris mencatat:
`type` (`IN`/`OUT`), barang (snapshot kode/nama/satuan), `quantity`, `stock_before`, `stock_after`, tanggal dan waktu,
sumber atau penerima, serta petugas (`officer_id`, `officer_name`). Transaksi `OUT` hasil penyerahan mengait ke `request_id` dan `request_code`.
Tidak ada fitur edit/hapus transaksi.

### `activity_logs`

Jejak audit: pengguna, peran, aksi (misalnya `LOGIN`, `LOGIN_GAGAL`, `LOGOUT`, `PERMINTAAN_DIBUAT`, `PERSETUJUAN`, `PERMINTAAN_DIPROSES`, `BARANG_MASUK`, `BARANG_KELUAR`, `PENYERAHAN`, `PENGATURAN_DIUBAH`), deskripsi, alamat IP, dan waktu.

### `settings`

Konfigurasi key-value: identitas aplikasi, instansi, kontak, logo, dan teks footer. Dikelola melalui menu **Pengaturan Aplikasi** oleh Administrator Sistem.

## Aturan Integritas Utama

| Aturan | Implementasi |
|---|---|
| Stok tidak negatif | Validasi layanan + `CHECK (stock >= 0)` pada `items` + `CHECK (stock_after >= 0)` pada `stock_transactions` |
| Penyerahan atomik | Satu transaksi database; barang dikunci `SELECT ... FOR UPDATE`; rollback penuh bila ada kekurangan |
| Persetujuan tidak mengubah stok | Hanya layanan `handover_request` yang membuat transaksi `OUT` dan mengurangi stok |
| Satu keputusan per permintaan | `UNIQUE(request_id)` pada `approvals` + pemeriksaan status `Pending` |
| Barang unik dalam satu permintaan | `UNIQUE(request_id, item_id)` pada `request_details` |
| Riwayat tidak hilang | Foreign key `ON DELETE RESTRICT` pada data berelasi; snapshot kolom teks pada transaksi dan permintaan |
| Akun dan master data terhubung | Penghapusan pengguna/barang/kategori/unit yang memiliki riwayat ditolak; gunakan status nonaktif |
