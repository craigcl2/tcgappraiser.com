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
