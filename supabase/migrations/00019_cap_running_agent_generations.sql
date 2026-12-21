-- ========================================
-- At most a few Agent Generations running per User
-- ========================================
-- An Agent stuck in a loop must not run up the User's provider bill, so a User
-- may have only p_limit Agent Generations pending or processing at once, counted
-- across all of their Brands. Web Generations don't count. Running rows created
-- before p_stale_before are stale (their background run died) and don't count.
--
-- The count and the insert happen in one function under a per-User lock, so an
-- Agent firing parallel starts cannot have them all see room and all insert.
-- The count reads idx_generations_agent_in_progress (00018).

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
  v_running int;
BEGIN
  SELECT owner_user_id INTO v_owner FROM brands WHERE id = p_brand_id;
  IF v_owner IS NULL THEN
    RAISE EXCEPTION 'brand % not found', p_brand_id USING ERRCODE = 'no_data_found';
  END IF;

  -- Held until the calling transaction ends, so the next start for this User
  -- counts only after this insert is committed.
  PERFORM pg_advisory_xact_lock(hashtextextended('agent_generation_cap:' || v_owner::text, 0));

  SELECT count(*) INTO v_running
  FROM generations g
  JOIN brands b ON b.id = g.brand_id
  WHERE b.owner_user_id = v_owner
    AND g.source = 'agent'
    AND g.status IN ('pending', 'processing')
    AND g.created_at >= p_stale_before;

  -- No row back means refused: the caller reports the cap.
  IF v_running >= p_limit THEN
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

REVOKE EXECUTE ON FUNCTION public.insert_capped_agent_generation(
  uuid, uuid, text, provider_t, text, platform_preset_t, int, int, logo_mode_t, int, timestamptz
) FROM public, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.insert_capped_agent_generation(
  uuid, uuid, text, provider_t, text, platform_preset_t, int, int, logo_mode_t, int, timestamptz
) TO service_role;
