-- Apply only after proposal_inbox.sql in isolated staging.
begin;
create function public.aura_receive_treatment_proposal(
 p_deployment text, p_proposal_id bigint, p_digest text,
 p_client uuid, p_vehicle uuid, p_payload jsonb
) returns uuid
language plpgsql security invoker set search_path = pg_catalog, public
as $$
declare v_row public.aura_treatment_proposal_inbox%rowtype;
begin
 if p_deployment is null or length(p_deployment) not between 1 and 200
 or p_proposal_id is null or p_proposal_id <= 0
 or p_digest is null or p_digest !~ '^[0-9a-f]{64}$'
 or p_client is null or p_vehicle is null
 or p_payload is null or jsonb_typeof(p_payload) <> 'object'
 or octet_length(p_payload::text) > 100000 then
   raise exception 'Invalid proposal envelope' using errcode = '22023';
 end if;
 insert into public.aura_treatment_proposal_inbox
 (source_deployment,source_proposal_id,source_digest,billing_client_id,billing_vehicle_id,payload)
 values (p_deployment,p_proposal_id,p_digest,p_client,p_vehicle,p_payload)
 on conflict (source_deployment,source_proposal_id) do nothing;
 select * into strict v_row from public.aura_treatment_proposal_inbox
 where source_deployment=p_deployment and source_proposal_id=p_proposal_id;
 if v_row.source_digest is distinct from p_digest
 or v_row.billing_client_id is distinct from p_client
 or v_row.billing_vehicle_id is distinct from p_vehicle
 or v_row.payload is distinct from p_payload then
   raise exception 'Conflicting proposal replay' using errcode = '23505';
 end if;
 return v_row.id;
end;
$$;
revoke all on function public.aura_receive_treatment_proposal(text,bigint,text,uuid,uuid,jsonb) from public, anon, authenticated;
grant execute on function public.aura_receive_treatment_proposal(text,bigint,text,uuid,uuid,jsonb) to service_role;
commit;
-- Gateway must independently verify signature, nonce, mapping, digest and schema.
-- Requires READ COMMITTED transaction isolation; no financial writes.
