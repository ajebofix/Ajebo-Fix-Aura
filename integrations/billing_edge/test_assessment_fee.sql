-- Disposable synthetic Billing database only. Seed one test admin with this UUID first.
begin;
insert into public.aura_assessment_advisors(advisor_user_id,billing_user_id)
  values(13,'f13a5a4b-0000-4000-9000-000000000001');
set local role service_role;
do $test$
declare
  actor uuid := 'f13a5a4b-0000-4000-9000-000000000001';
  ctx jsonb := '{"car_id":11,"owner_user_id":12,"advisor_user_id":13,"consultation_id":14,
    "ownership_id":15,"vin":"AURATEST000000001","action":"open_assessment","name":"Synthetic",
    "phone":"+2348000000001","make":"Example","model":"Demo","year":"2025","plate":"TEST"}';
  pay jsonb := jsonb_build_object('action','record_assessment','amount','50000.50',
    'method','Bank transfer','paid_on',current_date,'transaction','TEST-REF-1');
  res jsonb;
  doc uuid;
  second_ctx jsonb;
  native_job billing_jobs%rowtype;
  known_client uuid;
  known_vehicle uuid;
begin
  assert not exists(select from billing_vehicles), 'Use an empty test database';
  assert not has_function_privilege('authenticated','aura_assessment_fee(jsonb)','execute');
  assert not has_table_privilege('anon','aura_assessment_invoices','select');
  assert not has_table_privilege('authenticated','aura_assessment_advisors','select');
  assert not has_table_privilege('service_role','aura_assessment_advisors','insert');
  assert aura_assessment_fee(ctx||'{"advisor_user_id":1}')->>'state'='staff_unlinked';
  assert aura_assessment_fee(ctx||pay)->>'state'='mapping_conflict';
  assert aura_assessment_fee(ctx)->>'state'='ready';
  assert aura_assessment_fee(ctx)->>'state'='ready';
  assert (select count(*) from billing_vehicles)=1 and (select count(*) from billing_clients)=1;
  assert not exists(select from aura_billing_publication_grants where published);
  assert not exists(select from billing_documents) and not exists(select from billing_payments);
  assert aura_assessment_fee(ctx||'{"owner_user_id":91}')->>'state'='mapping_conflict';
  assert aura_assessment_fee(ctx||'{"vin":"AURATEST000000002"}')->>'state'='mapping_conflict';
  res := aura_assessment_fee(ctx||pay);
  assert res->>'state'='recorded',res::text;
  doc := (res->>'invoice_id')::uuid;
  assert (select total=50000.50 and status='paid' and amount_paid=total and created_by=actor
          from billing_documents where id=doc);
  assert (select count(*) from billing_jobs)=1;
  -- Lost response, double tap and stale submission.
  assert (aura_assessment_fee(ctx)->>'invoice_id')::uuid=doc;
  assert aura_assessment_fee(ctx||pay)->>'state'='invoice_conflict';
  assert aura_assessment_fee(ctx||pay||jsonb_build_object('invoice_id',doc,'transaction',''))->>'state'='invoice_conflict';
  second_ctx := ctx||'{"consultation_id":16}';
  assert aura_assessment_fee(second_ctx||pay)->>'state'='duplicate';
  assert aura_assessment_fee(second_ctx||jsonb_build_object('invoice_id',doc))->>'state'='invoice_conflict';
  assert (select count(*) from billing_payments)=1;
  update billing_settings set vat_enabled=true,vat_rate=7.5 where id;
  res := aura_assessment_fee(second_ctx||pay||'{"transaction":"TEST-2","amount":"10750.00"}');
  assert res->>'state'='recorded',res::text;
  assert (select vat_amount=750 and total=10750 and status='paid' from billing_documents
          where id=(res->>'invoice_id')::uuid);
  assert (select count(*) from billing_vehicles)=1;
  -- Reuse an existing, unbound VIN with matching client. Never move it to a different client.
  insert into billing_clients(name,phone) values('Other','08000000002') returning id into known_client;
  insert into billing_vehicles(client_id,vin) values(known_client,'AURATEST000000002') returning id into known_vehicle;
  second_ctx := ctx||'{"consultation_id":20,"car_id":21,"owner_user_id":22,"ownership_id":23,
                      "vin":"AURATEST000000002","phone":"08000000003","name":"Other"}';
  assert aura_assessment_fee(second_ctx)->>'state'='mapping_conflict';
  second_ctx := second_ctx||'{"phone":"+2348000000002"}';
  assert aura_assessment_fee(second_ctx||'{"vin":"AURATEST000000003","name":"Wrong"}')->>'state'='mapping_conflict';
  assert aura_assessment_fee(second_ctx)->>'state'='ready';
  assert (select count(*) from billing_vehicles)=2;
  assert (select aura_vehicle_ref='21' from billing_vehicles where id=known_vehicle);
  -- An explicitly linked native invoice can accept partial payments, with stale balance protection.
  native_job := public.create_billing_job(jsonb_build_object(
     'title','Existing assessment','client_id',known_client,'vehicle_id',known_vehicle,
     'options','[{"key":"fee","items":[{"description":"Assessment","qty":1,"unit_price":10000}]}]'::jsonb));
  doc := public.generate_billing_invoice_from_job(native_job.id);
  update billing_documents set status='issued' where id=doc;
  second_ctx := second_ctx||pay||jsonb_build_object('invoice_id',doc,'amount','5000',
      'expected_total','10750','expected_balance','10750','transaction','');
  assert aura_assessment_fee(second_ctx)->>'state'='recorded';
  assert (select status='partially_paid' from billing_documents where id=doc);
  assert aura_assessment_fee(second_ctx)->>'state'='invoice_conflict';
  assert aura_assessment_fee(second_ctx||'{"amount":"5750","expected_balance":"5750"}')->>'state'='recorded';
  assert (select status='paid' from billing_documents where id=doc);
  update aura_billing_publication_grants set revoked_at=now();
  assert aura_assessment_fee(ctx)->>'state'='mapping_conflict';
end;
$test$;
rollback;
