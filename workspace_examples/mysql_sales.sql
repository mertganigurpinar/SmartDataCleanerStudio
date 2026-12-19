-- MySQL dump for the Studio JOIN example. All data is fictional.
CREATE TABLE `musteriler` (
    `musteri_id` INT NOT NULL,
    `ad` VARCHAR(80) NOT NULL,
    PRIMARY KEY (`musteri_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `siparisler` (
    `siparis_id` BIGINT NOT NULL,
    `musteri_id` INT NOT NULL,
    `tutar` INT NOT NULL,
    PRIMARY KEY (`siparis_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO `musteriler` VALUES (1, 'Ada'), (2, 'Deniz'), (3, 'Ece');
INSERT INTO `siparisler` VALUES (9007199254740993, 1, 250), (9007199254740995, 1, 180), (104, 2, 320);
