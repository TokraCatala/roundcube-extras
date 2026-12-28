-- The system user that syncs: it logs in without a password because the system already knows who it is, and only reaches these tables
CREATE USER IF NOT EXISTS 'dav-agenda'@localhost IDENTIFIED VIA unix_socket;
GRANT SELECT, INSERT, UPDATE, DELETE ON @@calendaris TO 'dav-agenda'@localhost;
GRANT SELECT, INSERT, UPDATE, DELETE ON @@objectes TO 'dav-agenda'@localhost;
GRANT SELECT, INSERT, UPDATE, DELETE ON @@dies TO 'dav-agenda'@localhost;
GRANT SELECT, INSERT, UPDATE, DELETE ON @@cua TO 'dav-agenda'@localhost;
GRANT SELECT, INSERT, UPDATE, DELETE ON @@contactes TO 'dav-agenda'@localhost;
GRANT SELECT, INSERT, UPDATE, DELETE ON @@notes TO 'dav-agenda'@localhost;
GRANT SELECT, INSERT, UPDATE, DELETE ON @@dades TO 'dav-agenda'@localhost;
GRANT SELECT, INSERT, UPDATE ON @C@ TO 'dav-agenda'@localhost;
