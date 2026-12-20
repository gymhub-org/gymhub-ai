# Pending work — gymhub-ai

Status after release v1.1.0 (2026-12-20): the MCP server exposes 36 tools
(28 read + 8 write) and the chat uses the provider-neutral health routes.

## Verify in production

- [ ] After linking Google Health, ask the chat about sleep, steps and recent
      workouts and confirm the health tools return real data.
- [ ] Confirm `SECRET_KEY` matches the backend (a mismatch makes every chat call
      return 401).

## Tools

- [ ] Decide whether to add a tool for `GET /workouts/health-pending`.
- [ ] Decide whether to add PUT/DELETE workout tools (with confirmation in the
      chat before destructive actions).
- [ ] Confirm no tool still calls the deprecated `*-fitbit-*` backend routes
      before the backend removes them.

## Configuration

- [ ] Reference `SECRET_KEY` from the Dokploy project environment instead of a
      service-level value.

## Product backlog

- [ ] i18n (Spanish / English) for chat system prompts and tool descriptions.
