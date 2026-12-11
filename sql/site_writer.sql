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
