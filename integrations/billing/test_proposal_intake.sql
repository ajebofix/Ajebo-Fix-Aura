\set ON_ERROR_STOP on
create role anon;
create role authenticated;
create role service_role bypassrls;
create function public.billing_is_admin() returns boolean language sql stable as $$ select false $$;
\ir proposal_inbox.sql
\ir proposal_intake.sql
set role service_role;
do $$
declare a uuid; b uuid;
begin
 a := public.aura_receive_treatment_proposal('synthetic',1,repeat('a',64),'00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000002','{"options":[]}');
 b := public.aura_receive_treatment_proposal('synthetic',1,repeat('a',64),'00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000002','{"options":[]}');
 if a is distinct from b then raise exception 'Retry created duplicate'; end if;
 begin
 perform public.aura_receive_treatment_proposal('synthetic',1,repeat('b',64),'00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000002','{"options":[]}');
 raise exception 'Conflict accepted';
 exception when unique_violation then null;
 end;
 if (select count(*) from public.aura_treatment_proposal_inbox) <> 1 then raise exception 'Unexpected row count'; end if;
end $$;
reset role;
set role authenticated;
do $$ begin
 if (select count(*) from public.aura_treatment_proposal_inbox) <> 0 then raise exception 'Non-admin disclosure'; end if;
 if has_function_privilege(current_user,'public.aura_receive_treatment_proposal(text,bigint,text,uuid,uuid,jsonb)','EXECUTE') then raise exception 'Unauthorized intake permission'; end if;
end $$;
reset role;
