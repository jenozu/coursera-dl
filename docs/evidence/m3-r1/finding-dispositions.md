# M3-R1 finding dispositions

Register: `docs/reports/M3_INDEPENDENT_VERIFICATION.md` on `review/m3-verification` (`e49c79c`).
"Probe" is the reviewer's test; "test" is in `tests/unit/test_m3_r1.py`. All 16 failing probes now pass.

| ID | Severity | Disposition | Change | Probe | Regression test |
|---|---|---|---|---|---|
| F1 | High | Fixed | Course lock across threads and processes; per-file lock; on-disk size checked before rename | two_legacy_downloads, second_tab (2), promotion_checks_the_size | waits_for_the_first, between_processes, can_be_cancelled, direct_downloads, appended_part |
| F2 | Medium | Fixed | Reads whatever has arrived (`read1`) | cancel_returns_promptly, drops_under_one_chunk | prompt_and_keeps_bytes, drops_smaller |
| F3 | Medium | Fixed | `engine.crawl_and_gather` installs redaction itself | engine_warning | logs_no_signed_url |
| F4 | Medium | Fixed, with residual risk | Engine sessions get 10 s connect / 30 s read timeouts and stop when cancelled | none (source finding) | stalled_engine_request, cancel_stops_a_crawl |
| F5 | Low | Fixed | Unparseable or absurd cache values mean "no record" | corrupt_structure (2), corrupt_cache_recovers | damaged_structure_cache |
| F6 | Low | Fixed | Cancel is checked after the second crawl, including when it fails | cancel_stays_cancelled | failing_second_crawl |
| F7 | Low | Fixed for identical requests | A waiting job with the same course and selection is returned instead of queued | one_waiting_job | identical_waiting_job |
| F8 | Low | Fixed | Legacy filter uses `engine.classify` | legacy_videos_choice | choices_follow_the_table |
| F9 | Low | Fixed | Summary and legacy app count and name unverified files | unverified_files_are_visible | counted_and_named |
| F10 | Low | Fixed | `path_outside_output` is never turned into "skipped" | escaping_path | escaping_path_stays |
| F11 | Low | Fixed | Compressed replies must reach the end of their stream; unknown encodings are refused | truncated_compressed_body | bad_compressed_reply, multi_member_gzip |

## Choices to check

- **F1:** a second caller waits rather than being refused. In the legacy app the second tab shows its spinner
  until the first finishes, with no message.
- **F7:** a different selection for the same course still queues behind the first; they never run together.
- **F4 residual:** a server that keeps trickling bytes can stretch one crawl request without limit. A cancel is
  honoured at the next request, so it can take up to about 40 s. The fix replaces the `requests` name inside
  `dl_coursera_run` only, and depends on dl-coursera 1.0.1 creating its sessions there.
- **F2 residual:** total download time has no ceiling. Cancel waits at most for one read (30 s timeout), or 40 s
  before the reply headers. Four attempts per run still apply even when each makes progress.

## Optional improvements from the report

| Item | Disposition |
|---|---|
| `fsync` before rename | Deferred: theoretical power-loss case |
| Job-wide back-off on repeated 429 | Deferred to roadmap 4.6 |
| Windows CI test for the scratch folder's access list | Deferred: inherits the tested parent ACL; add with M4 auth hardening |
| Written M2-R2 verification report | Not available; tasks 40 and 41 rest on the owner's statement |

## Outside the findings

- `requirements.txt` now declares `urllib3>=2.3,<3`, because the downloader imports it and needs `read1`. It was
  already installed through `requests`; no new package.
- Pillow CVE-2026-137940 remains open and unsuppressed.
