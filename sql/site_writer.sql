-- The account uploads and "delete my data" use. It can change only the rows of the user named in
-- app.user_id, and it cannot touch the catalog or prices. The chat never uses it. Safe to re-run.
do $$ begin
    create role app_writer nologin nobypassrls;
exception when duplicate_object then null;
end $$;
grant usage on schema app to app_writer;
grant select, insert, delete on app.holdings, app.card_matches to app_writer;

drop policy if exists adds_own on app.holdings;
create policy adds_own on app.holdings for insert to app_writer
    with check (user_id = nullif(current_setting('app.user_id', true), '')::uuid);
drop policy if exists removes_own on app.holdings;
create policy removes_own on app.holdings for delete to app_writer
    using (user_id = nullif(current_setting('app.user_id', true), '')::uuid);

drop policy if exists adds_own on app.card_matches;
create policy adds_own on app.card_matches for insert to app_writer
    with check (user_id = nullif(current_setting('app.user_id', true), '')::uuid);
drop policy if exists removes_own on app.card_matches;
create policy removes_own on app.card_matches for delete to app_writer
    using (user_id = nullif(current_setting('app.user_id', true), '')::uuid);

-- Daily use, for the limits. One row per day for everyone ('all') and one per visitor. It holds counts
-- only, and random visitor ids, so it needs no row-level rules.
create table if not exists app.usage_daily (
    day        date   not null,
    who        text   not null,
    questions  int    not null default 0,
    uploads    int    not null default 0,
    tokens_in  bigint not null default 0,
    tokens_out bigint not null default 0,
    primary key (day, who)
);
grant select, insert, update on app.usage_daily to app_writer;

-- Feedback from the contact page. The writer can add messages but not read them; you read them as admin.
alter table app.usage_daily add column if not exists feedback int not null default 0;
create table if not exists app.feedback (
    id       bigserial primary key,
    sent_at  timestamptz not null default now(),
    message  text not null,
    reply_to text
);
grant insert on app.feedback to app_writer;
grant usage on sequence app.feedback_id_seq to app_writer;

-- Chats, kept 30 days to find mistakes. The writer can add a visitor's chats and delete them, and delete
-- anyone's once they are 30 days old. It cannot read what was said; you read them as admin.
create table if not exists app.chat_log (
    id       bigserial primary key,
    day      date   not null,          -- no time, so it can't easily be matched to the server's request log
    user_id  uuid   not null,
    question text   not null,
    answer   text,                     -- null when the visitor has a saved collection
    outcome  text   not null,          -- answered, off_topic, unverified, ...
    tools    text[] not null default '{}'
);
create index if not exists chat_log_day on app.chat_log (day);
create index if not exists chat_log_user on app.chat_log (user_id);
alter table app.chat_log enable row level security;
grant insert, delete on app.chat_log to app_writer;
grant select (user_id, day) on app.chat_log to app_writer;      -- enough to pick rows to delete
grant usage on sequence app.chat_log_id_seq to app_writer;

drop policy if exists adds_own on app.chat_log;
create policy adds_own on app.chat_log for insert to app_writer
    with check (user_id = nullif(current_setting('app.user_id', true), '')::uuid);
drop policy if exists finds_own_or_old on app.chat_log;
create policy finds_own_or_old on app.chat_log for select to app_writer
    using (user_id = nullif(current_setting('app.user_id', true), '')::uuid
           or day <= (now() at time zone 'America/Los_Angeles')::date - 30);
drop policy if exists removes_own_or_old on app.chat_log;
create policy removes_own_or_old on app.chat_log for delete to app_writer
    using (user_id = nullif(current_setting('app.user_id', true), '')::uuid
           or day <= (now() at time zone 'America/Los_Angeles')::date - 30);
