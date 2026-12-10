-- 11.12.2026: удаление из рейтинга с кодом на корпоративную почту, исключения для сайта,
-- очередь отправки в amoCRM, заявки на добавление аккаунта Instagram.

-- Заявка на удаление ждет кода из письма; ссылка на страницу ввода кода - по случайному токену
alter table requests drop constraint if exists requests_status_check;
alter table requests add constraint requests_status_check
  check (status in ('email_pending', 'new', 'in_work', 'done', 'rejected'));
alter table requests add column if not exists confirm_token text unique;
alter table requests add column if not exists email_confirmed_at timestamptz;

create table if not exists request_codes (
  request_id bigint primary key references requests(id) on delete cascade,
  code_hash text not null,
  expires_at timestamptz not null,
  attempts int not null default 0,
  sent_count int not null default 1,
  created_at timestamptz not null default now()
);

-- Что убрано из рейтинга после ручной проверки; сайт берет список при сборке
create table if not exists exclusions (
  entity text primary key,
  request_id bigint references requests(id),
  decided_by bigint references users(id),
  created_at timestamptz not null default now()
);

-- Очередь в amoCRM: заявка сохраняется всегда, отправляется, когда подключен токен; при сбое повторяем
create table if not exists crm_outbox (
  id bigserial primary key,
  kind text not null,
  payload jsonb not null,
  status text not null default 'pending' check (status in ('pending', 'sent', 'failed')),
  attempts int not null default 0,
  last_error text,
  amo_lead_id bigint,
  next_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  sent_at timestamptz
);
create index if not exists crm_outbox_pending on crm_outbox (status, next_at);

create table if not exists settings (
  key text primary key,
  value jsonb not null,
  updated_at timestamptz not null default now()
);

-- Аккаунты Instagram, которые люди сами добавили в рейтинг подписчиков (с согласием)
create table if not exists ig_requests (
  id bigserial primary key,
  handle text not null,
  name text,
  email text,
  source text,
  status text not null default 'new' check (status in ('new', 'collected', 'published', 'rejected', 'removed')),
  note text,
  consent_at timestamptz not null,
  created_at timestamptz not null default now(),
  decided_at timestamptz
);
create unique index if not exists ig_requests_handle on ig_requests (lower(handle)) where status <> 'removed';
