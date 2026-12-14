-- Install beside aura_issue_billing_estimate.sql in Billing, before the Edge update.
-- Only identifiers live here. The native job, invoice and payment remain authoritative.
begin;
-- Pair staff once in Billing. Neither the browser nor Aura supplies a Billing UUID.
create table if not exists public.aura_assessment_advisors (
  advisor_user_id integer primary key check (advisor_user_id > 0),
  billing_user_id uuid not null unique references auth.users(id) on delete cascade,
  paired_at timestamptz not null default now()
);
alter table public.aura_assessment_advisors enable row level security;
revoke all on public.aura_assessment_advisors from public, anon, authenticated, service_role;
grant select on public.aura_assessment_advisors to service_role;

create table if not exists public.aura_assessment_invoices (
  consultation_id integer primary key check (consultation_id > 0),
  ownership_id integer not null check (ownership_id > 0),
  grant_id uuid not null references public.aura_billing_publication_grants(id),
  invoice_id uuid not null unique references public.billing_documents(id)
);
alter table public.aura_assessment_invoices enable row level security;
revoke all on public.aura_assessment_invoices from public, anon, authenticated, service_role;
grant select, insert on public.aura_assessment_invoices to service_role;

create or replace function public.aura_assessment_fee(p_request jsonb)
returns jsonb language plpgsql security invoker set search_path = public, pg_temp
as $fee$
declare
  car integer := (p_request->>'car_id')::integer;
  owner_id integer := (p_request->>'owner_user_id')::integer;
  advisor integer := (p_request->>'advisor_user_id')::integer;
  p_actor uuid;
  consultation integer := (p_request->>'consultation_id')::integer;
  ownership integer := (p_request->>'ownership_id')::integer;
  expected uuid := (p_request->>'invoice_id')::uuid;
  full_vin text := p_request->>'vin';
  opening boolean := p_request->>'action' = 'open_assessment';
  binding aura_billing_publication_grants%rowtype;
  vehicle billing_vehicles%rowtype;
  client uuid;
  candidates uuid[];
  phone_key text;
  link aura_assessment_invoices%rowtype;
  invoice billing_documents%rowtype;
  job billing_jobs%rowtype;
  payment uuid;
  amount_in numeric;
  received date;
  txn text;
  paid numeric;
  rate numeric;
  net numeric;
  label text := 'Vehicle assessment · Consultation #' || consultation;
  audit jsonb;
begin
  if coalesce(car,0)<1 or coalesce(owner_id,0)<1 or coalesce(advisor,0)<1
     or coalesce(consultation,0)<1 or coalesce(ownership,0)<1
     or coalesce(full_vin,'') !~ '^[A-Z0-9]{17}$'
     or coalesce(p_request->>'action','') not in ('open_assessment','record_assessment') then
    raise exception 'Invalid assessment request';
  end if;
  select billing_user_id into p_actor from aura_assessment_advisors where advisor_user_id=advisor;
  if not found then return jsonb_build_object('state','staff_unlinked'); end if;
  -- Use the paired staff identity transaction-locally for native role checks and audit.
  perform set_config('request.jwt.claim.sub', p_actor::text, true);
  if not public.billing_is_admin() then
    return jsonb_build_object('state','staff_unlinked');
  end if;
  audit := jsonb_build_object('aura_advisor_id',advisor,'aura_car_id',car,
    'aura_owner_user_id',owner_id,'consultation_id',consultation,'ownership_id',ownership);

  -- Serialize concurrent first opens (even two different vehicles of one new client).
  perform pg_advisory_xact_lock(4701, owner_id);
  perform pg_advisory_xact_lock(4702, hashtext(full_vin));
  perform pg_advisory_xact_lock(4703, consultation);
  select * into binding from aura_billing_publication_grants
    where aura_car_id=car for update;
  if found then
    if binding.revoked_at is not null or binding.aura_owner_user_id<>owner_id then
      raise sqlstate 'AF001';
    end if;
    select * into vehicle from billing_vehicles where id=binding.billing_vehicle_id for update;
    if not found or vehicle.client_id<>binding.billing_client_id
       or vehicle.aura_vehicle_ref is distinct from car::text
       or regexp_replace(upper(coalesce(vehicle.vin,'')),'[^A-Z0-9]','','g')<>full_vin then
      raise sqlstate 'AF001';
    end if;
  else
    -- Only opening can provision. Never repair a missing binding during payment.
    if not opening or expected is not null then raise sqlstate 'AF001'; end if;
    select array_agg(v.id) into candidates from billing_vehicles v
      where regexp_replace(upper(v.vin),'[^A-Z0-9]','','g')=full_vin
         or v.aura_vehicle_ref=car::text;
    if cardinality(candidates)>1 then raise sqlstate 'AF001'; end if;
    if cardinality(candidates)=1 then
      select * into strict vehicle from billing_vehicles where id=candidates[1] for update;
      if regexp_replace(upper(coalesce(vehicle.vin,'')),'[^A-Z0-9]','','g')<>full_vin
         or coalesce(vehicle.aura_vehicle_ref,'') not in ('',car::text)
         or exists(select 1 from aura_billing_publication_grants where billing_vehicle_id=vehicle.id) then
        raise sqlstate 'AF001';
      end if;
    end if;

    -- Prefer a known owner identity across vehicles. Never infer from name or email.
    select array_agg(distinct billing_client_id) into candidates
      from aura_billing_publication_grants where aura_owner_user_id=owner_id and revoked_at is null;
    if cardinality(candidates)>1 then raise sqlstate 'AF001'; end if;
    client := candidates[1];
    if client is null then
      phone_key := regexp_replace(coalesce(p_request->>'phone',''),'[^0-9]','','g');
      if phone_key !~ '^(0|234)?[789][0-9]{9}$' then raise sqlstate 'AF001'; end if;
      phone_key := right(phone_key,10);
      perform pg_advisory_xact_lock(4704, hashtext(phone_key));
      select array_agg(c.id) into candidates from billing_clients c
       where regexp_replace(c.phone,'[^0-9]','','g') in ('0'||phone_key,'234'||phone_key,phone_key);
      if cardinality(candidates)>1 then raise sqlstate 'AF001'; end if;
      client := candidates[1];
      -- With no prior owner binding or matching VIN, a recycled number alone
      -- cannot attach a new vehicle to an unrelated client's account.
      if client is not null and vehicle.id is null and not exists(
        select 1 from billing_clients c where c.id=client
          and lower(trim(c.name))=nullif(lower(trim(p_request->>'name')),'')
      ) then raise sqlstate 'AF001'; end if;
    end if;
    if (vehicle.id is not null and vehicle.client_id is distinct from client)
       or exists(select 1 from aura_billing_publication_grants where billing_client_id=client
                 and (aura_owner_user_id<>owner_id or revoked_at is not null)) then
      raise sqlstate 'AF001';
    end if;
    if client is null then
      insert into billing_clients(name,phone,created_by)
        values(coalesce(nullif(trim(p_request->>'name'),''),'Aura client #'||owner_id),
               p_request->>'phone',p_actor) returning id into client;
    end if;
    if vehicle.id is null then
      insert into billing_vehicles(client_id,vin,make,model,year,plate,aura_vehicle_ref,created_by)
        values(client,full_vin,p_request->>'make',p_request->>'model',p_request->>'year',
               p_request->>'plate',car::text,p_actor) returning * into vehicle;
    else
      update billing_vehicles set aura_vehicle_ref=car::text,updated_at=now() where id=vehicle.id;
    end if;
    insert into aura_billing_publication_grants
      (aura_car_id,aura_owner_user_id,billing_vehicle_id,billing_client_id,published,verified_by)
      values(car,owner_id,vehicle.id,client,false,'Aura advisor #'||advisor) returning * into binding;
    insert into billing_activity_log(entity_type,entity_id,action,actor_user_id,metadata)
      values('vehicle',vehicle.id,'aura_assessment_vehicle_linked',p_actor,audit);
  end if;

  select * into link from aura_assessment_invoices where consultation_id=consultation;
  if found then
    if link.ownership_id<>ownership or link.grant_id<>binding.id
       or (expected is not null and expected<>link.invoice_id)
       or (not opening and expected is null) then raise sqlstate 'AF002'; end if;
    expected := link.invoice_id;
  end if;
  if expected is not null then
    select * into invoice from billing_documents d
      where d.id=expected and d.doc_type='invoice' and d.client_id=binding.billing_client_id
        and d.vehicle_id=vehicle.id and d.created_by is not null and not d.is_legacy_import
        and d.share_revoked_at is null and d.superseded_at is null
        and exists(select 1 from billing_jobs j where j.id=d.job_id
                   and j.vehicle_id=d.vehicle_id and j.client_id=d.client_id)
        and not exists(select 1 from aura_assessment_invoices a
                       where a.invoice_id=d.id and a.consultation_id<>consultation)
      for update;
    if not found then raise sqlstate 'AF002'; end if;
  end if;
  if opening then
    return jsonb_build_object('state','ready','consultation_id',consultation,'invoice_id',expected);
  end if;

  amount_in := (p_request->>'amount')::numeric;
  received := (p_request->>'paid_on')::date;
  txn := nullif(trim(p_request->>'transaction'),'');
  if coalesce(amount_in,0)<=0 or amount_in>9999999999.99 or round(amount_in,2)<>amount_in
     or received is null or received>(now() at time zone 'Africa/Lagos')::date
     or coalesce(p_request->>'method','') not in ('Bank transfer','Cash','Card')
     or length(txn)>100 then raise sqlstate 'AF002'; end if;
  if txn is not null then
    perform pg_advisory_xact_lock(4705,hashtext(lower(txn)));
    if exists(select 1 from billing_payments where lower(trim(transaction_no))=lower(txn)) then
      return jsonb_build_object('state','duplicate');
    end if;
  end if;

  if expected is null then
    -- Entered fee is gross. Keep Billing's own VAT rules and abort on rounding differences.
    select case when vat_enabled then vat_rate else 0 end into rate from billing_settings where id;
    net := round(amount_in/(1+coalesce(rate,0)/100),2);
    job := public.create_billing_job(jsonb_build_object(
      'client_id',binding.billing_client_id,'vehicle_id',vehicle.id,'title',label,
      'scope','Consultation and assessment only. No repairs authorized.',
      'currency_symbol','₦','selected_option_key','assessment',
      'options',jsonb_build_array(jsonb_build_object('key','assessment','title',label,
        'items',jsonb_build_array(jsonb_build_object('key','assessment-fee','category','labour',
           'description','Vehicle assessment fee','qty',1,'unit_price',net))))));
    expected := public.generate_billing_invoice_from_job(job.id);
    select * into strict invoice from billing_documents where id=expected for update;
    if invoice.total is distinct from amount_in then raise sqlstate 'AF003'; end if;
  else
    select coalesce(sum(amount),0) into paid from billing_payments where invoice_id=expected;
    if invoice.status not in ('issued','sent','overdue','partially_paid')
       or invoice.currency_symbol not in ('₦','NGN')
       or invoice.total is distinct from (p_request->>'expected_total')::numeric
       or invoice.total-paid is distinct from (p_request->>'expected_balance')::numeric
       or amount_in>invoice.total-paid then raise sqlstate 'AF002'; end if;
  end if;
  if link.invoice_id is null then
    insert into aura_assessment_invoices(consultation_id,ownership_id,grant_id,invoice_id)
      values(consultation,ownership,binding.id,expected);
  end if;
  payment := public.record_billing_invoice_payment(
    p_invoice_id=>expected, p_amount=>amount_in,
    p_paid_at=>least(now(),(received+time '12:00') at time zone 'Africa/Lagos'),
    p_payment_method=>p_request->>'method',p_transaction_no=>txn, p_notes=>label);
  if payment is null then raise sqlstate 'AF002'; end if;
  insert into billing_activity_log(entity_type,entity_id,action,actor_user_id,metadata)
    values('payment',payment,'aura_assessment_fee_recorded',p_actor,
           audit||jsonb_build_object('invoice_id',expected));
  return jsonb_build_object('state','recorded','consultation_id',consultation,
                            'invoice_id',expected,'payment_id',payment);
exception
  -- Exceptions roll back the entire operation, including a partially generated job.
  when sqlstate 'AF001' then return jsonb_build_object('state','mapping_conflict');
  when sqlstate 'AF002' then return jsonb_build_object('state','invoice_conflict');
  when sqlstate 'AF003' then return jsonb_build_object('state','total_mismatch');
end;
$fee$;
revoke all on function public.aura_assessment_fee(jsonb) from public, anon, authenticated;
grant execute on function public.aura_assessment_fee(jsonb) to service_role;
commit;
