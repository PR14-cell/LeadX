# PostgreSQL infrastructure

The root Compose file runs PostgreSQL 16 with pgvector. First-boot SQL initialization is in `init/`; future configuration changes should be documented and safe for persistent volumes.