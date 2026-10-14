# CLPZ Licensing — Operations & Troubleshooting

## Deployment Prerequisites

### Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `CLPZ_LICENSE_SIGNING_KEY` | Yes (prod) | Ed25519 private key (base64) for token signing |
| `CLPZ_LICENSE_PUBLIC_KEY` | Yes (prod) | Ed25519 public key (base64) for desktop verification |
| `CLPZ_LICENSE_PRODUCT_ID` | Yes | Dodo product ID for CLPZ Desktop |
| `CLPZ_LICENSE_TRANSFER_AUTO_APPROVE` | No | Auto-approve transfers (default: 1) |
| `DODO_PAYMENTS_API_KEY` | Yes | Dodo API key for checkout |
| `DODO_PAYMENTS_WEBHOOK_KEY` | Yes | Dodo webhook signing secret |
| `DODO_PRODUCT_IDS` | Yes | Comma-separated allowed product IDs |

### Generating Signing Keys

```python
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
import base64

private_key = Ed25519PrivateKey.generate()
private_bytes = private_key.private_bytes(
    encoding=serialization.Encoding.Raw,
    format=serialization.PrivateFormat.Raw,
    encryption_algorithm=serialization.NoEncryption(),
)
public_bytes = private_key.public_key().public_bytes(
    encoding=serialization.Encoding.Raw,
    format=serialization.PublicFormat.Raw,
)

print("CLPZ_LICENSE_SIGNING_KEY=" + base64.b64encode(private_bytes).decode())
print("CLPZ_LICENSE_PUBLIC_KEY=" + base64.b64encode(public_bytes).decode())
```

Store `CLPZ_LICENSE_SIGNING_KEY` in a secure location (server environment variable, never in the repository). Embed `CLPZ_LICENSE_PUBLIC_KEY` in the desktop app.

## License Issuance Flow

1. Customer purchases CLPZ Desktop via Dodo Payments checkout
2. Dodo sends `payment.succeeded` webhook to the website
3. Website verifies webhook signature and calls the licensing backend
4. Backend generates a unique license code and stores it
5. License code is delivered to the customer (email/checkout confirmation)
6. Customer enters the code in the CLPZ desktop app
7. Desktop activates and stores a signed token

## Device Transfer Process

### Automatic (default)

1. Customer contacts support with their license code
2. Support verifies ownership (payment email, etc.)
3. Admin calls `POST /api/license/transfer` with the license code
4. License is unbound from the old device
5. Customer activates on the new device

### Manual Review

Set `CLPZ_LICENSE_TRANSFER_AUTO_APPROVE=0` to require admin approval for each transfer.

## Troubleshooting

### "License code not found"

- Check the code is entered correctly (case-insensitive, dashes optional)
- Verify the license was issued (check database)
- Check for typos in the code

### "License already activated on another computer"

- The license is bound to a different device
- Customer needs to deactivate on the old device or request a transfer
- Use the transfer endpoint to unbind

### "License has been revoked"

- The license was revoked due to refund/chargeback
- Contact support with proof of purchase

### "Activation service unavailable"

- Check the backend is running
- Verify `CLPZ_LICENSE_SIGNING_KEY` is configured
- Check network connectivity (localhost only)

### "Token signature verification failed"

- The stored token is corrupted or tampered
- Delete the token file and reactivate
- Token location: `%LOCALAPPDATA%\CLPZ\license_token.txt`

### "Device key error"

- The device key file is corrupted
- Delete the key file and reactivate (will generate a new key)
- Key location: `%LOCALAPPDATA%\CLPZ\device_key.bin`

## Database Maintenance

### List all licenses

```sql
SELECT id, license_code, status, created_at, activated_at FROM licenses ORDER BY created_at DESC;
```

### Revoke a license

```sql
UPDATE licenses SET status = 'revoked', updated_at = strftime('%s', 'now') WHERE license_code = 'XXXX';
```

### View license events

```sql
SELECT * FROM license_events WHERE license_id = 'lic_xxx' ORDER BY created_at DESC;
```

## Monitoring

- All activation attempts are logged (success and failure)
- Failed attempts trigger rate limiting
- License issuance is logged with payment reference
- Revocations are logged with reason

## Security Notes

- Never commit `CLPZ_LICENSE_SIGNING_KEY` to the repository
- Never log license codes or tokens in plain text
- The public key is safe to embed in the desktop app
- DPAPI protection ties the device key to the Windows user account
- Rate limiting prevents brute-force activation attempts
