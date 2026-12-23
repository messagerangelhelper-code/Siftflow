-- Voice (MP3) and video (MP4) results are saved in the same bucket; videos can be bigger.
update storage.buckets
   set allowed_mime_types = array['image/png', 'image/jpeg', 'image/webp', 'audio/mpeg', 'video/mp4'],
       file_size_limit = 52428800
 where id = 'siftflow';

-- The outside service's id for a job that finishes later (HeyGen video id).
alter table public.sf_jobs add column if not exists external_id text;
