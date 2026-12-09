# Security baseline

- Bind development ports to loopback; do not set bind-address variables to a public interface without a separate security review and protected ingress.
- Use unique, high-entropy passwords for PostgreSQL, Redis, and MinIO. The values in `.env.example` are placeholders, not usable secrets.
- Keep `.env`, private certificates, keys, and backups out of version control. Use a managed secret store or orchestrator secrets for deployed environments and rotate credentials under a documented procedure.
- Redis is password protected. PostgreSQL uses SCRAM authentication for host and local connections. MinIO uses configured root credentials; production workloads should use restricted service accounts instead of the root identity.
- Service ports are not published beyond localhost by default. Containers communicate on a dedicated internal network.
- Named volumes persist data but are not backups or encryption at rest. Apply host-level access controls and storage encryption appropriate to the deployment.
- Avoid putting unnecessary personal or sensitive health information in this platform. Establish data minimization, permitted-use, retention, access logging, and incident-response policies before collecting real records. This scaffold does not make a regulatory compliance claim.
- For production, add monitored health/availability alerts, encrypted off-host backups, restore drills, vulnerability and image update review, TLS where traffic crosses trust boundaries, and least-privilege runtime identities.