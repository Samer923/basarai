-- ========================================
-- Starting video Generations: their bucket and the in-progress cap
-- ========================================
-- Columns for videos came in 00020 and their checks in 00021. This adds where the
-- clips live and how a video takes one of the User's in-progress slots.

-- Clips are about 4-8 MB for 8 s and can grow when the Logo is stamped, which the
-- 5 MB, image-only brand-assets bucket can't hold. Each video stores its MP4 and its
-- first frame as a JPEG. Public, like brand-assets: shared and downloaded links never
-- expire, and one cached copy serves everyone. Only the backend (service role)
-- writes here, so no insert/update/delete policies.
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
  'brand-videos',
  'brand-videos',
  true,
  104857600, -- 100 MB
  ARRAY['video/mp4', 'image/jpeg']
) ON CONFLICT (id) DO NOTHING;

CREATE POLICY "Public Read Videos" ON storage.objects
  FOR SELECT
  TO public
  USING (bucket_id = 'brand-videos');

-- ----------------------------------------
-- How many of a User's Generations hold an in-progress slot
-- ----------------------------------------
-- An image started by an Agent holds one while running, until it goes stale
-- (created before p_image_stale_before). Web images are made within the request
-- and hold none. A video holds one while running, from any source, until 10 minutes
-- after it was sent (p_video_stale_before), when Basar cancels it anyway; one not
-- yet sent counts from when it was created.
--
-- backend/tests/fake_supabase.py (_running_count) mirrors this rule; change both.
CREATE OR REPLACE FUNCTION public.count_running_generations(
  p_owner uuid,
  p_image_stale_before timestamptz,
  p_video_stale_before timestamptz
)
RETURNS int
LANGUAGE sql
STABLE
SET search_path = public
AS $$
  SELECT count(*)::int
  FROM generations g
  JOIN brands b ON b.id = g.brand_id
  WHERE b.owner_user_id = p_owner
    AND g.status IN ('pending', 'processing')
    AND (
      (g.kind = 'image' AND g.source = 'agent' AND g.created_at >= p_image_stale_before)
      OR (g.kind = 'video' AND COALESCE(g.sent_at, g.created_at) >= p_video_stale_before)
    );
$$;

-- Keeps counting a User's running videos cheap.
CREATE INDEX idx_generations_video_in_progress
  ON generations (brand_id, created_at)
  WHERE kind = 'video' AND status IN ('pending', 'processing');

-- The Agent image cap from 00019, now also counting running videos, so the cap
-- means the same for both. Same signature, so callers don't change.
CREATE OR REPLACE FUNCTION public.insert_capped_agent_generation(
  p_id uuid,
  p_brand_id uuid,
  p_prompt text,
  p_provider provider_t,
  p_model text,
  p_platform_preset platform_preset_t,
  p_width int,
  p_height int,
  p_logo_mode logo_mode_t,
  p_limit int,
  p_stale_before timestamptz
)
RETURNS SETOF generations
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
  v_owner uuid;
BEGIN
  SELECT owner_user_id INTO v_owner FROM brands WHERE id = p_brand_id;
  IF v_owner IS NULL THEN
    RAISE EXCEPTION 'brand % not found', p_brand_id USING ERRCODE = 'no_data_found';
  END IF;

  PERFORM pg_advisory_xact_lock(hashtextextended('agent_generation_cap:' || v_owner::text, 0));

  IF count_running_generations(v_owner, p_stale_before, now() - interval '10 minutes') >= p_limit THEN
    RETURN;
  END IF;

  RETURN QUERY
  INSERT INTO generations (
    id, brand_id, prompt, provider, model, platform_preset, width, height,
    logo_mode, status, source
  )
  VALUES (
    p_id, p_brand_id, p_prompt, p_provider, p_model, p_platform_preset, p_width,
    p_height, p_logo_mode, 'pending', 'agent'
  )
  RETURNING *;
END;
$$;

-- Store a pending video unless the User already has p_limit Generations in progress.
-- Takes the same per-User lock as the Agent image cap, so parallel starts of either
-- kind cannot all see room and all insert. No row back means refused.
CREATE OR REPLACE FUNCTION public.insert_capped_video_generation(
  p_id uuid,
  p_brand_id uuid,
  p_prompt text,
  p_model text,
  p_platform_preset platform_preset_t,
  p_width int,
  p_height int,
  p_logo_mode logo_mode_t,
  p_source generation_source_t,
  p_length_seconds int,
  p_cost_estimate_usd numeric,
  p_start_image_generation_id uuid,
  p_warnings text[],
  p_limit int,
  p_image_stale_before timestamptz,
  p_video_stale_before timestamptz
)
RETURNS SETOF generations
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
  v_owner uuid;
BEGIN
  SELECT owner_user_id INTO v_owner FROM brands WHERE id = p_brand_id;
  IF v_owner IS NULL THEN
    RAISE EXCEPTION 'brand % not found', p_brand_id USING ERRCODE = 'no_data_found';
  END IF;

  PERFORM pg_advisory_xact_lock(hashtextextended('agent_generation_cap:' || v_owner::text, 0));

  IF count_running_generations(v_owner, p_image_stale_before, p_video_stale_before) >= p_limit THEN
    RETURN;
  END IF;

  RETURN QUERY
  INSERT INTO generations (
    id, brand_id, kind, prompt, provider, model, platform_preset, width, height,
    logo_mode, status, source, length_seconds, cost_estimate_usd,
    start_image_generation_id, warnings
  )
  VALUES (
    p_id, p_brand_id, 'video', p_prompt, 'gemini', p_model, p_platform_preset, p_width,
    p_height, p_logo_mode, 'pending', p_source, p_length_seconds, p_cost_estimate_usd,
    p_start_image_generation_id, COALESCE(p_warnings, '{}')
  )
  RETURNING *;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.count_running_generations(uuid, timestamptz, timestamptz)
  FROM public, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.count_running_generations(uuid, timestamptz, timestamptz)
  TO service_role;
REVOKE EXECUTE ON FUNCTION public.insert_capped_video_generation(
  uuid, uuid, text, text, platform_preset_t, int, int, logo_mode_t, generation_source_t,
  int, numeric, uuid, text[], int, timestamptz, timestamptz
) FROM public, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.insert_capped_video_generation(
  uuid, uuid, text, text, platform_preset_t, int, int, logo_mode_t, generation_source_t,
  int, numeric, uuid, text[], int, timestamptz, timestamptz
) TO service_role;
