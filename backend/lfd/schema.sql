create table if not exists visitors (
    id text primary key,
    created_at timestamptz not null default now()
);

create table if not exists cases (
    id text primary key,
    visitor_id text not null references visitors(id),
    scenario_id text not null,
    title text not null,
    port_tz text not null,
    opened_on date not null,            -- the case's own "today" when it was created
    clock_days int not null default 0,  -- days skipped with the "skip ahead" button
    carrier_script jsonb not null default '[]',  -- prepared carrier messages, never shown to the agent
    created_at timestamptz not null default now()
);

-- The source of truth. The state of a case is whatever these rows add up to.
create table if not exists case_events (
    id bigserial primary key,
    case_id text not null references cases(id),
    seq int not null,
    type text not null,
    data jsonb not null,
    created_at timestamptz not null default now(),
    unique (case_id, seq)
);

create or replace function refuse_event_update() returns trigger language plpgsql as $$
begin
    raise exception 'case_events is append-only';
end $$;
create or replace trigger case_events_append_only
    before update or delete on case_events for each row execute function refuse_event_update();

create table if not exists documents (
    case_id text not null references cases(id),
    name text not null,
    media_type text not null,
    body bytea not null,
    primary key (case_id, name)
);

-- What the evidence sources know about a case. The agent sees it only through a tool call.
create table if not exists source_records (
    case_id text not null references cases(id),
    tool text not null,
    record jsonb not null,
    primary key (case_id, tool)
);

create table if not exists jobs (
    id bigserial primary key,
    case_id text not null references cases(id),
    kind text not null default 'advance',
    run_after timestamptz not null default now(),
    created_at timestamptz not null default now()
);
create index if not exists jobs_ready on jobs (run_after, id);

-- Alarms on the case clock. A "reply_late" alarm is void once the carrier has answered.
create table if not exists timers (
    id bigserial primary key,
    case_id text not null references cases(id),
    kind text not null,
    after_reply int not null,           -- how many carrier replies there were when it was set
    due_on date not null,
    fired_at timestamptz,
    unique (case_id, kind, after_reply)
);

create table if not exists outbox (
    idempotency_key text primary key,
    case_id text not null references cases(id),
    payload jsonb not null,
    recorded_at timestamptz             -- set when the delivery is recorded in case_events
);

-- The in-app mail system. It stands for an outside service: it has its own transactions.
create table if not exists mailbox (
    id bigserial primary key,
    idempotency_key text not null unique,
    case_id text not null references cases(id),
    sender text not null,
    subject text not null,
    body text not null,
    delivered_at timestamptz not null default now()
);

create table if not exists model_usage (
    id bigserial primary key,
    case_id text not null references cases(id),
    visitor_id text not null references visitors(id),
    day date not null default current_date,
    task text not null,
    model text not null,
    input_tokens int not null,
    output_tokens int not null,
    cost_usd numeric(12, 6) not null
);
create index if not exists model_usage_day on model_usage (day, visitor_id);
