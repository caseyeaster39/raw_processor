"""Running a batch: plan, convert in parallel, summarize, then offer to delete originals."""
import multiprocessing
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

from .constants import DEFAULT_JOBS, JPEG_QUALITY, MEMORIES_FOLDER
from .converter import init_worker, convert_job
from .discovery import is_raw_file
from .output import Progress, ask_yes_no, format_duration, format_size, relative_to
from .planning import find_leftovers, find_sidecars_to_delete, plan_folder


def print_plan(plans):
    total_jobs = sum(len(p.jobs) for p in plans)
    total_size = sum(j.raw_size for p in plans for j in p.jobs)
    print("\nDry run: nothing will be converted or deleted.\n")
    for plan in plans:
        planned_raws = [os.path.basename(job.raw_path) for job in plan.jobs if not job.already_done]
        sidecars = find_sidecars_to_delete(plan.files, planned_raws)
        print(f"{plan.folder}  ({len(plan.jobs)} RAW file(s))")
        parent = os.path.dirname(plan.folder)
        for job in plan.jobs:
            note = '  (matching JPEG found; original will be kept)' if job.already_done else ''
            print(f"   {os.path.basename(job.raw_path)} -> {relative_to(job.jpg_path, parent)}{note}")
        if sidecars:
            print(f"   + {len(sidecars)} .xmp sidecar file(s) could be deleted if their RAW files convert successfully")
        print()
    print(f"Total: {total_jobs} RAW file(s), {format_size(total_size)}, in {len(plans)} folder(s).")


def remove_leftovers(folders, dry_run):
    """Clear unfinished files from interrupted earlier runs before planning, so the names they
    hold are free again and a retry doesn't save under name_1.jpg."""
    leftovers = []
    for memories_dir in sorted({os.path.join(os.path.dirname(f), MEMORIES_FOLDER) for f in folders}):
        leftovers += find_leftovers(memories_dir)
    if not leftovers:
        return
    if dry_run:
        print(f"Would remove {len(leftovers)} unfinished file(s) left by an interrupted earlier run.")
        return
    removed = 0
    for path in leftovers:
        try:
            os.remove(path)
            removed += 1
        except OSError as e:
            print(f"Couldn't remove leftover file {path}: {e.strerror}.")
    if removed:
        print(f"Removed {removed} unfinished file(s) left by an interrupted earlier run.")


def run_batch(folders, quality=JPEG_QUALITY, jobs=DEFAULT_JOBS, delete_mode='ask', dry_run=False):
    """Convert every RAW file in `folders`, then delete originals per `delete_mode`.

    delete_mode: 'ask' (one question at the end), 'yes' (delete without asking) or 'no'.
    Returns True if no conversion attempted in this run failed.
    """
    remove_leftovers(folders, dry_run)
    reserved = set()
    plans = [plan for plan in (plan_folder(f, reserved) for f in folders) if plan.jobs]
    all_jobs = [job for plan in plans for job in plan.jobs]
    if not all_jobs:
        print("No RAW files found in the selected folders.")
        return True
    if dry_run:
        print_plan(plans)
        return True

    earlier = [job for job in all_jobs if job.already_done]
    to_convert = [job for job in all_jobs if not job.already_done]
    if earlier:
        print(f"\n{len(earlier)} RAW file(s) have a matching JPEG and will be skipped and kept.")
    start = time.monotonic()
    if to_convert:
        convert_all(to_convert, quality, jobs, len(plans))

    converted = [job for job in to_convert if job.result_path]
    failed = [job for job in to_convert if not job.result_path]
    jpg_size = sum(os.path.getsize(job.result_path) for job in converted)
    print("\n==================== Summary ====================")
    if to_convert:
        print(f"Converted {len(converted)} of {len(to_convert)} RAW file(s) in "
              f"{format_duration(time.monotonic() - start)}.")
    if earlier:
        print(f"Skipped and kept {len(earlier)} RAW file(s) with matching JPEGs.")
    if converted:
        raw_size = sum(job.raw_size for job in converted)
        print(f"RAW files: {format_size(raw_size)}  ->  JPG files: {format_size(jpg_size)}")
        for plan in plans:
            done = sum(1 for job in plan.jobs if job.result_path and not job.already_done)
            if done:
                print(f"   {done} saved under {os.path.join(os.path.dirname(plan.folder), MEMORIES_FOLDER)}")
    if failed:
        print(f"\n{len(failed)} file(s) could not be converted and will be kept:")
        for job in failed:
            print(f"   ! {job.raw_path}\n     {job.error}")
    print("=================================================\n")

    offer_deletion(plans, delete_mode)
    return not failed


def convert_all(jobs_to_run, quality, jobs, folder_count):
    """Convert in parallel worker processes, filling in each job's result_path or error."""
    print(f"\nConverting {len(jobs_to_run)} RAW file(s) from {folder_count} folder(s) "
          f"using {jobs} parallel job(s). Press Ctrl+C to stop.")
    progress = Progress(len(jobs_to_run))
    progress.show()
    # "spawn" starts each worker fresh. The default on Linux, "fork", copies the parent process
    # and can deadlock once rawpy's OpenMP threads exist there; macOS and Windows use spawn already.
    context = multiprocessing.get_context('spawn')
    with ProcessPoolExecutor(max_workers=jobs, initializer=init_worker, mp_context=context) as pool:
        futures = {pool.submit(convert_job, job.raw_path, job.jpg_path, quality): job
                   for job in jobs_to_run}
        try:
            for future in as_completed(futures):
                job = futures[future]
                job.result_path, job.error = future.result()
                progress.step(os.path.basename(job.raw_path))
        except KeyboardInterrupt:
            progress.close()
            print("\nStopping: letting the files in progress finish. No RAW files will be deleted.")
            for future in futures:
                future.cancel()
            raise
    progress.close()


def offer_deletion(plans, delete_mode):
    to_delete = []
    for plan in plans:
        # A prior JPEG match is only a skip heuristic, not proof of a safe conversion.
        converted = [os.path.basename(job.raw_path) for job in plan.jobs
                     if not job.already_done and job.result_path and os.path.isfile(job.result_path)]
        sidecars = find_sidecars_to_delete(plan.files, converted)
        to_delete += [os.path.join(plan.folder, name) for name in converted + sidecars]
    raw_count = sum(1 for path in to_delete if is_raw_file(path))
    if not raw_count:
        return
    sidecar_count = len(to_delete) - raw_count
    total_size = sum(os.path.getsize(path) for path in to_delete if os.path.exists(path))
    what = f"{raw_count} RAW file(s) that converted successfully in this run"
    if sidecar_count:
        what += f" and {sidecar_count} matching .xmp sidecar file(s)"

    if delete_mode == 'no':
        print("Kept all RAW files.")
        return
    if delete_mode == 'ask' and not ask_yes_no(
            f"Delete the {what}? This frees {format_size(total_size)}. "
            f"Skipped and failed files are always kept. (y/n)\n"):
        print("Kept all RAW files.")
        return

    deleted, freed = 0, 0
    for path in to_delete:
        try:
            size = os.path.getsize(path)
            os.remove(path)
            deleted += 1
            freed += size
        except OSError as e:
            print(f"Error deleting {path}: {e.strerror}.")
    print(f"Deleted {deleted} file(s), freeing {format_size(freed)}.")
