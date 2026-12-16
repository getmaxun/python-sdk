# Changelog

## Unreleased

### Added

- `"json"` output format (Maxun Cloud only) for scrape, crawl and search (`mode="scrape"`) robots, with `json_options={"prompt": ..., "schema": ...}` saying what to extract. Sent as `meta.jsonOptions`, `crawlConfig.jsonOptions` and `searchConfig.jsonOptions`. `schema` may be a JSON Schema dict or a pydantic model class (converted with `model_json_schema()`; `$ref`s inlined, `Optional` fields made nullable, unsupported keywords dropped). Checked before sending: `"json"` and `json_options` must come together, a prompt or a schema is required, the prompt is at most 5,000 characters, the schema's top level is an object with properties and it is at most 32 KB; a discover search refuses `"json"`. Dict entries such as `{"type": "json"}` in `formats` are refused with a hint.
- `result.json` (scrape runs, from `robot.run()` and stored runs; `None` when extraction failed) and `json` / `warning` on crawl pages and search results (`PageResult`). `robot.run(json_options=...)` overrides the robot's options for one run; `robot.set_json_options(...)` changes a scrape robot's.
- PDF parsing page options (Maxun Cloud only): `parse_pdf` (on by default for scrape and search, off for crawls) and `max_pdf_pages` (1-500, default 50) on `PageOptions`, `ScrapePageOptions` and page option dicts.
- `PageMetadata` gains `contentType`, `numPages`, `totalPages`, `pdfOcr` and `creditsUsed`; `PageErrorCode` lists the PDF error codes; `ExtractionStopReason` gains `json_extraction_failed` and `pdf_truncated`.
- On a self-hosted server the `"json"` format, `json_options`, `parse_pdf` and `max_pdf_pages` raise `CloudOnlyError` without sending a request.
