-- Личный кабинет рейтинга публичности: первая схема.
-- Сущность рейтинга записываем строкой: "c:<отрасль>/<компания>" для компании, "p:<человек>" для человека.

create table users (
  id bigserial primary key,
  email text unique not null,
  name text,
  role text,
  phone text,
  is_admin boolean not null default false,
  consent_at timestamptz,
  created_at timestamptz not null default now(),
  last_login timestamptz
);

create table login_codes (
  id bigserial primary key,
  email text not null,
  code_hash text not null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  attempts int not null default 0,
  used boolean not null default false
);
create index login_codes_email on login_codes (email, created_at desc);

create table sessions (
  token_hash text primary key,
  user_id bigint not null references users(id) on delete cascade,
  csrf text not null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null
);
create index sessions_user on sessions (user_id);

-- Связь пользователя с компанией: подтверждается по домену почты или вручную администратором
create table company_links (
  id bigserial primary key,
  user_id bigint not null references users(id) on delete cascade,
  entity text not null,
  status text not null default 'pending' check (status in ('pending', 'confirmed', 'rejected')),
  method text,
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  decided_by bigint references users(id),
  unique (user_id, entity)
);

create table competitors (
  user_id bigint not null references users(id) on delete cascade,
  entity text not null,
  competitor text not null,
  created_at timestamptz not null default now(),
  primary key (user_id, entity, competitor)
);

-- Логотипы и фото: загружает компания (с согласием) или агентство; на сайт попадают только одобренные
create table media (
  id bigserial primary key,
  entity text not null,
  kind text not null check (kind in ('logo', 'photo')),
  file text not null,
  source text,
  consent boolean not null,
  uploaded_by bigint references users(id),
  status text not null default 'pending' check (status in ('pending', 'approved', 'rejected', 'replaced')),
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  decided_by bigint references users(id)
);
create index media_entity on media (entity, status);

-- Заявки: уточнение данных, удаление из рейтинга, добавление компании
create table requests (
  id bigserial primary key,
  kind text not null check (kind in ('correction', 'removal', 'add_company')),
  entity text,
  email text not null,
  payload jsonb not null,
  domain_match boolean not null default false,
  user_id bigint references users(id),
  status text not null default 'new' check (status in ('new', 'in_work', 'done', 'rejected')),
  note text,
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  decided_by bigint references users(id)
);
create index requests_status on requests (status, created_at desc);

-- Ограничение частоты: ключ "что:кто" и время события
create table rate_events (
  key text not null,
  at timestamptz not null default now()
);
create index rate_events_key on rate_events (key, at);

create table audit_log (
  id bigserial primary key,
  at timestamptz not null default now(),
  actor bigint references users(id),
  action text not null,
  details jsonb
);
