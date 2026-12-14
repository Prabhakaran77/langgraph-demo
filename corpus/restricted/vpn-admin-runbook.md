# Restricted VPN Gateway Administration Runbook

> SYNTHETIC DEMO CONTENT. Restricted admin training material for fictional Acme
> Corp. It contains no real secrets, hostnames, or employee data.

## Audience

This runbook is for VPN gateway administrators in the IT Security platform team.
It is restricted to the `admin` ACL and must not be returned to the default
`employee` principal.

## Gateway certificate rotation

1. Open a change request and record the gateway, certificate serial, and
   maintenance window.
2. Export the current gateway certificate and verify the fingerprint against the
   configuration management database.
3. Generate a new certificate signing request on the gateway.
4. Submit the CSR to the internal certificate authority.
5. Import the signed certificate and intermediate chain.
6. Reload the gateway service and confirm the new fingerprint in the monitoring
   dashboard.
7. Update the configuration management database and close the change request.

Never copy a gateway private key between hosts. If the key is compromised,
revoke the certificate and follow the security incident process.

## Admin account recovery

Admin account recovery requires two administrators and a verified out-of-band
identity check. Do not reset an admin account from a user-supplied link. Record
the incident number and the approvers in the change ticket.

## Gateway capacity changes

Capacity changes require a maintenance window and a rollback plan. Capture
baseline tunnel counts and CPU before the change. After the change, compare the
same metrics for at least 30 minutes before closing the change.

## Emergency disable

Use the emergency disable procedure only when the gateway is actively compromised
or causing a confirmed outage. Notify the incident commander, disable new
sessions, preserve logs, and rotate credentials after containment.

## Audit

Every admin action must be recorded in the change system with the operator,
timestamp, target, and approval. Do not use shared admin credentials.
