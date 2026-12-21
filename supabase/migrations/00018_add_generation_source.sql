-- ========================================
-- Where a Generation was started: the web app or an Agent (over MCP)
-- ========================================
-- Existing rows were all started in the web app, so they get the default.
-- (Numbered 00018: 00016 and 00017 are already taken on the upstream master.)

CREATE TYPE generation_source_t AS ENUM ('web', 'agent');

ALTER TABLE generations
  ADD COLUMN source generation_source_t NOT NULL DEFAULT 'web';

COMMENT ON COLUMN generations.source IS 'Who started the Generation: web (the web app) or agent (an Agent over MCP)';

-- Keeps counting a User's running Agent Generations cheap: it reads only those rows.
CREATE INDEX idx_generations_agent_in_progress
  ON generations (brand_id, created_at)
  WHERE source = 'agent' AND status IN ('pending', 'processing');
