---
type: VPN Support Knowledge
title: Restricted VPN Gateway Administration Runbook
description: '> SYNTHETIC DEMO CONTENT. Restricted admin training material for fictional
  Acme > Corp. It contains no real secrets, hostnames, or employee data.'
resource: corpus/restricted/vpn-admin-runbook.md
tags:
- admin
- restricted
- gateway
- certificate
generated:
  by: process:nexus-okf-exporter
  at: '2026-12-13T12:14:14+00:00'
sources:
- id: doc-vpn-admin-runbook
  title: Restricted VPN Gateway Administration Runbook
  resource: corpus/restricted/vpn-admin-runbook.md
x-nexus-tenant-id: demo
x-nexus-acl-tags:
- admin
x-nexus-document-id: doc-vpn-admin-runbook
x-nexus-version: '1.0'
x-nexus-owner: IT Security
x-nexus-source: corpus/restricted/vpn-admin-runbook.md
x-nexus-source-type: markdown
x-nexus-checksum: 73f18baeb7a972b8f011df2651c450499855b3d3da2d6e7b8a4ec336f06ecadf
x-nexus-synthetic: true
x-nexus-language: en
x-nexus-metadata-schema-version: 1
---

# Restricted VPN Gateway Administration Runbook

## Restricted VPN Gateway Administration Runbook

> SYNTHETIC DEMO CONTENT. Restricted admin training material for fictional Acme
> Corp. It contains no real secrets, hostnames, or employee data.

## Restricted VPN Gateway Administration Runbook > Audience

This runbook is for VPN gateway administrators in the IT Security platform team.
It is restricted to the `admin` ACL and must not be returned to the default
`employee` principal.

## Restricted VPN Gateway Administration Runbook > Gateway certificate rotation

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

## Restricted VPN Gateway Administration Runbook > Admin account recovery

Admin account recovery requires two administrators and a verified out-of-band
identity check. Do not reset an admin account from a user-supplied link. Record
the incident number and the approvers in the change ticket.

## Restricted VPN Gateway Administration Runbook > Gateway capacity changes

Capacity changes require a maintenance window and a rollback plan. Capture
baseline tunnel counts and CPU before the change. After the change, compare the
same metrics for at least 30 minutes before closing the change.

## Restricted VPN Gateway Administration Runbook > Emergency disable

Use the emergency disable procedure only when the gateway is actively compromised
or causing a confirmed outage. Notify the incident commander, disable new
sessions, preserve logs, and rotate credentials after containment.

## Restricted VPN Gateway Administration Runbook > Audit

Every admin action must be recorded in the change system with the operator,
timestamp, target, and approval. Do not use shared admin credentials.

# Citations

[1] corpus/restricted/vpn-admin-runbook.md
