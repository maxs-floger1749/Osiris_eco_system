# Relay protocol

## Request
A request is a Markdown file in `inbox/`.
Include the task, relevant error text and what outcome is expected.
Do not include tokens, passwords, private keys, personal data or `.osiris_data` content.

## Reply
The assistant writes its response to `outbox/reply.md`.
Termux retrieves it with `osiris-relay-receive`.

## Safety
Automatic execution is limited to explicitly allowlisted, local, reversible operations.
Never merge PRs, deploy, migrate databases, spend money, access personal device data,
or actuate physical devices without explicit user approval.
