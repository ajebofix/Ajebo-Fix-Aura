-- Staging migration candidate only; do not apply to production without review.
begin;
create table public.aura_treatment_proposal_inbox (
 id uuid primary key default gen_random_uuid(),
 source_deployment text not null,
 source_proposal_id bigint not null check (source_proposal_id > 0),
 source_digest text not null check (source_digest ~ '^[0-9a-f]{64}$'),
 billing_client_id uuid not null,
 billing_vehicle_id uuid not null,
 payload jsonb not null check (jsonb_typeof(payload) = 'object'),
 received_at timestamptz not null default now(),
 unique (source_deployment, source_proposal_id)
);
alter table public.aura_treatment_proposal_inbox enable row level security;
revoke all on public.aura_treatment_proposal_inbox from public, anon, authenticated;
grant select on public.aura_treatment_proposal_inbox to authenticated;
grant select, insert on public.aura_treatment_proposal_inbox to service_role;
create policy aura_proposal_admin_read on public.aura_treatment_proposal_inbox
 for select to authenticated using (public.billing_is_admin());
-- Only the verified Edge gateway may insert, after checking signature,
-- nonce, active mapping, VIN, digest and bounded technical schema.
-- No estimate, job, payment or publication is created by intake.
commit;
