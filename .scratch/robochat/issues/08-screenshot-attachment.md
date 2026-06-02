# Screenshot attachment for issues (MinIO)

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

Let users attach one or more screenshots when reporting an issue. Files upload via a normal POST
(separate from the SSE stream) and are stored in **MinIO** (S3-compatible); only the object
key/URL is recorded on the issue ticket. Screenshots are evidence for human triage — there is no
vision/OCR processing (DeepSeek is text-only). The widget provides the upload UI within the issue
flow and the agent acknowledges the attachment.

## Acceptance criteria

- [ ] User can attach one or more screenshots while reporting an issue
- [ ] Files are stored in MinIO; the object key/URL is recorded on the issue ticket
- [ ] No vision/OCR step runs; the agent acknowledges attachments without interpreting them
- [ ] Widget shows the upload control and per-file upload state within the issue flow
- [ ] Test asserts an uploaded file lands in object storage and its reference is attached to the persisted issue

## Blocked by

- `07-supervisor-issue-collection-crm`
