# Architecture

The repository is organized around future bounded modules, not implemented application behavior. `apps/web` and `apps/api` will own user-facing and REST/OpenAPI surfaces; `workers/` will own asynchronous task entry points; `packages/` will hold shared contracts, data validation, AI-provider access, and MCP client boundaries. `database/` will hold versioned migrations, seeds, and schemas. `infrastructure/` owns local service configuration.

Keep provider-specific code behind adapters, preserve source and verification metadata with domain records, and keep background tasks and human review independently addressable. This supports discovery, NPI and practice/location/provider research, public business-contact enrichment, technology research, entity resolution, lead scoring, review, exports, and future ML data preparation without binding those concerns to a single provider or interface.

These are architectural placement notes only; none of those modules or workflows is implemented yet.