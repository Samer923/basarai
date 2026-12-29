-- ========================================
-- Admin dashboard: how videos are used
-- ========================================
-- Widens the two views from 00014. CREATE OR REPLACE keeps every existing column
-- as it was; the new ones come last. Spend is not computed here: the backend
-- multiplies succeeded videos by length with the same price table as each
-- video's Cost Estimate (backend/app/services/presets.py), so the two can't drift.

CREATE OR REPLACE VIEW admin_stats AS
SELECT
  (SELECT count(*) FROM profiles) AS total_accounts,
  (SELECT count(*) FROM brands) AS total_brands,
  (SELECT count(*) FROM generations) AS total_generations,
  (SELECT count(*) FROM generations WHERE status = 'pending') AS generations_pending,
  (SELECT count(*) FROM generations WHERE status = 'processing') AS generations_processing,
  (SELECT count(*) FROM generations WHERE status = 'succeeded') AS generations_succeeded,
  (SELECT count(*) FROM generations WHERE status = 'failed') AS generations_failed,
  (SELECT count(*) FROM generations WHERE provider = 'openai') AS generations_openai,
  (SELECT count(*) FROM generations WHERE provider = 'gemini') AS generations_gemini,
  (SELECT count(*) FROM generations WHERE created_at >= now() - interval '7 days') AS generations_last_7d,
  (SELECT count(*) FROM generations WHERE created_at >= now() - interval '30 days') AS generations_last_30d,
  (SELECT count(*) FROM brand_kits WHERE status = 'complete') AS brand_kits_complete,
  (SELECT count(*) FROM provider_keys WHERE is_active) AS active_provider_keys,
  (SELECT count(*) FROM generations WHERE kind = 'image') AS generations_image,
  (SELECT count(*) FROM generations WHERE kind = 'video') AS generations_video,
  -- {"4": n, "8": n, "12": n}: succeeded videos over 30 days. Failed ones cost nothing.
  (
    SELECT COALESCE(jsonb_object_agg(length_seconds::text, n), '{}'::jsonb)
    FROM (
      SELECT length_seconds, count(*) AS n
      FROM generations
      WHERE kind = 'video'
        AND status = 'succeeded'
        AND completed_at >= now() - interval '30 days'
      GROUP BY length_seconds
    ) by_length
  ) AS videos_succeeded_last_30d_by_length,
  -- [{"error_code", "image", "video"}], most failures first.
  (
    SELECT COALESCE(
      jsonb_agg(
        jsonb_build_object('error_code', error_code, 'image', image, 'video', video)
        ORDER BY image + video DESC, error_code
      ),
      '[]'::jsonb
    )
    FROM (
      SELECT
        COALESCE(error_code, 'UNKNOWN') AS error_code,
        count(*) FILTER (WHERE kind = 'image') AS image,
        count(*) FILTER (WHERE kind = 'video') AS video
      FROM generations
      WHERE status = 'failed'
        AND created_at >= now() - interval '30 days'
      GROUP BY COALESCE(error_code, 'UNKNOWN')
    ) by_code
  ) AS failures_last_30d,
  -- Seconds from sending a succeeded video to Google to its finish, over 30 days.
  (
    SELECT percentile_cont(0.5) WITHIN GROUP (
      ORDER BY extract(epoch FROM completed_at - sent_at)
    )
    FROM generations
    WHERE kind = 'video' AND status = 'succeeded' AND sent_at IS NOT NULL
      AND completed_at >= now() - interval '30 days'
  ) AS video_seconds_p50,
  (
    SELECT percentile_cont(0.9) WITHIN GROUP (
      ORDER BY extract(epoch FROM completed_at - sent_at)
    )
    FROM generations
    WHERE kind = 'video' AND status = 'succeeded' AND sent_at IS NOT NULL
      AND completed_at >= now() - interval '30 days'
  ) AS video_seconds_p90,
  (
    SELECT count(*) FROM provider_keys
    WHERE provider = 'gemini' AND is_active AND no_video_access_at IS NOT NULL
  ) AS gemini_keys_without_video_access;

CREATE OR REPLACE VIEW admin_brand_overview AS
SELECT
  b.id,
  b.name,
  b.owner_user_id,
  p.full_name AS owner_full_name,
  COALESCE(bk.status::text, 'not_started') AS kit_status,
  (SELECT count(*) FROM generations g WHERE g.brand_id = b.id) AS generation_count,
  EXISTS (
    SELECT 1
    FROM provider_keys pk
    WHERE pk.brand_id = b.id
      AND pk.is_active
  ) AS has_active_key,
  b.created_at,
  (SELECT count(*) FROM generations g WHERE g.brand_id = b.id AND g.kind = 'video') AS video_count
FROM brands b
LEFT JOIN profiles p ON p.user_id = b.owner_user_id
LEFT JOIN brand_kits bk ON bk.brand_id = b.id;

REVOKE ALL ON admin_stats, admin_brand_overview FROM anon, authenticated;
GRANT SELECT ON admin_stats, admin_brand_overview TO service_role;
