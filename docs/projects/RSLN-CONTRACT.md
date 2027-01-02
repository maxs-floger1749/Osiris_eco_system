# RSLN vault contract, version 1

The smallest interface that lets OSIRIS use a vault without ever holding its
keys. The Brain is a client; RSLN owns custody, derivation, rotation and audit of
the key material.

Implemented by `implementations/brain/vault.py` (`VaultClient`). Exercised over
real sockets by `implementations/brain/tests/test_vault.py`.

## Transport and authentication

- HTTPS in deployment; plain HTTP only on loopback for tests.
- `Authorization: Bearer <token>` on every request. A missing or wrong token
  answers `401`; policy refusal answers `403`. The client maps both to
  `VaultDenied` and never retries.
- JSON in, JSON out, UTF-8. Binary values travel base64-encoded.
- Every request and response carries `contract_version: 1`. A mismatch is an
  error, not a warning: the client refuses to interpret an unknown version.

## Routes

### `GET /v1/health`

```json
{"service": "rsln", "contract_version": 1,
 "capabilities": ["seal", "open", "hash", "verify"]}
```

The client caches `capabilities` and requires `contract_version == 1`.

### `POST /v1/seal`

```json
{"contract_version": 1, "purpose": "backup",
 "plaintext_b64": "...", "aad": {"project": "p1"}}
```

Response:

```json
{"ciphertext_b64": "...", "key_id": "k-2027-01",
 "algorithm": "AES-256-GCM", "version": 1}
```

Rules the client enforces on the answer: `ciphertext_b64` and `key_id` must be
present, `version` must be `1`, and the ciphertext must be valid base64. An
envelope without a key id is useless later, so it is rejected now.

### `POST /v1/open`

```json
{"contract_version": 1, "purpose": "backup",
 "ciphertext_b64": "...", "key_id": "k-2027-01", "aad": {"project": "p1"}}
```

Response `{"plaintext_b64": "..."}`. A wrong key or a failed authentication tag is
an error (`4xx`), never empty plaintext.

### `POST /v1/hash`

```json
{"contract_version": 1, "password": "..."}
```

Response `{"algorithm": "pbkdf2_sha256", "iterations": 600000,
"salt_b64": "...", "hash_b64": "..."}`. This is one-way verification only: the
plaintext password is never stored, and the client refuses a record with fewer
than 100 000 iterations.

### `POST /v1/verify`

```json
{"contract_version": 1, "password": "...", "record": {"algorithm": "...", "iterations": 600000, "salt_b64": "...", "hash_b64": "..."}}
```

Response `{"matches": true|false}`. A non-boolean answer is an error.

## Operator surface

| Level | Call |
| --- | --- |
| library | `VaultClient.health/seal/open/hash_password/verify_password` |
| Brain | `request_vault_action`, `vault_seal`, `vault_open` |
| HTTP | `POST /vault/approvals`, `POST /vault/seal`, `POST /vault/open` (admin token only) |
| CLI | `vault --status`, `vault --request vault.seal --project P --purpose backup`, `vault --project P --purpose backup --approval ID --in FILE --out envelope.json`, `vault --project P --purpose backup --approval ID --envelope envelope.json` |

HTTP status mapping: `403` approval missing, rejected, re-used or for another
purpose; `400` a body that is not base64; `502` the vault is not configured or
answered nonsense; `503` the vault cannot be reached.

## What the Brain never does

- It never sends a key, a seed, a private key or key material to RSLN. There is
  no such field in the contract.
- It never receives one back. Only ciphertext envelopes and plaintext are
  returned.
- It never derives, rotates or splits a key. Those are RSLN operations, and if
  OSIRIS needs them the contract gets a new version.
- A seal or open runs only after an Approval Gate record for that exact purpose
  has been approved and consumed (`BrainCore.vault_seal` / `vault_open`).

## Deliberately out of scope for version 1

Key rotation and epochs, Shamir share generation and recovery drills, audit
export, multi-tenant isolation inside one vault. Each of them changes the trust
model and needs its own review; a client that guessed at them would be worse than
a client that refuses.
