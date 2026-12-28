-- Which webmail user has which calendar. The webmail reads it to know whose it is
CREATE TABLE IF NOT EXISTS dav_agenda_accounts (
  user_id INT UNSIGNED NOT NULL PRIMARY KEY, name VARCHAR(20) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE, zone VARCHAR(64) CHARACTER SET ascii NOT NULL DEFAULT 'UTC'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
