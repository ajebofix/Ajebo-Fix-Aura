-- Candidate only: requires native Billing contract and mapping integration tests.
begin;
alter table public.aura_treatment_proposal_inbox
 add column approved_by uuid,
 add column approved_at timestamptz,
 add column native_job_id uuid unique,
 add column native_estimate_id uuid unique;
-- No direct authenticated update permission is granted.
-- Approval implementation must invoke native Billing functions under the
-- actual authenticated administrator identity, not the gateway service role.
create function public.aura_proposal_approval_lock(p_inbox_id uuid)
returns public.aura_treatment_proposal_inbox
language plpgsql security definer set search_path = pg_catalog, public
as $$
declare v_row public.aura_treatment_proposal_inbox%rowtype;
begin
 if auth.uid() is null or not coalesce(public.billing_is_admin(),false) then
   raise exception 'Billing administrator required' using errcode='42501';
 end if;
 select * into strict v_row from public.aura_treatment_proposal_inbox
 where id=p_inbox_id for update;
 return v_row;
end;
$$;
-- Internal helper only; no external caller can hold a lock across RPCs.
revoke all on function public.aura_proposal_approval_lock(uuid) from public, anon, authenticated, service_role;
commit;
