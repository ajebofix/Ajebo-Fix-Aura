-- Additive, service-only identity and commercial handoff.
-- No payment, invoice issue, estimate issue or client publication occurs here.
begin;
-- Reconcile existing numbering without renumbering any issued records.
-- Serialize against the normal counter updates during the short migration.
lock table public.billing_workflow_counters in share row exclusive mode;
insert into public.billing_workflow_counters(kind,counter_year,current_value)
select kind, number_year, max(number_suffix) from (
    select 'job'::text as kind, split_part(job_number,'-',2)::int as number_year,
           split_part(job_number,'-',3)::int as number_suffix
      from public.billing_jobs where job_number ~ '^JOB-[0-9]{4}-[0-9]{1,9}$'
    union all
    select 'sow', split_part(sow_number,'-',2)::int, split_part(sow_number,'-',3)::int
      from public.billing_jobs where sow_number ~ '^SOW-[0-9]{4}-[0-9]{1,9}$'
) existing_numbers group by kind,number_year
on conflict(kind,counter_year) do update set current_value=greatest(
    public.billing_workflow_counters.current_value,excluded.current_value);
create table if not exists public.aura_billing_client_links (
    aura_owner_user_id integer primary key check (aura_owner_user_id > 0),
    billing_client_id uuid not null unique references public.billing_clients(id),
    created_at timestamptz not null default now()
);
create table if not exists public.aura_billing_assessment_jobs (
    consultation_id integer not null check (consultation_id > 0),
    purpose text not null check (purpose in ('assessment_fee','repair_estimate')),
    grant_id uuid not null references public.aura_billing_publication_grants(id),
    ownership_id integer not null check (ownership_id > 0),
    job_id uuid not null unique references public.billing_jobs(id),
    primary key(consultation_id,purpose)
);
alter table public.aura_billing_client_links enable row level security;
alter table public.aura_billing_assessment_jobs enable row level security;
revoke all on public.aura_billing_client_links, public.aura_billing_assessment_jobs from public, anon, authenticated;
grant select,insert on public.aura_billing_client_links, public.aura_billing_assessment_jobs to service_role;

create or replace function public.aura_native_handoff(p_request jsonb)
returns jsonb language plpgsql security invoker set search_path=public,pg_temp
as $$
declare
    act text := p_request->>'action';
    owner_id int := (p_request->>'owner_user_id')::int;
    advisor_id int := (p_request->>'advisor_user_id')::int;
    car int := (p_request->>'car_id')::int;
    ownership int := (p_request->>'ownership_id')::int;
    consultation int := (p_request->>'consultation_id')::int;
    actor uuid;
    client uuid;
    ids uuid[];
    full_vin text := p_request->>'vin';
    phone_value text := regexp_replace(coalesce(p_request->>'phone',''),'[^0-9]','','g');
    nm text := trim(coalesce(p_request->>'name',''));
    email_value text := nullif(lower(trim(p_request->>'email')),'');
    binding public.aura_billing_publication_grants%rowtype;
    vehicle public.billing_vehicles%rowtype;
    linked_job public.aura_billing_assessment_jobs%rowtype;
    native_job public.billing_jobs%rowtype;
    native_doc uuid;
    v_purpose text := p_request->>'purpose';
    result jsonb;
begin
    if coalesce(owner_id,0)<1 or coalesce(advisor_id,0)<1 or
       coalesce(act,'') not in ('sync_client','sync_vehicle','open_native_billing') then
       raise exception 'Invalid request';
    end if;
    select billing_user_id into actor from aura_assessment_advisors where advisor_user_id=advisor_id;
    if actor is null then return jsonb_build_object('state','staff_unlinked'); end if;
    perform set_config('request.jwt.claim.sub',actor::text,true);
    if not public.billing_is_admin() then return jsonb_build_object('state','staff_unlinked'); end if;
    perform pg_advisory_xact_lock(4701,owner_id);
    if act <> 'sync_client' then
       if coalesce(car,0)<1 or coalesce(ownership,0)<1 or coalesce(full_vin,'') !~ '^[A-Z0-9]{17}$' then
          raise sqlstate 'AF001';
       end if;
       perform pg_advisory_xact_lock(4702,hashtext(full_vin));
       select * into binding from aura_billing_publication_grants where aura_car_id=car for update;
       if found and (binding.revoked_at is not null or binding.aura_owner_user_id<>owner_id) then raise sqlstate 'AF001'; end if;
       select array_agg(id) into ids from billing_vehicles
        where regexp_replace(upper(coalesce(vin,'')),'[^A-Z0-9]','','g')=full_vin or aura_vehicle_ref=car::text;
       if cardinality(ids)>1 then raise sqlstate 'AF001'; end if;
       if cardinality(ids)=1 then
          select * into vehicle from billing_vehicles where id=ids[1] for update;
          if regexp_replace(upper(coalesce(vehicle.vin,'')),'[^A-Z0-9]','','g')<>full_vin or
             coalesce(vehicle.aura_vehicle_ref,'') not in ('',car::text) then raise sqlstate 'AF001'; end if;
       end if;
    end if;

    select array_agg(distinct billing_client_id) into ids from (
       select billing_client_id from aura_billing_client_links where aura_owner_user_id=owner_id
       union
       select billing_client_id from aura_billing_publication_grants where aura_owner_user_id=owner_id and revoked_at is null
    ) mapped;
    if cardinality(ids)>1 then raise sqlstate 'AF001'; end if;
    client := ids[1];
    if client is null then
       if length(nm) not between 1 and 120 or length(phone_value) not between 7 and 20 then raise sqlstate 'AF001'; end if;
       if phone_value ~ '^(0|234)?[789][0-9]{9}$' then phone_value:=right(phone_value,10); end if;
       perform pg_advisory_xact_lock(4704,hashtext(phone_value));
       if email_value is not null then perform pg_advisory_xact_lock(4710,hashtext(email_value)); end if;
       select array_agg(c.id) into ids from billing_clients c
        where regexp_replace(coalesce(c.phone,''),'[^0-9]','','g')=phone_value
           or (phone_value ~ '^[789][0-9]{9}$' and regexp_replace(coalesce(c.phone,''),'[^0-9]','','g') in ('0'||phone_value,'234'||phone_value))
           or (email_value is not null and lower(trim(c.email))=email_value);
       if cardinality(ids)>1 then raise sqlstate 'AF001'; end if;
       client:=ids[1];
       if client is not null and not exists(select 1 from billing_clients c where c.id=client
          and lower(trim(c.name))=lower(nm)
          and (email_value is null or nullif(trim(c.email),'') is null or lower(trim(c.email))=email_value)
          and (regexp_replace(coalesce(c.phone,''),'[^0-9]','','g')=phone_value or
              (phone_value ~ '^[789][0-9]{9}$' and regexp_replace(coalesce(c.phone,''),'[^0-9]','','g') in ('0'||phone_value,'234'||phone_value)))) then
          raise sqlstate 'AF001';
       end if;
       if vehicle.id is not null and vehicle.client_id is distinct from client then raise sqlstate 'AF001'; end if;
       if client is null then
          insert into billing_clients(name,phone,email,created_by)
          values(nm,p_request->>'phone',email_value,actor) returning id into client;
       end if;
    end if;
    if exists(select 1 from aura_billing_client_links where billing_client_id=client and aura_owner_user_id<>owner_id)
       or exists(select 1 from aura_billing_publication_grants where billing_client_id=client and aura_owner_user_id<>owner_id) then
       raise sqlstate 'AF001';
    end if;
    insert into aura_billing_client_links(aura_owner_user_id,billing_client_id) values(owner_id,client)
       on conflict (aura_owner_user_id) do nothing;
    result:=jsonb_build_object('state','ready','owner_user_id',owner_id,'client_id',client);
    if act='sync_client' then return result; end if;
    if vehicle.id is not null and vehicle.client_id<>client then raise sqlstate 'AF001'; end if;
    if binding.id is not null then
       if vehicle.id is distinct from binding.billing_vehicle_id or client is distinct from binding.billing_client_id
          or vehicle.aura_vehicle_ref is distinct from car::text then raise sqlstate 'AF001'; end if;
    else
       if vehicle.id is not null and exists(select 1 from aura_billing_publication_grants where billing_vehicle_id=vehicle.id) then raise sqlstate 'AF001'; end if;
       if vehicle.id is null then
          insert into billing_vehicles(client_id,vin,make,model,year,plate,color,aura_vehicle_ref,created_by)
          values(client,full_vin,p_request->>'make',p_request->>'model',p_request->>'year',p_request->>'plate',p_request->>'color',car::text,actor)
          returning * into vehicle;
       else
          update billing_vehicles set aura_vehicle_ref=car::text, updated_at=now() where id=vehicle.id;
       end if;
       insert into aura_billing_publication_grants(aura_car_id,aura_owner_user_id,billing_vehicle_id,billing_client_id,published,verified_by)
          values(car,owner_id,vehicle.id,client,false,'Aura advisor #'||advisor_id) returning * into binding;
       insert into billing_activity_log(entity_type,entity_id,action,actor_user_id,metadata)
          values('vehicle',vehicle.id,'aura_vehicle_synced',actor,jsonb_build_object('aura_car_id',car,'aura_owner_user_id',owner_id));
    end if;
    result:=result||jsonb_build_object('car_id',car,'vehicle_id',vehicle.id);
    if act='sync_vehicle' then return result; end if;
    if coalesce(consultation,0)<1 or coalesce(v_purpose,'') not in ('assessment_fee','repair_estimate') then raise sqlstate 'AF002'; end if;
    perform pg_advisory_xact_lock(4703,consultation);
    if v_purpose='repair_estimate' then
       if jsonb_typeof(p_request->'options') is distinct from 'array'
          or jsonb_array_length(p_request->'options') not between 1 and 3 then raise sqlstate 'AF002'; end if;
       if exists(select 1 from jsonb_array_elements(p_request->'options') o
           where coalesce(o->>'key','') not in ('A','B','C') or jsonb_typeof(o->'items') is distinct from 'array') then raise sqlstate 'AF002'; end if;
       if (select count(*) from jsonb_array_elements(p_request->'options') o, jsonb_array_elements(o->'items') elem)>20
          or exists(select 1 from jsonb_array_elements(p_request->'options') o, jsonb_array_elements(o->'items') elem
             where coalesce(elem->>'category','') not in ('parts','labour','subcontracted','logistics')
                or coalesce(elem->>'description','')='' or length(elem->>'description')>500
                or coalesce((elem->>'qty')::numeric,0)<=0 or (elem->>'unit_price')::numeric is distinct from 0::numeric)
          then raise sqlstate 'AF002'; end if;
       if nullif(p_request->>'estimate_id','') is not null then
          native_doc:=(p_request->>'estimate_id')::uuid;
          if not exists(select 1 from billing_documents where id=native_doc and doc_type='estimate'
             and client_id=client and vehicle_id=vehicle.id and superseded_at is null and share_revoked_at is null and not is_legacy_import)
             then raise sqlstate 'AF002'; end if;
          return result||jsonb_build_object('consultation_id',consultation,'document_id',native_doc);
       end if;
    end if;
    -- Existing exact fee reference always wins over creating a second job.
    if v_purpose='assessment_fee' then
       select ai.invoice_id into native_doc from aura_assessment_invoices ai
         where ai.consultation_id=consultation and ai.grant_id=binding.id and ai.ownership_id=ownership;
       if native_doc is null and nullif(p_request->>'invoice_id','') is not null then
          native_doc:=(p_request->>'invoice_id')::uuid;
       end if;
       if native_doc is not null then
          if exists(select 1 from aura_assessment_invoices ai where ai.consultation_id=consultation and (ai.ownership_id<>ownership or ai.grant_id<>binding.id or ai.invoice_id<>native_doc)) then raise sqlstate 'AF002'; end if;
          if not exists(select 1 from billing_documents where id=native_doc and doc_type='invoice' and client_id=client
            and vehicle_id=vehicle.id and superseded_at is null and share_revoked_at is null and not is_legacy_import
            and not exists(select 1 from aura_assessment_invoices ai where ai.invoice_id=native_doc and ai.consultation_id<>consultation))
            then raise sqlstate 'AF002'; end if;
          insert into aura_assessment_invoices(consultation_id,ownership_id,grant_id,invoice_id)
             values(consultation,ownership,binding.id,native_doc) on conflict (consultation_id) do nothing;
          return result||jsonb_build_object('consultation_id',consultation,'document_id',native_doc);
       end if;
    end if;
    select * into linked_job from aura_billing_assessment_jobs j where j.consultation_id=consultation and j.purpose=v_purpose;
    if found then
       if linked_job.grant_id<>binding.id or linked_job.ownership_id<>ownership then raise sqlstate 'AF002'; end if;
       select * into native_job from billing_jobs where id=linked_job.job_id and client_id=client and vehicle_id=vehicle.id;
       if not found then raise sqlstate 'AF002'; end if;
    else
       -- Avoid inventing a new fee when this vehicle already has an unmatched active invoice.
       if v_purpose='assessment_fee' and exists(select 1 from billing_documents where client_id=client and vehicle_id=vehicle.id
          and doc_type='invoice' and status not in ('cancelled','superseded','void') and not is_legacy_import) then
          return result||jsonb_build_object('state','invoice_review_required');
       end if;
       native_job:=public.create_billing_job(jsonb_build_object('client_id',client,'vehicle_id',vehicle.id,
          'title',case when v_purpose='assessment_fee' then 'Vehicle assessment' else 'Repair estimate' end||' · Aura consultation #'||consultation,
          'scope',case when v_purpose='assessment_fee' then 'Assessment only; repairs not authorized.' else left(coalesce(p_request->>'scope',''),12000) end,
          'status','draft','currency_symbol','₦','options',case when v_purpose='assessment_fee' then
             jsonb_build_array(jsonb_build_object('key','A','title','Assessment fee','items',
               jsonb_build_array(jsonb_build_object('key','fee','category','labour','description','Vehicle assessment fee — price required','qty',1,'unit_price',0))))
             else p_request->'options' end,
          'selected_option_key',case when v_purpose='assessment_fee' then 'A' else p_request->'options'->0->>'key' end));
       insert into aura_billing_assessment_jobs(consultation_id,purpose,grant_id,ownership_id,job_id)
          values(consultation,v_purpose,binding.id,ownership,native_job.id);
    end if;
    -- Existing native documents on this exact job can be opened directly.
    select array_agg(id) into ids from billing_documents where job_id=native_job.id and client_id=client and vehicle_id=vehicle.id
      and doc_type=case when v_purpose='assessment_fee' then 'invoice' else 'estimate' end
      and superseded_at is null and share_revoked_at is null and status not in ('cancelled','superseded','void');
    if cardinality(ids)>1 then raise sqlstate 'AF002'; end if;
    native_doc:=ids[1];
    if native_doc is not null and v_purpose='assessment_fee' then
       insert into aura_assessment_invoices(consultation_id,ownership_id,grant_id,invoice_id) values(consultation,ownership,binding.id,native_doc)
       on conflict (consultation_id) do nothing;
    end if;
    return result||jsonb_build_object('consultation_id',consultation,'job_id',native_job.id,'document_id',native_doc);
exception
    when sqlstate 'AF001' then return jsonb_build_object('state','mapping_conflict');
    when sqlstate 'AF002' then return jsonb_build_object('state','invoice_conflict');
end;
$$;
revoke all on function public.aura_native_handoff(jsonb) from public,anon,authenticated;
grant execute on function public.aura_native_handoff(jsonb) to service_role;
commit;
