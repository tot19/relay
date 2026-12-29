-- SPDX-License-Identifier: Apache-2.0
-- Read models and an immutable request inbox. No workflow locks, leases or schedulers.
CREATE TABLE IF NOT EXISTS members (
 actor text PRIMARY KEY, UNIQUE(team,actor), team text NOT NULL CHECK(team IN ('atlas','harbor')),
 role text NOT NULL CHECK(role IN ('viewer','operator','lead')),
 subject text UNIQUE, token_hash text UNIQUE, active boolean NOT NULL DEFAULT true,
 CHECK ((subject IS NULL) <> (token_hash IS NULL))
);
CREATE TABLE IF NOT EXISTS work_view (
 team text, id text, version bigint NOT NULL, body jsonb NOT NULL, PRIMARY KEY(team,id),
 CHECK (id ~ '^RUN-[0-9A-F]{20}$'),
 CHECK ((body->>'team'=team AND body->>'id'=id AND (body->>'version')::bigint=version) IS TRUE)
);
CREATE TABLE IF NOT EXISTS journal (
 seq bigserial PRIMARY KEY, team text NOT NULL, work_id text NOT NULL, version bigint NOT NULL,
 entries jsonb NOT NULL, UNIQUE(team,work_id,version), FOREIGN KEY(team,work_id) REFERENCES work_view(team,id)
);
CREATE TABLE IF NOT EXISTS snapshots (
 team text, work_id text, rev bigint, kind text, body jsonb NOT NULL, digest text NOT NULL,
 captured double precision NOT NULL, PRIMARY KEY(team,work_id,rev,kind), FOREIGN KEY(team,work_id) REFERENCES work_view(team,id)
);
CREATE TABLE IF NOT EXISTS requests (
 team text, event_id text, work_id text NOT NULL, actor text NOT NULL, digest text NOT NULL,
 response jsonb, failure jsonb, payload jsonb, PRIMARY KEY(team,event_id),
 attempts bigint NOT NULL DEFAULT 0 CHECK(attempts>=0),
 accepted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 due_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 lease_until timestamptz, delivered_at timestamptz, finished_at timestamptz,
 CHECK(num_nonnulls(response,failure,payload)=1),
 CHECK((finished_at IS NULL)=(payload IS NOT NULL)),
 CHECK(payload IS NOT NULL OR lease_until IS NULL),
 CHECK(payload IS NULL OR (payload->>'team'=team AND payload->>'id'=work_id
        AND payload->>'event_id'=event_id AND payload->>'actor'=actor
        AND payload->>'digest'=digest) IS TRUE),
 UNIQUE(team,event_id,work_id,actor,digest), FOREIGN KEY(team,actor) REFERENCES members(team,actor),
 CHECK (response IS NULL OR (response->>'id'=work_id) IS TRUE)
);
CREATE TABLE IF NOT EXISTS mock_notes (
 team text, work_id text, event_id text NOT NULL, ticket text NOT NULL, body text NOT NULL,
 actor text NOT NULL, manifest text NOT NULL, at double precision NOT NULL,
 command_digest text NOT NULL, PRIMARY KEY(team,work_id),
 FOREIGN KEY(team,work_id) REFERENCES work_view(team,id),
 FOREIGN KEY(team,event_id,work_id,actor,command_digest) REFERENCES requests(team,event_id,work_id,actor,digest)
);
CREATE TABLE IF NOT EXISTS skill_catalog (
 team text, name text, version integer, stage text NOT NULL, author text NOT NULL,
 publisher text, bundle jsonb NOT NULL, created double precision NOT NULL, PRIMARY KEY(team,name,version)
);
CREATE TABLE IF NOT EXISTS eval_runs (
 id bigserial PRIMARY KEY, team text NOT NULL, actor text NOT NULL, at double precision NOT NULL, report jsonb
);
CREATE INDEX IF NOT EXISTS journal_by_work ON journal(team,work_id,seq);

-- A short-lived diagnostic scope is unique to an existing work attempt.
-- No CLI credentials, workload inputs or raw gateway output are stored here.
CREATE TABLE IF NOT EXISTS probe_grants(
 attempt text PRIMARY KEY, team text NOT NULL CHECK(team='atlas'), work_id text NOT NULL,
 claim jsonb NOT NULL, digest text NOT NULL UNIQUE,
 expires timestamptz NOT NULL DEFAULT (clock_timestamp()+interval '120 seconds'),
 stage text NOT NULL DEFAULT 'issued' CHECK(stage IN ('issued','allocating','bound','executing','passed')),
 resource text, proof text, revoked_by text, clean boolean NOT NULL DEFAULT false, cleanup text,
 FOREIGN KEY(team,work_id) REFERENCES work_view(team,id)
);
CREATE TABLE IF NOT EXISTS probe_audit(
 seq bigserial PRIMARY KEY, attempt text NOT NULL REFERENCES probe_grants(attempt),
 at timestamptz NOT NULL DEFAULT clock_timestamp(), kind text NOT NULL, actor text NOT NULL,
 team text NOT NULL DEFAULT 'atlas' CHECK (team='atlas')
);

CREATE INDEX IF NOT EXISTS due_by_team ON requests(team,due_at,accepted_at,event_id) WHERE payload IS NOT NULL;
CREATE INDEX IF NOT EXISTS admitted_by_work ON requests(team,work_id);
-- A fixed table list. Members bootstrap authentication.
DO $$
DECLARE rel text;
BEGIN
 FOREACH rel IN ARRAY ARRAY['work_view','journal','snapshots','requests','mock_notes',
                 'skill_catalog','eval_runs','probe_grants','probe_audit']
 LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',rel);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',rel);
  EXECUTE format('DROP POLICY IF EXISTS relay_team ON %I',rel);
  EXECUTE format('CREATE POLICY relay_team ON %I USING (team = current_setting(''relay.team'',true))
                  WITH CHECK (team = current_setting(''relay.team'',true))',rel);
 END LOOP;
END $$;

-- This compatibility check is not protection against a hostile DB owner. Keep old credentials isolated.
ALTER TABLE requests ADD COLUMN model_attempt text CHECK(model_attempt ~ '^TRY-[0-9a-f]{16}$');
ALTER TABLE skill_catalog
 ADD COLUMN expires double precision NOT NULL,
 ADD COLUMN manifest text,
 ADD COLUMN endorsement text,
 ADD COLUMN retired_at double precision,
 ADD COLUMN retired_by text,
 ADD CONSTRAINT guide_lifecycle CHECK (
  (stage='retired' AND retired_at IS NOT NULL AND retired_by IS NOT NULL AND bundle='{}'::jsonb
    AND manifest IS NULL AND publisher IS NULL AND endorsement IS NULL) OR
  (stage IN ('draft','approved','superseded') AND retired_at IS NULL AND retired_by IS NULL
    AND manifest IS NOT NULL AND expires>created AND expires<=created+86400
    AND (stage<>'approved' OR (publisher IS NOT NULL AND publisher<>author AND endorsement IS NOT NULL)))
 );
CREATE TABLE memory_events (
 team text NOT NULL, kind text NOT NULL CHECK (kind IN ('episode','fact')),
 asset text NOT NULL, topic text NOT NULL, revision bigint NOT NULL CHECK(revision>0),
 source text NOT NULL, actor text NOT NULL, role text NOT NULL,
 observed float8 NOT NULL, expires float8 NOT NULL,
 recorded float8 NOT NULL DEFAULT extract(epoch FROM clock_timestamp()),
 policy text NOT NULL, tool_schema text NOT NULL,
 outcome text NOT NULL, code smallint, digest text NOT NULL CHECK(digest ~ '^[a-f0-9]{64}$'),
 PRIMARY KEY(team,kind,asset,topic,revision), UNIQUE(team,kind,source),
 FOREIGN KEY(team,actor) REFERENCES members(team,actor),
 CHECK(expires>observed AND expires<=observed+86400.001),
 CHECK((kind='episode' AND code IS NULL AND outcome IN ('accept','revise','reject')) OR
       (kind='fact' AND role='lead' AND ((outcome='verified' AND code IS NOT NULL AND code BETWEEN 0 AND 3)
                                        OR (outcome='withdrawn' AND code IS NULL))))
);
CREATE INDEX memory_lookup ON memory_events(team,asset,topic,revision DESC) WHERE kind='fact';
ALTER TABLE memory_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory_events FORCE ROW LEVEL SECURITY;
CREATE POLICY memory_team ON memory_events USING(team=current_setting('relay.team',true))
 WITH CHECK(team=current_setting('relay.team',true));
CREATE FUNCTION immutable_episode() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'memory ledger is append only';
END $$;
CREATE TRIGGER memory_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON memory_events
 FOR EACH STATEMENT EXECUTE FUNCTION immutable_episode();

CREATE TABLE goal_watch (
 team text NOT NULL, work_id text NOT NULL, body jsonb NOT NULL,
 PRIMARY KEY(team,work_id), FOREIGN KEY(team,work_id) REFERENCES work_view(team,id),
 CHECK ((body->>'team'=team AND body->>'id'=work_id) IS TRUE)
);
ALTER TABLE goal_watch ENABLE ROW LEVEL SECURITY;
ALTER TABLE goal_watch FORCE ROW LEVEL SECURITY;
CREATE POLICY goal_team ON goal_watch USING(team=current_setting('relay.team',true))
 WITH CHECK(team=current_setting('relay.team',true));
CREATE FUNCTION relay_protocol() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF current_user='relay' AND current_setting('relay.protocol',true) IS DISTINCT FROM '12' THEN
  RAISE EXCEPTION 'Incompatible application protocol';
 END IF;
 RETURN NULL;
END $$;
DO $$
DECLARE rel text;
BEGIN
 FOREACH rel IN ARRAY ARRAY['memory_events','goal_watch','members','work_view','journal','snapshots','requests','mock_notes',
  'skill_catalog','eval_runs','probe_grants','probe_audit']
 LOOP
  EXECUTE format('CREATE TRIGGER protocol_12 BEFORE INSERT OR UPDATE OR DELETE ON %I
                  FOR EACH STATEMENT EXECUTE FUNCTION relay_protocol()',rel);
 END LOOP;
END $$;
