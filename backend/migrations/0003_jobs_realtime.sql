-- Enable owner-only SELECT on jobs for Supabase Realtime live updates.
DROP POLICY IF EXISTS "jobs_own_select" ON public.jobs;
CREATE POLICY "jobs_own_select" ON public.jobs
    FOR SELECT USING (auth.uid() = user_id);

ALTER PUBLICATION supabase_realtime ADD TABLE public.jobs;
