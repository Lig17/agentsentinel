# Security

## In place

- Tools act only on synthetic tables. There is no shell, URL fetching or file access for agents.
- The one outside connection is made by the server, not by an agent. It sends GET requests to `api.github.com` for repositories
  on a fixed list, without credentials and without following redirects. Answers are checked against a schema, and the text is
  treated as untrusted. If GitHub fails or limits requests, the run does not start.
- Tool arguments and API bodies are validated, and unknown fields are rejected.
- Each browser session sees only its own workflows, approvals and receipts. Each run has its own copy of the sandbox.
- Request limits per client address, a body size limit, a content security policy and strict cookies.
- Errors returned to users contain no stack traces. API keys are read from the environment and never logged.
- The container runs as a non-root user. The Compose file adds a read-only filesystem and drops all capabilities.

## Needed before production

- Real sign-in and separate roles. In the demo, the visitor acts as both requester and approver.
- Authentication on `/api/v1/authorize`, which is open in the demo and trusts the caller's evidence.
- A managed signing key with rotation, and signed log heads stored in a separate system.
- Rate limits shared between instances. The current ones live in memory. Behind a proxy, every visitor shares one
  address unless the server is told to trust the proxy's forwarded header.
- Real tool adapters with their own credentials and idempotency support.

## Reporting

Please report a vulnerability privately through the repository's security advisory page.
