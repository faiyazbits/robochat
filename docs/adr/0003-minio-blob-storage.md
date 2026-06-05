# MinIO for S3-compatible blob storage

Screenshot attachments on issues, and Langfuse's event/media blobs, must live
outside the operational database. We use **MinIO** as a local, S3-compatible
object store, accessed through the AWS S3 API so the store can later swap to real
S3 with no code change. Two buckets are provisioned at startup: `screenshots`
(issue uploads) and `langfuse` (Langfuse blob store). We chose MinIO over storing
blobs in MongoDB (keeps large binaries out of the OLTP store) and over a
cloud-only S3 (the system must run fully local).
