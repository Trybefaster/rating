-- База Marco Travel. SQLite, один файл в томе /data.
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS destinations(id TEXT PRIMARY KEY, name TEXT NOT NULL, country TEXT, flight TEXT, hours REAL, visa TEXT, season TEXT NOT NULL, why TEXT NOT NULL,
  sea TEXT, plus TEXT, minus TEXT, price_note TEXT, avg_check INTEGER, requests INTEGER, notes TEXT, sources TEXT, checked TEXT);
CREATE TABLE IF NOT EXISTS operators(id TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL, contract TEXT, api TEXT, share_almaty REAL, note TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS hotels(id TEXT PRIMARY KEY, name TEXT NOT NULL, place TEXT NOT NULL REFERENCES destinations(id), area TEXT, stars INTEGER, links TEXT, updated TEXT);
-- Признак отеля из отзывов: value -1 плохо, 0 спорно, 1 хорошо; confidence 0..1
CREATE TABLE IF NOT EXISTS hotel_features(hotel_id TEXT NOT NULL REFERENCES hotels(id), feature TEXT NOT NULL, value INTEGER NOT NULL CHECK(value IN(-1,0,1)), confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1),
  mentions INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '', months TEXT NOT NULL DEFAULT '', sources TEXT NOT NULL DEFAULT '[]', seen_from TEXT, seen_to TEXT, updated TEXT NOT NULL, PRIMARY KEY(hotel_id, feature));
CREATE TABLE IF NOT EXISTS reviews_raw(id INTEGER PRIMARY KEY, hotel_id TEXT, source TEXT NOT NULL, url TEXT, published TEXT, gist TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '[]', added TEXT NOT NULL, UNIQUE(source, url, gist));
CREATE TABLE IF NOT EXISTS tours(id TEXT PRIMARY KEY, operator TEXT NOT NULL, hotel TEXT NOT NULL, hotel_id TEXT, stars INTEGER, place TEXT NOT NULL, date TEXT NOT NULL, nights INTEGER NOT NULL, meal TEXT, adults INTEGER, kids TEXT,
  price INTEGER NOT NULL CHECK(price > 0), currency TEXT NOT NULL DEFAULT '₸', url TEXT, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS tours_place ON tours(place, date, price);
CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY, created TEXT NOT NULL, kind TEXT NOT NULL, tour TEXT NOT NULL, name TEXT NOT NULL, phone TEXT NOT NULL, people TEXT, comment TEXT, tg_id TEXT, tg_username TEXT, src TEXT,
  status TEXT NOT NULL DEFAULT 'новая', forwarded TEXT NOT NULL DEFAULT 'ждёт', tries INTEGER NOT NULL DEFAULT 0, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(day TEXT NOT NULL, event TEXT NOT NULL, src TEXT NOT NULL DEFAULT '', tg INTEGER NOT NULL DEFAULT 0, n INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(day, event, src, tg));
CREATE TABLE IF NOT EXISTS sync_log(id INTEGER PRIMARY KEY, started TEXT NOT NULL, job TEXT NOT NULL, ok INTEGER NOT NULL, rows INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '');
-- «Сколько вышло»: настоящие траты людей, публикуются только после проверки
CREATE TABLE IF NOT EXISTS trips(id INTEGER PRIMARY KEY, created TEXT NOT NULL, place TEXT NOT NULL, month INTEGER, nights INTEGER, people TEXT, tour_cost INTEGER, spent INTEGER, note TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'форма', status TEXT NOT NULL DEFAULT 'новая');
-- Контент-машина
CREATE TABLE IF NOT EXISTS plan(code TEXT PRIMARY KEY, date TEXT NOT NULL, persona TEXT NOT NULL, title TEXT NOT NULL, about TEXT, rubric TEXT, place TEXT, cta TEXT, link TEXT, viral TEXT, status TEXT NOT NULL DEFAULT 'идея');
CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, code TEXT NOT NULL DEFAULT '', channel TEXT NOT NULL DEFAULT 'threads', text TEXT NOT NULL, image TEXT NOT NULL DEFAULT '', publish_at TEXT, status TEXT NOT NULL DEFAULT 'черновик'
  CHECK(status IN('черновик','на согласовании','согласован','публикуется','опубликован','отклонён','ошибка')), approved_by TEXT, approved_at TEXT, remote_id TEXT, published_at TEXT, note TEXT NOT NULL DEFAULT '', created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS replies(id TEXT PRIMARY KEY, post_id INTEGER NOT NULL REFERENCES posts(id), author TEXT NOT NULL, text TEXT NOT NULL, ts TEXT, topic TEXT NOT NULL DEFAULT '', added TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS metrics(post_id INTEGER NOT NULL REFERENCES posts(id), ts TEXT NOT NULL, views INTEGER, likes INTEGER, replies INTEGER, reposts INTEGER, quotes INTEGER, shares INTEGER, PRIMARY KEY(post_id, ts));
CREATE TABLE IF NOT EXISTS insights(id INTEGER PRIMARY KEY, week TEXT NOT NULL, text TEXT NOT NULL, created TEXT NOT NULL);
