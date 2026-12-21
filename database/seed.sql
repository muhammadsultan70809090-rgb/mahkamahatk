-- Data awal MahkamahJanthoATK (tanpa akun pengguna).
-- Akun administrator pertama dibuat dengan: python manage.py init-db

INSERT IGNORE INTO roles (code, name, description, permissions) VALUES
('pegawai', 'Pegawai', 'Melihat katalog, mengajukan permintaan, dan memantau permintaan sendiri.',
 '["catalog.view", "request.create", "request.view_own"]'),
('admin_perlengkapan', 'Admin Perlengkapan', 'Mengelola barang, kategori, stok, transaksi, dan laporan.',
 '["items.manage", "categories.manage", "requests.view_all", "requests.process", "stock.manage", "stock.in", "stock.out", "stock.history", "reports.view"]'),
('pejabat', 'Pejabat / Penyetuju', 'Memeriksa, menyetujui, atau menolak permintaan ATK.',
 '["requests.view_all", "approvals.view", "approvals.decide"]'),
('admin_sistem', 'Administrator Sistem', 'Mengelola pengguna, hak akses, unit kerja, pengaturan, dan log aktivitas.',
 '["users.manage", "roles.manage", "units.manage", "settings.manage", "logs.view"]');

INSERT IGNORE INTO units (name) VALUES
('Pimpinan'),
('Hakim'),
('Kepaniteraan'),
('Kesekretariatan'),
('Bagian Umum dan Keuangan'),
('Bagian Perencanaan dan Kepegawaian'),
('Subbagian Teknologi Informasi');

INSERT IGNORE INTO categories (name, description) VALUES
('Alat Tulis', 'Pulpen, pensil, spidol, penghapus, dan alat tulis lainnya.'),
('Kertas dan Buku', 'Berbagai jenis kertas, buku, dan blok nota.'),
('Perlengkapan Kantor', 'Map, ordner, binder, dan perlengkapan arsip.'),
('Peralatan Administrasi', 'Stapler, gunting, pelubang, dan peralatan administrasi.'),
('Perlengkapan Komputer', 'Tinta, flashdisk, dan perlengkapan pendukung komputer.'),
('Kebutuhan Kantor Lainnya', 'Kebutuhan kantor lain yang tidak termasuk kategori di atas.');

INSERT IGNORE INTO settings (setting_key, setting_value) VALUES
('app_name', 'MahkamahJanthoATK'),
('app_tagline', 'Sistem Informasi Permintaan dan Pengelolaan ATK'),
('institution_name', 'Mahkamah Syar''iyah Jantho'),
('institution_address', 'Jantho, Kabupaten Aceh Besar, Aceh'),
('institution_phone', ''),
('institution_email', ''),
('institution_website', ''),
('logo_path', 'img/logo.png'),
('footer_text', 'Dikelola oleh Mahkamah Syar''iyah Jantho');
