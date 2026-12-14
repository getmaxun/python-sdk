# Changelog

## Unreleased

### Added

- Batch scrape (Maxun Cloud only): `maxun.batch_scrape(urls, ..., poll_interval=, timeout=)` starts a job and waits until it is completed, failed or cancelled, returning every document. Also `start_batch_scrape()`, `get_batch_scrape_status(job_id, skip=, limit=)`, `get_all_batch_scrape_data(job_id)` (follows `next`), `get_batch_scrape_errors(job_id)`, `cancel_batch_scrape(job_id)` and `wait_for_batch_scrape(job_id)`, on `Maxun`, `MaxunSync` (blocking), `maxun.batch` and the standalone `BatchScrape` class. Options: `formats`, `scrape_options` (including `mobile`), `concurrency` (alias `max_concurrency`), `respect_robots`, `ignore_invalid_urls`, `name` and `webhook` (a URL, a `BatchScrapeWebhook` or a dict with `url`, `headers`, `metadata`, `events`, `secret`), checked against the server's limits before sending. On a self-hosted server every batch method raises `CloudOnlyError` without sending a request.
- `verify_webhook_signature(raw_body, signature_header, secret)` checks `X-Maxun-Signature: sha256=<hex>` (HMAC-SHA256 of the raw body) in constant time.
- `result.batch_scrape_data` (`{"data", "errors", "robotsBlocked"}`) on runs of `batch-scrape` robots, and the `batch-scrape` robot type.
