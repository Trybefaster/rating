-- 18.12.2026: данные рейтинга переезжают из файлов в базу.
-- Компании, люди, издания, публикации с упоминаниями, расчеты по периодам, Instagram.
-- Ключ сущности тот же, что в кабинете: "c:<отрасль>/<компания>" и "p:<человек>".

create table if not exists sectors (
  id text primary key,
  title text not null,
  pos int not null default 0
);

create table if not exists companies (
  entity text primary key,
  sector text not null references sectors(id),
  slug text not null,
  name text not null,
  full_name text,
  -- правила поиска в СМИ: список регулярных выражений; excludes - что не считать (однофамильцы, чужие организации)
  patterns jsonb not null default '[]',
  excludes jsonb not null default '[]',
  -- российские новости без казахстанского контекста в счет не идут (Яндекс, Ozon, Wildberries, Chery, Haval)
  need_kz_context boolean not null default false,
  domains jsonb not null default '[]',
  site text,
  instagram text,
  -- поля профиля, которые заполняет подтвержденный представитель (после проверки администратором)
  about text,
  press_contact text,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (sector, slug)
);

create table if not exists people (
  entity text primary key,
  slug text not null unique,
  name text not null,
  -- first: первое лицо компании; owner: владелец или основатель; top: топ-менеджер; board: совет директоров
  kind text not null default 'top' check (kind in ('first', 'owner', 'top', 'board')),
  patterns jsonb not null default '[]',
  excludes jsonb not null default '[]',
  instagram text,
  about text,
  source text,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists person_roles (
  person text not null references people(entity) on delete cascade,
  company text not null references companies(entity) on delete cascade,
  role text not null,
  is_first boolean not null default false,
  -- откуда должность: страница руководства на сайте компании, публикация, заявка владельца профиля
  source text,
  source_url text,
  checked_at date,
  primary key (person, company, role)
);
create index if not exists person_roles_company on person_roles (company);

create table if not exists outlets (
  id text primary key,
  title text,
  -- вес издания по охвату: A 1.0, B 0.6, C 0.3
  tier text not null default 'B' check (tier in ('A', 'B', 'C')),
  weight real not null default 0.6,
  active boolean not null default true
);

create table if not exists articles (
  id bigserial primary key,
  outlet text not null references outlets(id),
  url text not null unique,
  title text not null,
  published date not null,
  lang text,
  added_at timestamptz not null default now()
);
create index if not exists articles_published on articles (published);
create index if not exists articles_outlet on articles (outlet, published);

create table if not exists mentions (
  article_id bigint not null references articles(id) on delete cascade,
  entity text not null,
  in_title boolean not null default false,
  -- тональность по отношению к сущности: -1 негатив, 0 нейтрально, 1 позитив
  tone smallint not null default 0 check (tone in (-1, 0, 1)),
  -- российская новость без казахстанского контекста: хранится, но в счет не идет
  ru_only boolean not null default false,
  primary key (article_id, entity)
);
create index if not exists mentions_entity on mentions (entity);

-- Один расчет рейтинга: окно из шести полных месяцев
create table if not exists rating_runs (
  id bigserial primary key,
  period_start date not null,
  period_end date not null,
  months jsonb not null,
  articles_total int not null,
  outlets_total int not null,
  note text,
  built_at timestamptz not null default now(),
  published_at timestamptz,
  unique (period_start, period_end, built_at)
);

create table if not exists scores (
  run_id bigint not null references rating_runs(id) on delete cascade,
  entity text not null,
  -- для компании: отрасль; для человека: first, owner или team
  pool text not null,
  idx int not null,
  rank int,
  articles int not null default 0,
  in_title int not null default 0,
  stories int not null default 0,
  wstories real not null default 0,
  outlets int not null default 0,
  months jsonb not null default '[]',
  tone jsonb not null default '{}',
  top_outlets jsonb not null default '[]',
  idx_prev int,
  idx_last int,
  rank_prev int,
  rank_last int,
  ru_excluded int not null default 0,
  extra jsonb not null default '{}',
  primary key (run_id, entity)
);
create index if not exists scores_entity on scores (entity);

-- Instagram: аккаунты, еженедельные снимки показателей, посты за год
create table if not exists ig_accounts (
  handle text primary key,
  entity text,
  kind text not null check (kind in ('person', 'brand', 'subscriber')),
  name text,
  verified boolean,
  note text,
  active boolean not null default true,
  created_at timestamptz not null default now()
);
create index if not exists ig_accounts_entity on ig_accounts (entity);

create table if not exists ig_snapshots (
  handle text not null references ig_accounts(handle) on delete cascade,
  taken date not null,
  followers int,
  posts_year int,
  metrics jsonb not null default '{}',
  idx int,
  rank int,
  primary key (handle, taken)
);

create table if not exists ig_posts (
  handle text not null references ig_accounts(handle) on delete cascade,
  code text not null,
  taken_at timestamptz,
  kind text,
  likes int,
  comments int,
  views int,
  coauthored boolean,
  caption text,
  extra jsonb not null default '{}',
  primary key (handle, code)
);
create index if not exists ig_posts_time on ig_posts (handle, taken_at desc);

-- Правки профиля от подтвержденного представителя: применяются после проверки администратором
create table if not exists profile_edits (
  id bigserial primary key,
  entity text not null,
  user_id bigint not null references users(id) on delete cascade,
  fields jsonb not null,
  status text not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
  note text,
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  decided_by bigint references users(id)
);
create index if not exists profile_edits_status on profile_edits (status, created_at desc);

-- Скачивания закрытых файлов (PDF-паспорт после регистрации): кто, что и когда
create table if not exists downloads (
  id bigserial primary key,
  user_id bigint references users(id) on delete set null,
  entity text,
  file text not null,
  at timestamptz not null default now()
);
create index if not exists downloads_user on downloads (user_id, at desc);

-- Заявки: добавился вид "добавить человека" и "подтвердить, что профиль мой"
alter table requests drop constraint if exists requests_kind_check;
alter table requests add constraint requests_kind_check
  check (kind in ('correction', 'removal', 'add_company', 'add_person'));

-- Подписка: тариф и срок действия; оплата подключается позже, пока доступ выдает администратор
create table if not exists subscriptions (
  id bigserial primary key,
  user_id bigint not null references users(id) on delete cascade,
  plan text not null,
  status text not null default 'active' check (status in ('active', 'expired', 'cancelled')),
  starts_at timestamptz not null default now(),
  ends_at timestamptz,
  source text,
  note text,
  created_at timestamptz not null default now()
);
create index if not exists subscriptions_user on subscriptions (user_id, status);
