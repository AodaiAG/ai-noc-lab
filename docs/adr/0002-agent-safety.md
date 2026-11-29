# ADR 0002: The AI agent is read-only by construction; changes need human approval

- **Status:** Accepted
- **Date:** 2026-11-29

## Context

The agent is an LLM deciding which commands to run on network devices. Its inputs
include text it does not control: device output, syslog lines, alert names. Any of
these could contain instructions (prompt injection), and the model can also simply
be wrong. A NOC tool that might change production configuration on its own would
never be allowed near a real network.

## Decision

1. **No write path from the model.** The model's only way to touch a device is the
   `run_show_command` MCP tool. That tool logs in as `netops`, whose login shell on
   every device is `ainoc-rsh`: an allow-list shell that runs a fixed set of read
   commands (FRR `show`, `ip`/`bridge`/`tc` reads, `nft list ruleset` through a single
   doas rule, ping, traceroute, dig). Shell syntax, configuration commands and
   anything unlisted are refused **on the device**.
2. **Same allow-list on the agent side.** [commands.py](../../agent/src/ainoc/commands.py)
   rejects a command before it is sent. Unit tests cover both allowed and denied
   cases (chaining, pipes, substitution, redirection, option abuse).
3. **Changes are proposals.** The diagnosis may include a proposed change (FRR
   interface commands only). It is shown in Slack with Approve and Reject buttons.
   On Approve, code, not the model, re-validates the commands against a narrow
   change allow-list (`interface`, `no shutdown`, OSPF interface timers/area/type) and
   applies them with a separate account, `netadmin`. The model never sees that
   account's credentials.
4. **Everything is audited** in an append-only JSON Lines file: each command (allowed
   or denied), each approval or rejection with the Slack user, each change and its
   output.
5. **Device output is data.** The system prompt says so explicitly; the read-only
   design limits the damage if the model is fooled anyway.

## Consequences

- Fixes outside the change allow-list (restarting a service, editing firewall
  rules, removing a qdisc) are reported as manual steps for the engineer. That is
  intentional: widen the allow-list only with a scenario and a test.
- FRR has no per-user privilege levels; without the restricted shell, any account
  that can run `vtysh` could also configure the router. The restricted shell is what
  makes `netops` genuinely read-only.
- A compromised agent host could still read everything `netops` can read. Credentials
  are lab-only values; in a real deployment they would come from a secrets manager.
